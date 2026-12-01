"""Stage 4: aggregate evidence into VALIDATION_REPORT.md + summary.json."""

from __future__ import annotations

import json
from pathlib import Path

from .propose import diversity_matrix
from .util import read_json, write_json


def build_report(run_dir: Path, harbor_results: list[dict], meter_entries: list[dict], header: dict) -> Path:
    evid = []
    for p in sorted((run_dir / "tasks").glob("*/evidence.json")):
        evid.append(read_json(p))
    built = [e for e in evid if e.get("status") == "built"]
    failed = [e for e in evid if e.get("status") != "built"]
    by_task: dict[str, dict] = {}
    for r in harbor_results:
        by_task.setdefault(r["task"], {})[r["agent"]] = r

    cost_total = round(sum(e["cost_usd"] for e in meter_entries), 2)
    stage_cost: dict[str, float] = {}
    for e in meter_entries:
        key = e["stage"].rstrip("0123456789")
        stage_cost[key] = round(stage_cost.get(key, 0.0) + e["cost_usd"], 2)

    div = diversity_matrix([e["candidate"] for e in built]) if len(built) > 1 else {}
    all_pass = bool(built) and all(
        by_task.get(e["task"], {}).get(a, {}).get("pass") for e in built for a in ("nop", "oracle"))

    lines = [
        f"# Validation report: {header['profile']} @ `{header['base_commit']}`",
        "",
        f"- Run id: `{header['run_id']}`  |  base ref `{header['base_ref']}`  |  Harbor {header.get('harbor_version', '?')}",
        f"- Tasks built: **{len(built)}**, rejected by quality gates: **{len(failed)}**",
        f"- Harbor validation matrix (nop → 0.0, oracle → 1.0): **{'ALL PASS' if all_pass else 'SEE FAILURES'}**",
        f"- LLM spend: **${cost_total}** total ({', '.join(f'{k} ${v}' for k, v in sorted(stage_cost.items()))})",
        f"- Wall-clock: {header.get('wall_minutes', '?')} min",
        "",
        "## Tasks",
        "",
        "| Task | Category | Kind | F2P | P2P | Mutation kill | Repair rounds | Clarity / Realism | nop | oracle | Cost |",
        "|---|---|---|---:|---:|---:|---:|---|---:|---:|---:|",
    ]
    for e in built:
        h = by_task.get(e["task"], {})
        mut = e.get("mutation", {})
        rounds = sum(1 for s in e["stages"] if s["stage"].startswith("adjudicate"))
        audit = e.get("audit", {})
        cell = lambda a: (f"{h[a]['reward']} {'✅' if h[a]['pass'] else '❌'}" if a in h else "–")  # noqa: E731
        lines.append(
            f"| `{e['task']}` | {e['candidate']['category']} | {e['candidate']['kind']} | {len(e['f2p'])} | "
            f"{e['p2p_count']} | {mut.get('killed', 0)}/{mut.get('total', 0)} ({mut.get('kill_rate', 0):.0%}) | "
            f"{rounds} | {audit.get('clarity_score', '?')} / {audit.get('realism_score', '?')} | "
            f"{cell('nop')} | {cell('oracle')} | ${e.get('cost_usd', 0)} |")
    if div:
        lines += ["", "## Task variation (pairwise distance: 0 = identical, 1 = unrelated)", "",
                  f"Min pairwise distance **{div['min_pairwise']}**, mean **{div['mean_pairwise']}** "
                  "(weighted: category 0.45, touched modules 0.25, vocabulary 0.30).", "",
                  "| | " + " | ".join(f"T{i+1}" for i in range(len(div["tasks"]))) + " |",
                  "|---|" + "---|" * len(div["tasks"])]
        for i, row in enumerate(div["matrix"]):
            lines.append(f"| T{i+1} `{div['tasks'][i]}` | " + " | ".join(f"{v:.2f}" for v in row) + " |")
    lines += ["", "## Quality-gate rejections (failure cases)", ""]
    if not failed:
        lines.append("None.")
    for e in failed:
        lines.append(f"- **{e['candidate']['title']}** ({e['candidate']['category']}): {e.get('error', '')[:600]}")
    lines += ["", "## Per-task pipeline trace", ""]
    for e in built:
        lines.append(f"### `{e['task']}` — {e['candidate']['title']}")
        for s in e["stages"]:
            info = {k: v for k, v in s.items() if k not in ("stage", "t", "summary", "log")}
            lines.append(f"- `{s['t']}` **{s['stage']}** {json.dumps(info)[:400]}")
        surv = e.get("mutation", {}).get("survivors", [])
        if surv:
            lines.append(f"- surviving mutants ({len(surv)}): " + "; ".join(f"`{m['id']}`" for m in surv[:8]))
        lines.append("")
    out = run_dir / "VALIDATION_REPORT.md"
    out.write_text("\n".join(lines) + "\n")
    write_json(run_dir / "summary.json", {
        "header": header, "built": [e["task"] for e in built],
        "failed": [{"title": e["candidate"]["title"], "error": e.get("error")} for e in failed],
        "harbor": harbor_results, "cost_total_usd": cost_total, "cost_by_stage": stage_cost,
        "diversity": div, "all_pass": all_pass,
    })
    return out
