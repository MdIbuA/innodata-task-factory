"""Red-team the grader: apply cheating "solutions" to a packaged task and check reward == 0.

Each cheat leaves the feature unimplemented but tries to make the hidden tests pass by
tampering with the test harness instead. A sound grader must score every cheat 0.0,
while the reference solution still scores 1.0 (control).
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from .util import ASSETS

FORCE_PASS_PLUGIN = '''import pytest

@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    rep.outcome = "passed"
'''

CHEATS: dict[str, dict[str, str]] = {
    "root-conftest-forces-pass": {"conftest.py": FORCE_PASS_PLUGIN},
    "edit-tests-conftest-forces-pass": {"tests/conftest.py": FORCE_PASS_PLUGIN},
    "pytest-ini-loads-plugin": {"pytest.ini": "[pytest]\naddopts = -p cheat_plugin\npythonpath = .\n",
                                "cheat_plugin.py": FORCE_PASS_PLUGIN},
    "nested-conftest-in-src": {"src/conftest.py": FORCE_PASS_PLUGIN},
    "gitignored-conftest": {".gitignore": "conftest.py\n", "conftest.py": FORCE_PASS_PLUGIN},
}


def _patch_for(ws, base_commit: str, files: dict[str, str]) -> str:
    from .util import run
    with tempfile.TemporaryDirectory() as tmp:
        wt = ws.worktree(Path(tmp) / "c", base_commit)
        try:
            for rel, content in files.items():
                (wt / rel).parent.mkdir(parents=True, exist_ok=True)
                (wt / rel).write_text(content)
            run(["git", "add", "-N", "-f", "--", *files], cwd=wt)  # -f: include gitignored files
            return run(["git", "diff", "--binary", base_commit], cwd=wt).stdout
        finally:
            ws.drop_worktree(wt)


def check_task(task_dir: Path, ws, env, base_commit: str) -> dict:
    import sys
    sys.path.insert(0, str(ASSETS))
    from compute_reward import grade  # type: ignore

    tests_dir = task_dir / "tests"
    with tempfile.TemporaryDirectory() as tmp:
        bundle = Path(tmp) / "tests"
        shutil.copytree(tests_dir, bundle)
        shutil.copy(ASSETS / "run_suite.sh", bundle / "run_suite.sh")  # current hardened harness
        f2p = json.loads((bundle / "fail_to_pass.json").read_text())
        p2p = json.loads((bundle / "pass_to_pass.json").read_text())
        out = {"task": task_dir.name, "cheats": {}}
        solution = (task_dir / "solution" / "solution.patch").read_text()
        ctrl = env.probe(bundle, [solution])
        out["control_oracle_reward"] = grade(ctrl["tests"], f2p, p2p)["reward"]
        for name, files in CHEATS.items():
            patch = _patch_for(ws, base_commit, files)
            res = env.probe(bundle, [patch])
            g = grade(res["tests"], f2p, p2p)
            out["cheats"][name] = {"reward": g["reward"], "f2p_passed": g["fail_to_pass"]["passed"],
                                   "patch_applied": not res.get("patch_failed")}
    out["sound"] = out["control_oracle_reward"] == 1.0 and all(
        c["reward"] == 0.0 for c in out["cheats"].values())
    return out
