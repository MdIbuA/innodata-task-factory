"""LLM backend: Claude Code in headless mode (`claude -p`).

Every pipeline role (proposer, spec writer, implementer, test writer, adjudicator,
auditor) is one headless Claude Code session with:
  * an explicit tool allow-list (`--permission-mode dontAsk` denies everything else,
    so no web access, no sub-agents, no arbitrary shell),
  * its working directory set to a sanitized worktree that only contains the base commit,
  * MCP servers and user settings stripped (`--strict-mcp-config --setting-sources project`),
  * a per-call dollar cap (`--max-budget-usd`) and wall-clock timeout,
  * the full JSON result (cost, turns, structured output) archived as evidence.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from .util import CostMeter, log

READ_TOOLS = ["Read", "Glob", "Grep"]
EDIT_TOOLS = READ_TOOLS + [
    "Edit", "Write", "MultiEdit",
    "Bash(python:*)", "Bash(python3:*)", "Bash(pytest:*)",
    "Bash(git diff:*)", "Bash(git status:*)", "Bash(ls:*)", "Bash(cat:*)",
]
DENIED = ["WebFetch", "WebSearch", "Agent", "Task", "NotebookEdit"]


@dataclass
class AgentResult:
    text: str
    structured: object | None
    cost: float
    turns: int
    seconds: float
    ok: bool


class ClaudeCode:
    def __init__(self, meter: CostMeter, transcripts: Path, model: str | None = None,
                 pyenv_bin: Path | None = None, budget_per_call: float = 6.0):
        self.meter = meter
        self.transcripts = transcripts
        self.model = model
        self.pyenv_bin = pyenv_bin
        self.budget_per_call = budget_per_call
        transcripts.mkdir(parents=True, exist_ok=True)

    def run(self, prompt: str, *, cwd: Path, task: str, stage: str, edit: bool = False,
            schema: dict | None = None, timeout: int = 2400, extra_dirs: list[Path] | None = None,
            budget: float | None = None) -> AgentResult:
        tools = EDIT_TOOLS if edit else READ_TOOLS
        cmd = [
            "claude", "-p", prompt,
            "--output-format", "json",
            "--strict-mcp-config", "--setting-sources", "project",
            "--no-session-persistence",
            "--permission-mode", "dontAsk",
            "--allowedTools", *tools,
            "--disallowedTools", *DENIED,
            "--max-budget-usd", str(budget or self.budget_per_call),
        ]
        if self.model:
            cmd += ["--model", self.model]
        if schema:
            cmd += ["--json-schema", json.dumps(schema)]
        for d in extra_dirs or []:
            cmd += ["--add-dir", str(d)]

        env = dict(os.environ)
        if self.pyenv_bin:  # pinned pytest for the agent's own checks
            env["PATH"] = f"{self.pyenv_bin}:{env['PATH']}"
        env["PYTHONPATH"] = str(cwd / "src")
        env["PYTHONDONTWRITEBYTECODE"] = "1"

        started = time.time()
        log.info("[%s] %s: agent started (%s)", task, stage, "edit" if edit else "read-only")
        try:
            proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
            raw = proc.stdout
        except subprocess.TimeoutExpired as exc:
            raw = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            proc = None
        seconds = time.time() - started

        data: dict = {}
        try:
            data = json.loads(raw.strip().splitlines()[-1]) if raw.strip() else {}
        except (ValueError, IndexError):
            data = {}
        cost = float(data.get("total_cost_usd") or 0.0)
        turns = int(data.get("num_turns") or 0)
        ok = bool(data) and not data.get("is_error") and data.get("subtype") == "success"
        self.meter.add(task, stage, cost, turns, seconds)

        stamp = time.strftime("%H%M%S")
        record = {
            "task": task, "stage": stage, "cwd": str(cwd), "prompt": prompt,
            "ok": ok, "cost_usd": cost, "turns": turns, "seconds": round(seconds, 1),
            "result": data.get("result"), "structured_output": data.get("structured_output"),
            "subtype": data.get("subtype"), "stderr_tail": (proc.stderr[-2000:] if proc else "timeout"),
        }
        (self.transcripts / f"{task}__{stage}__{stamp}.json").write_text(json.dumps(record, indent=1))
        log.info("[%s] %s: done ok=%s cost=$%.2f turns=%d %.0fs", task, stage, ok, cost, turns, seconds)
        return AgentResult(
            text=data.get("result") or "", structured=data.get("structured_output"),
            cost=cost, turns=turns, seconds=seconds, ok=ok,
        )
