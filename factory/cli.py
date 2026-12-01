"""Command line entry point: `python -m factory <command>` (or the `taskfactory` script).

  run       full pipeline: setup -> propose -> build tasks -> Harbor validation -> report
  validate  run the Harbor nop/oracle matrix on existing task directories
  propose   only generate + select candidates (cheap dry run)
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .build import BuildConfig, Ctx, TaskBuilder
from .dockerenv import DockerEnv
from .llm import ClaudeCode
from .profile import load_profile
from .propose import run_proposal
from .report import build_report
from .util import ROOT, CostMeter, log, run, setup_logging, write_json
from .validate import validate_tasks
from .workspace import Workspace


def _preflight() -> None:
    for tool, cmd in (("docker", ["docker", "info"]), ("harbor", ["harbor", "--version"]),
                      ("git", ["git", "--version"]), ("claude", ["claude", "--version"])):
        if run(cmd, check=False).returncode != 0:
            sys.exit(f"preflight: `{tool}` is not available or not working ({' '.join(cmd)})")


def _agent_python(cache: Path) -> Path:
    """Private venv with the repo's pinned test runner, put on PATH for agent sessions."""
    venv = cache / "agent-venv"
    if not (venv / "bin" / "pytest").exists():
        run([sys.executable, "-m", "venv", str(venv)])
        run([str(venv / "bin" / "pip"), "install", "-q", "pytest==9.0.2"], timeout=600)
    return venv / "bin"


def setup(args):
    profile = load_profile(args.profile)
    cache = Path(args.cache).resolve()
    ws = Workspace(profile, cache)
    ws.ensure_upstream()
    base = ws.resolve_base(args.base_ref)
    ws.ensure_sanitized(base)
    extra_ca = Path(args.extra_ca).resolve() if args.extra_ca else None
    env = DockerEnv(profile, base, cache, extra_ca)
    env.build()
    return profile, cache, ws, base, env, extra_ca


def cmd_run(args) -> int:
    _preflight()
    t0 = time.time()
    profile, cache, ws, base, env, extra_ca = setup(args)
    run_id = time.strftime("%Y%m%d-%H%M%S")
    run_dir = Path(args.runs).resolve() / run_id
    run_dir.mkdir(parents=True)
    tasks_out = Path(args.out).resolve()
    tasks_out.mkdir(parents=True, exist_ok=True)
    meter = CostMeter()
    agent = ClaudeCode(meter, run_dir / "transcripts", model=args.model, pyenv_bin=_agent_python(cache))
    header = {"run_id": run_id, "profile": profile.display_name, "base_ref": args.base_ref or profile.base_ref,
              "base_commit": base, "model": args.model or "claude-code default",
              "harbor_version": run(["harbor", "--version"]).stdout.strip(), "image": env.image}
    write_json(run_dir / "run.json", header)
    log.info("run %s: %s @ %s", run_id, profile.display_name, base)

    propose_wt = ws.worktree(cache / "worktrees" / run_id / "_propose", base)
    selected = run_proposal(agent, ws, profile, base, propose_wt, run_dir,
                            n=args.candidates, k=args.tasks + args.spares)
    ws.drop_worktree(propose_wt)

    cfg = BuildConfig(min_f2p=args.min_f2p, kill_threshold=args.kill_threshold)
    ctx = Ctx(profile, ws, env, agent, base, run_dir, tasks_out, run_id, cfg)
    queue = list(selected)
    built: list[dict] = []
    with ThreadPoolExecutor(max_workers=args.workers, thread_name_prefix="task") as pool:
        running = {}
        while (queue or running) and len(built) < args.tasks:
            while queue and len(running) + len(built) < args.tasks and len(running) < args.workers:
                cand = queue.pop(0)
                running[pool.submit(TaskBuilder(ctx, cand).build)] = cand
            done = next(iter(_wait_any(running)))
            cand = running.pop(done)
            result = done.result()
            if result["status"] == "built":
                built.append(result)
            log.info("progress: %d/%d built, %d running, %d spare candidates left",
                     len(built), args.tasks, len(running), len(queue))
        for fut in list(running):  # let in-flight builds finish
            r = fut.result()
            if r["status"] == "built":
                built.append(r)

    task_dirs = [Path(e["task_dir"]) for e in built]
    harbor = validate_tasks(task_dirs, run_dir / "harbor-jobs", extra_ca, workers=args.workers) if task_dirs else []
    header["wall_minutes"] = 0
    write_json(run_dir / "run.json", header)
    _merge_run_files(run_dir, harbor, meter.entries, time.time() - t0)
    ok = task_dirs and all(r["pass"] for r in harbor)
    return 0 if ok else 1


def _wait_any(futures):
    from concurrent.futures import FIRST_COMPLETED, wait
    done, _ = wait(list(futures), return_when=FIRST_COMPLETED)
    return done


def cmd_validate(args) -> int:
    _preflight()
    dirs = [Path(p).resolve() for p in args.tasks]
    expanded = []
    for d in dirs:
        expanded += [d] if (d / "task.toml").exists() else sorted(p.parent for p in d.glob("*/task.toml"))
    out = Path(args.jobs).resolve()
    extra_ca = Path(args.extra_ca).resolve() if args.extra_ca else None
    results = validate_tasks(expanded, out, extra_ca, workers=args.workers)
    write_json(out / "validation_matrix.json", results)
    print(json.dumps([{k: r[k] for k in ("task", "agent", "reward", "expected", "pass")} for r in results], indent=1))
    return 0 if results and all(r["pass"] for r in results) else 1


def cmd_build(args) -> int:
    """(Re)build selected candidates of an existing run, validate them, refresh that run's report."""
    _preflight()
    t0 = time.time()
    run_dir = Path(args.run).resolve()
    header = json.loads((run_dir / "run.json").read_text())
    args.base_ref = args.base_ref or header["base_commit"]
    profile, cache, ws, base, env, extra_ca = setup(args)
    cands = {c["slug"]: c for c in json.loads((run_dir / "candidates.json").read_text())["accepted"]}
    missing = [s for s in args.slug if s not in cands]
    if missing:
        sys.exit(f"unknown candidate slug(s): {missing}; known: {sorted(cands)}")
    meter = CostMeter()
    agent = ClaudeCode(meter, run_dir / "transcripts", model=args.model, pyenv_bin=_agent_python(cache))
    cfg = BuildConfig(min_f2p=args.min_f2p, kill_threshold=args.kill_threshold)
    ctx = Ctx(profile, ws, env, agent, base, run_dir, Path(args.out).resolve(), header["run_id"], cfg)
    with ThreadPoolExecutor(max_workers=args.workers, thread_name_prefix="task") as pool:
        results = list(pool.map(lambda s: TaskBuilder(ctx, cands[s]).build(), args.slug))
    built = [Path(r["task_dir"]) for r in results if r["status"] == "built"]
    harbor = validate_tasks(built, run_dir / "harbor-jobs", extra_ca, workers=args.workers) if built else []
    _merge_run_files(run_dir, harbor, meter.entries, time.time() - t0)
    return 0 if built and all(r["pass"] for r in harbor) else 1


def _merge_run_files(run_dir: Path, harbor: list[dict], costs: list[dict], seconds: float) -> None:
    hp, cp = run_dir / "harbor_results.json", run_dir / "costs.json"
    old_h = json.loads(hp.read_text()) if hp.exists() else []
    new_keys = {(r["task"], r["agent"]) for r in harbor}
    merged_h = [r for r in old_h if (r["task"], r["agent"]) not in new_keys] + harbor
    merged_c = (json.loads(cp.read_text()) if cp.exists() else []) + costs
    write_json(hp, merged_h)
    write_json(cp, merged_c)
    header = json.loads((run_dir / "run.json").read_text())
    header["wall_minutes"] = round(header.get("wall_minutes", 0) + seconds / 60, 1)
    write_json(run_dir / "run.json", header)
    log.info("report: %s", build_report(run_dir, merged_h, merged_c, header))


def cmd_anticheat(args) -> int:
    from .anticheat import check_task
    profile, cache, ws, base, env, _ = setup(args)
    dirs = sorted(p.parent for p in Path(args.tasks).resolve().glob("*/task.toml"))
    results = [check_task(d, ws, env, base) for d in dirs]
    for r in results:
        log.info("%-50s control=%.1f cheats=%s %s", r["task"], r["control_oracle_reward"],
                 {k: v["reward"] for k, v in r["cheats"].items()}, "SOUND" if r["sound"] else "VULNERABLE")
    if args.output:
        write_json(Path(args.output), results)
    return 0 if all(r["sound"] for r in results) else 1


def cmd_report(args) -> int:
    run_dir = Path(args.run).resolve()
    _merge_run_files(run_dir, [], [], 0)
    return 0


def cmd_propose(args) -> int:
    profile, cache, ws, base, env, _ = setup(args)
    run_dir = Path(args.runs).resolve() / ("propose-" + time.strftime("%Y%m%d-%H%M%S"))
    run_dir.mkdir(parents=True)
    agent = ClaudeCode(CostMeter(), run_dir / "transcripts", model=args.model)
    wt = ws.worktree(cache / "worktrees" / "_propose", base)
    sel = run_proposal(agent, ws, profile, base, wt, run_dir, n=args.candidates, k=args.tasks + args.spares)
    ws.drop_worktree(wt)
    for c in sel:
        print(f"- [{c['category']}/{c['kind']}] {c['title']}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="taskfactory", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--profile", default="click", help="profile name or path (profiles/<name>.toml)")
        p.add_argument("--base-ref", default=None, help="override the profile's base ref (tag/sha)")
        p.add_argument("--cache", default=str(ROOT / ".tf-cache"))
        p.add_argument("--runs", default=str(ROOT / "runs"))
        p.add_argument("--extra-ca", default=None,
                       help="CA bundle to inject into image builds (only behind a TLS-intercepting proxy)")
        p.add_argument("--model", default=None, help="Claude model alias/id for agent sessions")
        p.add_argument("--workers", type=int, default=3)

    p = sub.add_parser("run", help="full pipeline")
    common(p)
    p.add_argument("--tasks", type=int, default=5, help="number of validated tasks to produce")
    p.add_argument("--spares", type=int, default=3, help="extra candidates used when a task fails a gate")
    p.add_argument("--candidates", type=int, default=12, help="ideas generated before selection")
    p.add_argument("--min-f2p", type=int, default=5)
    p.add_argument("--kill-threshold", type=float, default=0.7)
    p.add_argument("--out", default=str(ROOT / "tasks"))
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("validate", help="Harbor nop/oracle matrix for task dirs")
    p.add_argument("tasks", nargs="+", help="task dirs or a directory of task dirs")
    p.add_argument("--jobs", default=str(ROOT / "jobs"))
    p.add_argument("--extra-ca", default=None)
    p.add_argument("--workers", type=int, default=3)
    p.set_defaults(fn=cmd_validate)

    p = sub.add_parser("build", help="(re)build chosen candidates of an existing run")
    common(p)
    p.add_argument("--run", required=True, help="runs/<run-id>")
    p.add_argument("--slug", nargs="+", required=True, help="candidate slugs from candidates.json")
    p.add_argument("--min-f2p", type=int, default=5)
    p.add_argument("--kill-threshold", type=float, default=0.7)
    p.add_argument("--out", default=str(ROOT / "tasks"))
    p.set_defaults(fn=cmd_build)

    p = sub.add_parser("anticheat", help="red-team the grader of packaged tasks with cheating patches")
    common(p)
    p.add_argument("--tasks", default=str(ROOT / "tasks"))
    p.add_argument("--output", default=None)
    p.set_defaults(fn=cmd_anticheat)

    p = sub.add_parser("report", help="regenerate VALIDATION_REPORT.md for a run")
    p.add_argument("--run", required=True)
    p.set_defaults(fn=cmd_report)

    p = sub.add_parser("propose", help="only propose and select candidates")
    common(p)
    p.add_argument("--tasks", type=int, default=5)
    p.add_argument("--spares", type=int, default=3)
    p.add_argument("--candidates", type=int, default=12)
    p.set_defaults(fn=cmd_propose)

    args = ap.parse_args(argv)
    setup_logging(args.verbose)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
