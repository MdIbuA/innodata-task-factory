"""Stage 3: the official validation matrix, run through the Harbor CLI.

    harbor run -p <task_dir> -a nop    -k 1 -o <out_dir> --no-delete -y   expect reward 0.0
    harbor run -p <task_dir> -a oracle -k 1 -o <out_dir> --no-delete -y   expect reward 1.0
"""

from __future__ import annotations

import json
import shutil
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .util import log, run

EXPECTED = {"nop": 0.0, "oracle": 1.0}


def _latest_job(out_dir: Path) -> Path | None:
    jobs = sorted((p for p in out_dir.iterdir() if p.is_dir() and (p / "result.json").exists()),
                  key=lambda p: p.stat().st_mtime) if out_dir.exists() else []
    return jobs[-1] if jobs else None


def harbor_check(task_dir: Path, jobs_root: Path, agent: str, extra_ca: Path | None = None) -> dict:
    """Run one Harbor trial. With `extra_ca`, a temporary copy of the task gets the CA
    in environment/extra-certs (needed only behind a TLS-intercepting proxy); the shipped
    task directory is never modified."""
    out_dir = jobs_root / task_dir.name / agent
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="tf-harbor-") as tmp:
        target = task_dir
        if extra_ca:
            target = Path(tmp) / task_dir.name
            shutil.copytree(task_dir, target)
            shutil.copy(extra_ca, target / "environment" / "extra-certs" / "extra-ca.crt")
        cmd = ["harbor", "run", "-p", str(target), "-a", agent, "-k", "1", "-o", str(out_dir), "--no-delete", "-y"]
        started = time.time()
        proc = run(cmd, check=False, timeout=3600)
        seconds = round(time.time() - started, 1)
    job = _latest_job(out_dir)
    reward, error, grading = None, None, None
    if job:
        trials = [p for p in job.iterdir() if p.is_dir() and (p / "result.json").exists()]
        if trials:
            tr = json.loads((trials[0] / "result.json").read_text())
            vr = tr.get("verifier_result") or {}
            reward = (vr.get("rewards") or {}).get("reward")
            if tr.get("exception_info"):
                error = str(tr["exception_info"])[:1500]
            gpath = trials[0] / "verifier" / "grading.json"
            if gpath.exists():
                grading = json.loads(gpath.read_text())
    if job is None:
        error = (proc.stdout[-1500:] + proc.stderr[-1500:])
    expected = EXPECTED.get(agent)
    return {
        "task": task_dir.name, "agent": agent, "reward": reward, "expected": expected,
        "pass": reward is not None and expected is not None and abs(reward - expected) < 1e-9,
        "seconds": seconds, "job_dir": str(job) if job else None, "error": error,
        "f2p": grading and grading["fail_to_pass"], "p2p_failed": grading and len(grading["pass_to_pass"]["failed"]),
        "p2p_total": grading and grading["pass_to_pass"]["total"],
    }


def validate_tasks(task_dirs: list[Path], jobs_root: Path, extra_ca: Path | None = None,
                   agents: tuple[str, ...] = ("nop", "oracle"), workers: int = 3) -> list[dict]:
    jobs = [(t, a) for t in task_dirs for a in agents]
    log.info("harbor validation: %d tasks x %s", len(task_dirs), "/".join(agents))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda ta: harbor_check(ta[0], jobs_root, ta[1], extra_ca), jobs))
    for r in results:
        log.info("  %-55s %-6s reward=%s expected=%s %s", r["task"], r["agent"], r["reward"], r["expected"],
                 "PASS" if r["pass"] else "FAIL")
    return results
