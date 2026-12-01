"""Stage 2: turn one selected candidate into a validated task.

    spec ──► instruction.md
      ├──► implementer (blind to tests)  ──► solution.patch
      └──► test writer (blind to impl)   ──► feature tests (+ updated existing tests)
    docker grading (base vs solution) ──► problems? ──► adjudicator (≤ N rounds)
    mutation testing ──► weak tests? ──► strengthen ──► re-grade
    fairness audit ──► instruction clarified if tests need unstated details
    stability re-runs ──► FAIL_TO_PASS / PASS_TO_PASS ──► Harbor package
"""

from __future__ import annotations

import json
import shutil
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from . import prompts
from .dockerenv import DockerEnv
from .llm import ClaudeCode
from .mutation import evaluate_mutants, generate_mutants, mutant_patch
from .package import build_tests_bundle, write_task_package
from .profile import Profile
from .util import log, run, write_json
from .workspace import Workspace, diff_paths

INSTRUCTION_FILE = "TASK_INSTRUCTION.md"


@dataclass
class BuildConfig:
    min_f2p: int = 5
    max_repair_rounds: int = 3
    kill_threshold: float = 0.7
    max_mutants: int = 40
    stability_runs: int = 2


@dataclass
class Ctx:
    profile: Profile
    ws: Workspace
    env: DockerEnv
    agent: ClaudeCode
    base_commit: str
    run_dir: Path
    tasks_out: Path
    run_id: str
    cfg: BuildConfig = field(default_factory=BuildConfig)


@dataclass
class TestSet:
    feature: dict[str, str]
    overrides: dict[str, str]

    @property
    def files(self) -> list[str]:
        return sorted([*self.feature, *self.overrides])


class TaskFailed(RuntimeError):
    pass


class TaskBuilder:
    def __init__(self, ctx: Ctx, cand: dict):
        self.ctx = ctx
        self.cand = cand
        self.slug = cand["slug"]
        self.name = f"{ctx.profile.name}-{self.slug}"
        self.dir = ctx.run_dir / "tasks" / self.slug
        self.wt_root = ctx.ws.cache_dir / "worktrees" / ctx.run_id / self.slug
        self.dir.mkdir(parents=True, exist_ok=True)
        self.feature_path = f"{ctx.profile.test_dir}/test_feature_{self.slug.replace('-', '_')}.py"
        self.evidence: dict = {"task": self.name, "candidate": cand, "stages": [], "rounds": []}

    # ----------------------------------------------------------------- helpers
    def _stage(self, name: str, **info) -> None:
        info.update(stage=name, t=time.strftime("%H:%M:%S"))
        self.evidence["stages"].append(info)
        write_json(self.dir / "evidence.json", self.evidence)

    def _fmt(self, template: str, **kw) -> str:
        p = self.ctx.profile
        base = dict(repo=p.display_name, language=p.language, source_dirs=", ".join(p.source_dirs),
                    test_dir=p.test_dir, changelog=p.changelog)
        base.update(kw)
        return template.format(**base)

    def _worktree(self, name: str, instruction: str | None = None, patches: list[str] = ()) -> Path:
        wt = self.ctx.ws.worktree(self.wt_root / name, self.ctx.base_commit)
        for i, patch in enumerate(patches):
            if patch.strip():
                pf = wt / f".tf-{i}.patch"
                pf.write_text(patch)
                run(["git", "apply", "--whitespace=nowarn", pf.name], cwd=wt)
                pf.unlink()
        if instruction is not None:
            (wt / INSTRUCTION_FILE).write_text(instruction)
        return wt

    def _extract_solution(self, wt: Path) -> str:
        return diff_paths(wt, self.ctx.base_commit, self.ctx.profile.solution_paths)

    def _extract_tests(self, wt: Path) -> TestSet:
        p = self.ctx.profile
        run(["git", "add", "-N", "--", p.test_dir], cwd=wt, check=False)
        names = run(["git", "diff", "--name-status", self.ctx.base_commit, "--", p.test_dir], cwd=wt).stdout
        feature, overrides = {}, {}
        for line in names.splitlines():
            status, path = line.split("\t", 1)
            if "__pycache__" in path or not (wt / path).is_file():
                continue
            content = (wt / path).read_text()
            if status.startswith("A"):
                feature[path] = content
            elif status.startswith("M"):
                overrides[path] = content
        return TestSet(feature, overrides)

    def _tests_patch(self, tests: TestSet) -> str:
        """Express a TestSet as a patch against base (used to rebuild worktrees)."""
        with tempfile.TemporaryDirectory() as tmp:
            wt = self.ctx.ws.worktree(Path(tmp) / "t", self.ctx.base_commit)
            try:
                for rel, content in {**tests.feature, **tests.overrides}.items():
                    (wt / rel).parent.mkdir(parents=True, exist_ok=True)
                    (wt / rel).write_text(content)
                return diff_paths(wt, self.ctx.base_commit, [self.ctx.profile.test_dir])
            finally:
                self.ctx.ws.drop_worktree(wt)

    # ----------------------------------------------------------------- grading
    def grade(self, solution: str, tests: TestSet, label: str) -> dict:
        bundle = build_tests_bundle(self.dir / "bundle-tmp", self.ctx.profile, self.ctx.base_commit,
                                    tests.feature, tests.overrides)
        base_res = self.ctx.env.probe(bundle)
        sol_res = self.ctx.env.probe(bundle, [solution])
        b, s = base_res["tests"], sol_res["tests"]
        in_files = lambda t: t.split("::")[0] in tests.files  # noqa: E731
        feature_ids = sorted(t for t in set(b) | set(s) if in_files(t))
        f2p = sorted(t for t in feature_ids if s.get(t) == "passed" and b.get(t) != "passed")
        p2p = sorted(t for t, o in s.items() if o == "passed" and b.get(t) == "passed")
        feat_fail = sorted(t for t in feature_ids if s.get(t) != "passed" and s.get(t) not in ("skipped",))
        regress = sorted(t for t, o in b.items() if o == "passed" and s.get(t) != "passed" and not in_files(t))
        problems = []
        if sol_res.get("patch_failed"):
            problems.append("The reference solution patch does not apply to the base commit.")
        for e in sol_res.get("collect_errors", []):
            problems.append(f"Collection error with the implementation applied: {e}")
        for t in feat_fail:
            problems.append(f"Feature test fails against the implementation: {t} (outcome={s.get(t, 'missing')})")
        for t in regress:
            problems.append(f"Existing test regressed (passes at base, fails with implementation): {t}")
        if not problems and len(f2p) < self.ctx.cfg.min_f2p:
            problems.append(
                f"Only {len(f2p)} feature tests fail at base and pass with the implementation; "
                f"at least {self.ctx.cfg.min_f2p} are needed. Add more tests for the instruction's rules.")
        result = {
            "label": label, "f2p": f2p, "p2p": p2p, "feature_failures": feat_fail,
            "regressions": regress, "vacuous": sorted(t for t in feature_ids if b.get(t) == "passed"),
            "problems": problems, "ok": not problems,
            "log_tail": sol_res.get("log", "")[-6000:],
        }
        self.evidence["rounds"].append({k: (v if k not in ("p2p", "log_tail") else
                                            (len(v) if k == "p2p" else "…")) for k, v in result.items()})
        write_json(self.dir / "evidence.json", self.evidence)
        return result

    # ----------------------------------------------------------------- stages
    def spec(self) -> str:
        wt = self._worktree("spec")
        cand = {k: v for k, v in self.cand.items() if k not in ("slug",)}
        res = self.ctx.agent.run(self._fmt(prompts.SPEC, candidate=json.dumps(cand, indent=2)),
                                 cwd=wt, task=self.slug, stage="spec", schema=prompts.SPEC_SCHEMA, budget=4.0)
        out = res.structured or {}
        if out.get("feature_exists_already"):
            raise TaskFailed("spec writer found the feature already exists at base")
        instruction = (out.get("instruction_md") or "").strip()
        if len(instruction) < 400:
            raise TaskFailed("spec writer returned no usable instruction")
        self._stage("spec", words=len(instruction.split()), cost=res.cost)
        return instruction

    def implement(self, instruction: str) -> str:
        wt = self._worktree("impl", instruction)
        res = self.ctx.agent.run(self._fmt(prompts.IMPLEMENT), cwd=wt, task=self.slug, stage="implement",
                                 edit=True, budget=8.0, timeout=3600)
        patch = self._extract_solution(wt)
        if not patch.strip():
            raise TaskFailed("implementer produced an empty patch")
        self._stage("implement", patch_lines=patch.count("\n"), cost=res.cost, summary=res.text[:800])
        return patch

    def write_tests(self, instruction: str) -> TestSet:
        wt = self._worktree("tests", instruction)
        rule = (self._fmt(prompts.BEHAVIOR_CHANGE_RULE) if self.cand["kind"] == "behavior_change" else "")
        res = self.ctx.agent.run(
            self._fmt(prompts.TESTS, feature_test_path=self.feature_path, behavior_change_rule=rule),
            cwd=wt, task=self.slug, stage="tests", edit=True, budget=6.0, timeout=3000)
        # tests may not touch source
        run(["git", "checkout", "-q", self.ctx.base_commit, "--", *self.ctx.profile.source_dirs], cwd=wt, check=False)
        tests = self._extract_tests(wt)
        if not tests.feature:
            raise TaskFailed("test writer produced no feature test file")
        self._stage("tests", feature_files=list(tests.feature), override_files=list(tests.overrides),
                    cost=res.cost, summary=res.text[:800])
        return tests

    def adjudicate(self, instruction: str, solution: str, tests: TestSet, grade: dict, rnd: int):
        wt = self._worktree(f"adj{rnd}", instruction, [solution, self._tests_patch(tests)])
        problems = "\n".join(f"- {p}" for p in grade["problems"][:40])
        problems += "\n\nTail of the graded run with the implementation applied:\n" + grade["log_tail"][-4000:]
        res = self.ctx.agent.run(self._fmt(prompts.ADJUDICATE, problems=problems), cwd=wt, task=self.slug,
                                 stage=f"adjudicate{rnd}", edit=True, budget=6.0, timeout=3000)
        new_instruction = (wt / INSTRUCTION_FILE).read_text()
        new_solution = self._extract_solution(wt)
        new_tests = self._extract_tests(wt)
        self._stage(f"adjudicate{rnd}", cost=res.cost, log=res.text[:1500],
                    instruction_changed=new_instruction.strip() != instruction.strip())
        return new_instruction, new_solution, new_tests

    def repair_loop(self, instruction, solution, tests, label):
        g = self.grade(solution, tests, f"{label}-0")
        rnd = 0
        while not g["ok"] and rnd < self.ctx.cfg.max_repair_rounds:
            rnd += 1
            instruction, solution, tests = self.adjudicate(instruction, solution, tests, g, rnd)
            g = self.grade(solution, tests, f"{label}-{rnd}")
        if not g["ok"]:
            raise TaskFailed(f"still failing after {rnd} repair rounds: {g['problems'][:5]}")
        return instruction, solution, tests, g

    def mutation(self, solution: str, tests: TestSet, f2p: list[str]) -> dict:
        wt = self._worktree("solved", None, [solution])
        mutants = generate_mutants(wt, solution, max_mutants=self.ctx.cfg.max_mutants)
        for m in mutants:
            m.patch = mutant_patch(wt, self.ctx.base_commit, m, self.ctx.profile.solution_paths)
        bundle = build_tests_bundle(self.dir / "bundle-mut", self.ctx.profile, self.ctx.base_commit,
                                    tests.feature, tests.overrides)
        res = evaluate_mutants(self.ctx.env, bundle, mutants, f2p, targets=tests.files)
        return res

    def strengthen(self, instruction, solution, tests: TestSet, survivors: list[dict]) -> TestSet:
        wt = self._worktree("strengthen", instruction, [solution, self._tests_patch(tests)])
        txt = "\n".join(f"- {s['id']}: `{s['original']}`  →  `{s['mutated']}`" for s in survivors[:20])
        res = self.ctx.agent.run(self._fmt(prompts.STRENGTHEN, mutants=txt, test_files=", ".join(tests.files)),
                                 cwd=wt, task=self.slug, stage="strengthen", edit=True, budget=5.0)
        new_tests = self._extract_tests(wt)
        self._stage("strengthen", cost=res.cost, log=res.text[:1200])
        return new_tests

    def audit(self, instruction: str, solution: str, tests: TestSet) -> tuple[str, dict]:
        wt = self._worktree("audit")
        tests_txt = "\n\n".join(f"# {p}\n{c}" for p, c in {**tests.feature, **tests.overrides}.items())
        if tests.overrides:
            tests_txt = "(Files marked as overrides are existing test files updated for the new behaviour.)\n" + tests_txt
        res = self.ctx.agent.run(
            self._fmt(prompts.AUDIT, instruction=instruction, tests=tests_txt[:60000], solution=solution[:30000]),
            cwd=wt, task=self.slug, stage="audit", schema=prompts.AUDIT_SCHEMA, budget=4.0)
        out = res.structured or {}
        revised = (out.get("revised_instruction_md") or "").strip()
        if out.get("verdict") == "revised" and len(revised) > 300:
            instruction = revised
        self._stage("audit", cost=res.cost, **{k: v for k, v in out.items() if k != "revised_instruction_md"})
        if out.get("verdict") == "reject":
            raise TaskFailed(f"auditor rejected the task: {out.get('issues')}")
        return instruction, out

    def stable_sets(self, solution: str, tests: TestSet, f2p: list[str], p2p: list[str]):
        """Re-run grading; keep only tests whose outcome is identical across all runs."""
        f2p_s, p2p_s = set(f2p), set(p2p)
        for i in range(self.ctx.cfg.stability_runs):
            g = self.grade(solution, tests, f"stability-{i}")
            f2p_s &= set(g["f2p"])
            p2p_s &= set(g["p2p"])
        dropped = sorted((set(f2p) - f2p_s) | (set(p2p) - p2p_s))
        return sorted(f2p_s), sorted(p2p_s), dropped

    # ----------------------------------------------------------------- driver
    def build(self) -> dict:
        t0 = time.time()
        try:
            instruction = self.spec()
            with ThreadPoolExecutor(max_workers=2) as pool:  # blind, parallel authoring
                fut_sol = pool.submit(self.implement, instruction)
                fut_tests = pool.submit(self.write_tests, instruction)
                solution, tests = fut_sol.result(), fut_tests.result()

            instruction, solution, tests, g = self.repair_loop(instruction, solution, tests, "grade")

            mut = self.mutation(solution, tests, g["f2p"])
            self._stage("mutation", total=mut["total"], killed=mut["killed"], kill_rate=mut["kill_rate"])
            if mut["kill_rate"] < self.ctx.cfg.kill_threshold and mut["survivors"]:
                stronger = self.strengthen(instruction, solution, tests, mut["survivors"])
                try:
                    i2, s2, t2, g2 = self.repair_loop(instruction, solution, stronger, "regrade")
                    mut2 = self.mutation(s2, t2, g2["f2p"])
                    self._stage("mutation-after-strengthen", total=mut2["total"], killed=mut2["killed"],
                                kill_rate=mut2["kill_rate"])
                    if mut2["kill_rate"] >= mut["kill_rate"]:
                        instruction, solution, tests, g, mut = i2, s2, t2, g2, mut2
                except TaskFailed as exc:
                    self._stage("strengthen-discarded", reason=str(exc)[:500])
            self.evidence["mutation"] = mut

            instruction, audit = self.audit(instruction, solution, tests)
            f2p, p2p, dropped = self.stable_sets(solution, tests, g["f2p"], g["p2p"])
            if len(f2p) < self.ctx.cfg.min_f2p:
                raise TaskFailed(f"only {len(f2p)} stable FAIL_TO_PASS tests")
            self._stage("stability", f2p=len(f2p), p2p=len(p2p), dropped=dropped)

            bundle = build_tests_bundle(self.dir / "bundle-final", self.ctx.profile, self.ctx.base_commit,
                                        tests.feature, tests.overrides, f2p, p2p)
            meta = {
                "title": self.cand["title"], "category": self.cand["category"], "kind": self.cand["kind"],
                "difficulty": audit.get("difficulty", self.cand.get("difficulty", "medium")),
                "expert_minutes": audit.get("expert_minutes", 45),
                "junior_minutes": 3 * int(audit.get("expert_minutes", 45)),
                "f2p_count": len(f2p), "p2p_count": len(p2p),
                "mutation_kill_rate": mut["kill_rate"], "run_id": self.ctx.run_id,
            }
            task_dir = write_task_package(self.ctx.tasks_out / self.name, self.ctx.profile, self.ctx.base_commit,
                                          self.name, instruction, solution, bundle, meta)
            self.evidence.update(status="built", task_dir=str(task_dir), f2p=f2p, p2p_count=len(p2p),
                                 audit=audit, seconds=round(time.time() - t0),
                                 cost_usd=round(self.ctx.agent.meter.total(self.slug), 2))
            write_json(self.dir / "evidence.json", self.evidence)
            log.info("[%s] BUILT: f2p=%d p2p=%d kill=%.2f cost=$%.2f", self.slug, len(f2p), len(p2p),
                     mut["kill_rate"], self.evidence["cost_usd"])
            return self.evidence
        except Exception as exc:  # noqa: BLE001 - one task failing must not stop the factory
            log.warning("[%s] FAILED: %s", self.slug, str(exc)[:400])
            self.evidence.update(status="failed", error=str(exc)[:4000], seconds=round(time.time() - t0),
                                 cost_usd=round(self.ctx.agent.meter.total(self.slug), 2))
            write_json(self.dir / "evidence.json", self.evidence)
            return self.evidence
        finally:
            shutil.rmtree(self.wt_root, ignore_errors=True)
            run(["git", "worktree", "prune"], cwd=self.ctx.ws.sanitized, check=False)
            for b in ("bundle-tmp", "bundle-mut"):
                shutil.rmtree(self.dir / b, ignore_errors=True)
