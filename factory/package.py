"""Write Harbor (0.25.x) task packages.

    <task>/
      instruction.md            only file the evaluated agent sees
      task.toml                 metadata (repo, base_commit, license, provenance)
      environment/Dockerfile    builds the repo at base_commit
      environment/extra-certs/  optional proxy CA hook (empty in shipped tasks)
      solution/solve.sh         oracle: git apply solution.patch
      solution/solution.patch
      tests/test.sh             verifier entry point -> /logs/verifier/reward.txt
      tests/run_suite.sh        restores protected paths, adds hidden tests, runs pytest
      tests/compute_reward.py   SWE-bench style grading
      tests/tf_reporter.py      pytest plugin: one outcome per node id
      tests/fail_to_pass.json   new-feature tests (must fail at base, pass with solution)
      tests/pass_to_pass.json   existing regression tests (must pass in both)
      tests/feature/...         hidden feature test files (repo-relative layout)
      tests/overrides/...       updated existing tests (behaviour-change tasks only)
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from .dockerenv import write_environment_dir
from .profile import Profile
from .util import ASSETS


def build_tests_bundle(
    dest: Path,
    profile: Profile,
    base_commit: str,
    feature_files: dict[str, str],
    override_files: dict[str, str] | None = None,
    f2p: list[str] | None = None,
    p2p: list[str] | None = None,
) -> Path:
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    for name in ("run_suite.sh", "compute_reward.py", "tf_reporter.py"):
        shutil.copy(ASSETS / name, dest / name)
    (dest / "test.sh").write_text((ASSETS / "test.sh").read_text().replace("__WORKDIR__", profile.workdir))
    (dest / "base_commit").write_text(base_commit + "\n")
    (dest / "protected_paths").write_text("\n".join(profile.protected_paths) + "\n")
    for rel, content in feature_files.items():
        p = dest / "feature" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    for rel, content in (override_files or {}).items():
        p = dest / "overrides" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    (dest / "fail_to_pass.json").write_text(json.dumps(sorted(f2p or []), indent=1) + "\n")
    (dest / "pass_to_pass.json").write_text(json.dumps(sorted(p2p or []), indent=1) + "\n")
    for sh in dest.glob("*.sh"):
        sh.chmod(0o755)
    return dest


def _toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, list):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    return json.dumps(str(v))  # JSON string escaping is valid TOML basic-string escaping


def render_task_toml(sections: list[tuple[str | None, dict]]) -> str:
    out: list[str] = []
    for name, values in sections:
        if name:
            out.append(f"\n[{name}]")
        for k, v in values.items():
            out.append(f"{k} = {_toml_value(v)}")
    return "\n".join(out).strip() + "\n"


def write_task_package(
    task_dir: Path,
    profile: Profile,
    base_commit: str,
    task_name: str,
    instruction: str,
    solution_patch: str,
    bundle_dir: Path,
    meta: dict,
    extra_ca: Path | None = None,
) -> Path:
    if task_dir.exists():
        shutil.rmtree(task_dir)
    task_dir.mkdir(parents=True)
    (task_dir / "instruction.md").write_text(instruction.rstrip() + "\n")

    write_environment_dir(task_dir / "environment", profile, base_commit, extra_ca)

    sol = task_dir / "solution"
    sol.mkdir()
    (sol / "solution.patch").write_text(solution_patch)
    (sol / "solve.sh").write_text((ASSETS / "solve.sh").read_text().replace("__WORKDIR__", profile.workdir))
    (sol / "solve.sh").chmod(0o755)

    shutil.copytree(bundle_dir, task_dir / "tests")

    toml = render_task_toml([
        (None, {"schema_version": "1.4", "base_commit": base_commit}),
        ("task", {
            "name": f"innodata-factory/{task_name}",
            "version": "1.0.0",
            "description": meta["title"],
            "keywords": [profile.name, meta["category"], meta["kind"]],
        }),
        ("metadata", {
            "author_name": "task-factory (automated)",
            "difficulty": meta.get("difficulty", "medium"),
            "category": "software_engineering",
            "tags": [profile.name, profile.language, meta["category"], meta["kind"]],
            "repo": profile.display_name,
            "repo_url": profile.repo_url,
            "base_ref": profile.base_ref,
            "base_commit": base_commit,
            "license": profile.license,
            "language": profile.language,
            "test_runner": "pytest",
            "task_kind": meta["kind"],
            "feature_category": meta["category"],
            "fail_to_pass_count": meta["f2p_count"],
            "pass_to_pass_count": meta["p2p_count"],
            "mutation_kill_rate": meta.get("mutation_kill_rate", -1.0),
            "generator": "innodata task-factory",
            "generator_run_id": meta.get("run_id", ""),
            "expert_time_estimate_min": float(meta.get("expert_minutes", 45)),
            "junior_time_estimate_min": float(meta.get("junior_minutes", 120)),
        }),
        ("verifier", {"timeout_sec": 900.0, "environment_mode": "shared"}),
        ("agent", {"timeout_sec": 3600.0}),
        ("environment", {"build_timeout_sec": 1800.0, "cpus": 2, "memory_mb": 4096}),
    ])
    (task_dir / "task.toml").write_text(toml)
    return task_dir
