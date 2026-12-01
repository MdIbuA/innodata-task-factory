"""Small shared helpers: subprocess wrapper, logging, JSON extraction."""

from __future__ import annotations

import json
import logging
import re
import subprocess
import threading
from pathlib import Path

log = logging.getLogger("factory")

PKG_DIR = Path(__file__).resolve().parent
ASSETS = PKG_DIR / "assets"
ROOT = PKG_DIR.parent


class CommandError(RuntimeError):
    def __init__(self, cmd, proc):
        self.cmd, self.proc = cmd, proc
        tail = (proc.stdout or "")[-2000:] + (proc.stderr or "")[-2000:]
        super().__init__(f"command failed ({proc.returncode}): {cmd}\n{tail}")


def run(cmd, cwd=None, check=True, timeout=None, env=None, input=None) -> subprocess.CompletedProcess:
    """Run a command (list or shell string) and capture text output."""
    shell = isinstance(cmd, str)
    proc = subprocess.run(
        cmd, cwd=cwd, shell=shell, capture_output=True, text=True,
        timeout=timeout, env=env, input=input,
    )
    if check and proc.returncode != 0:
        raise CommandError(cmd, proc)
    return proc


def setup_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-5s [%(threadName)s] %(message)s",
        datefmt="%H:%M:%S",
    )


def slugify(text: str, max_len: int = 48) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:max_len].rstrip("-") or "task"


def extract_json(text: str):
    """Pull the first JSON object/array out of an LLM reply (fenced or bare)."""
    fence = re.search(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", text, re.S)
    if fence:
        return json.loads(fence.group(1))
    for opener, closer in (("{", "}"), ("[", "]")):
        start = text.find(opener)
        end = text.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except ValueError:
                continue
    raise ValueError(f"no JSON found in reply: {text[:300]!r}")


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=False) + "\n")


def read_json(path: Path):
    return json.loads(Path(path).read_text())


class CostMeter:
    """Thread-safe accumulator of LLM spend, per task and per pipeline stage."""

    def __init__(self):
        self._lock = threading.Lock()
        self.entries: list[dict] = []

    def add(self, task: str, stage: str, cost: float, turns: int, seconds: float) -> None:
        with self._lock:
            self.entries.append(
                {"task": task, "stage": stage, "cost_usd": cost, "turns": turns, "seconds": seconds}
            )

    def total(self, task: str | None = None) -> float:
        with self._lock:
            return sum(e["cost_usd"] for e in self.entries if task is None or e["task"] == task)
