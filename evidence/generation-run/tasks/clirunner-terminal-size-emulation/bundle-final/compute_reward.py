"""Compute the Harbor reward from per-test outcomes (SWE-bench style).

Rules (from the hackathon spec):
  * any PASS_TO_PASS (regression) test not passing  -> reward 0.0
  * otherwise reward = passing FAIL_TO_PASS tests / total FAIL_TO_PASS tests
A test missing from the report (not collected, crashed collection) counts as not passing.

Usage: compute_reward.py <results.json> <fail_to_pass.json> <pass_to_pass.json> <out_dir>
Writes <out_dir>/reward.txt and <out_dir>/grading.json.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def grade(results: dict[str, str], f2p: list[str], p2p: list[str]) -> dict:
    f2p_passed = [t for t in f2p if results.get(t) == "passed"]
    f2p_failed = [t for t in f2p if results.get(t) != "passed"]
    p2p_failed = [t for t in p2p if results.get(t) != "passed"]
    if p2p_failed:
        reward = 0.0
    elif not f2p:
        reward = 0.0
    else:
        reward = len(f2p_passed) / len(f2p)
    return {
        "reward": round(reward, 6),
        "fail_to_pass": {"total": len(f2p), "passed": len(f2p_passed), "failed": f2p_failed},
        "pass_to_pass": {"total": len(p2p), "failed": p2p_failed},
    }


def main(argv: list[str]) -> int:
    results_path, f2p_path, p2p_path, out_dir = (Path(a) for a in argv[1:5])
    out_dir.mkdir(parents=True, exist_ok=True)
    f2p = json.loads(f2p_path.read_text())
    p2p = json.loads(p2p_path.read_text())
    try:
        report = json.loads(results_path.read_text())
        results = report.get("tests", {})
        collect_errors = report.get("collect_errors", [])
    except (OSError, ValueError):
        results, collect_errors = {}, ["<no pytest report produced>"]
    outcome = grade(results, f2p, p2p)
    outcome["collect_errors"] = collect_errors
    (out_dir / "grading.json").write_text(json.dumps(outcome, indent=2))
    (out_dir / "reward.txt").write_text(f"{outcome['reward']}\n")
    print(
        f"reward={outcome['reward']} "
        f"f2p={outcome['fail_to_pass']['passed']}/{outcome['fail_to_pass']['total']} "
        f"p2p_failed={len(outcome['pass_to_pass']['failed'])}/{outcome['pass_to_pass']['total']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
