"""Stage 1: propose candidate features, reject upstream leaks, select a diverse set."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .llm import ClaudeCode
from .profile import Profile
from .prompts import PROPOSE, PROPOSE_SCHEMA
from .util import log, slugify
from .workspace import Workspace

STOP = {"a", "an", "the", "to", "for", "of", "and", "or", "in", "on", "with", "add", "support",
        "option", "options", "new", "click", "allow", "when", "by", "per", "via"}


def propose(agent: ClaudeCode, ws: Workspace, profile: Profile, base_commit: str, worktree: Path,
            n: int = 12) -> list[dict]:
    upstream = ws.upstream_changelog_delta(base_commit)
    subjects = ws.upstream_commit_subjects(base_commit)
    upstream_txt = (upstream + "\n\nUpstream commit subjects:\n- " + "\n- ".join(subjects))[:12000]
    prompt = PROPOSE.format(
        repo=profile.display_name, language=profile.language, base_commit=base_commit,
        base_ref=profile.base_ref, source_dirs=", ".join(profile.source_dirs), test_dir=profile.test_dir,
        changelog=profile.changelog, n=n, upstream_changes=upstream_txt or "(none)",
        categories="\n".join(f"- {c}" for c in profile.categories),
    )
    res = agent.run(prompt, cwd=worktree, task="_factory", stage="propose", schema=PROPOSE_SCHEMA,
                    budget=8.0, timeout=3000)
    if not res.structured:
        raise RuntimeError("proposer returned no structured output")
    cands = res.structured["candidates"]
    for c in cands:
        c["category"] = c["category"].split(":")[0].strip()
        c["slug"] = slugify(c["title"], 40)
    return cands


def leak_check(ws: Workspace, base_commit: str, cand: dict) -> list[str]:
    """Return the new symbols of `cand` that upstream added after the base commit."""
    leaks = []
    for sym in cand.get("new_symbols", []):
        # check the bare identifier (e.g. `Option(foo=...)` -> foo, `Context.bar` -> bar)
        for ident in re.findall(r"[A-Za-z_][A-Za-z0-9_]{3,}", sym):
            if ident in {"click", "self", "None", "True", "False", "str", "int", "bool", "list"}:
                continue
            if ws.upstream_symbol_exists(ident, base_commit):
                leaks.append(ident)
    return sorted(set(leaks))


def _tokens(c: dict) -> set[str]:
    text = " ".join([c["title"], c["summary"], " ".join(c.get("public_api", []))]).lower()
    return {w for w in re.findall(r"[a-z_]{3,}", text) if w not in STOP}


def distance(a: dict, b: dict) -> float:
    """0 = same task, 1 = completely different (category, modules, vocabulary)."""
    cat = 0.0 if a["category"] == b["category"] else 1.0
    ma, mb = set(a.get("modules", [])), set(b.get("modules", []))
    mod = 1.0 - (len(ma & mb) / len(ma | mb) if ma | mb else 0.0)
    ta, tb = _tokens(a), _tokens(b)
    voc = 1.0 - (len(ta & tb) / len(ta | tb) if ta | tb else 0.0)
    return round(0.45 * cat + 0.25 * mod + 0.30 * voc, 4)


def select_diverse(cands: list[dict], k: int, min_behavior_change: int = 1) -> list[dict]:
    """Greedy max-min diversity selection, seeded by realism, with a quota for behaviour changes."""
    pool = sorted(cands, key=lambda c: (-c.get("realism", 5), c["title"]))
    chosen: list[dict] = []
    bc = [c for c in pool if c["kind"] == "behavior_change"]
    if bc and min_behavior_change:
        chosen.append(bc[0])
    elif pool:
        chosen.append(pool[0])
    while len(chosen) < min(k, len(pool)):
        need_bc = sum(c["kind"] == "behavior_change" for c in chosen) < min_behavior_change
        bc_left = any(c not in chosen for c in bc)
        best, best_score = None, -1.0
        for c in pool:
            if c in chosen or (need_bc and bc_left and c["kind"] != "behavior_change"):
                continue
            score = min(distance(c, s) for s in chosen) + 0.02 * c.get("realism", 5)
            if score > best_score:
                best, best_score = c, score
        if best is None:
            break
        chosen.append(best)
    return chosen


def diversity_matrix(tasks: list[dict]) -> dict:
    names = [t["slug"] for t in tasks]
    matrix = [[distance(a, b) for b in tasks] for a in tasks]
    off = [matrix[i][j] for i in range(len(tasks)) for j in range(len(tasks)) if i < j]
    return {"tasks": names, "matrix": matrix,
            "min_pairwise": min(off) if off else None,
            "mean_pairwise": round(sum(off) / len(off), 4) if off else None}


def run_proposal(agent, ws, profile, base_commit, worktree, out_dir: Path, n: int, k: int) -> list[dict]:
    cands = propose(agent, ws, profile, base_commit, worktree, n=n)
    accepted, rejected = [], []
    for c in cands:
        leaks = leak_check(ws, base_commit, c)
        if leaks:
            c["rejected_reason"] = f"exists upstream after base commit: {', '.join(leaks)}"
            rejected.append(c)
        else:
            accepted.append(c)
    selected = select_diverse(accepted, k)
    # make slugs unique
    seen: set[str] = set()
    for c in selected:
        while c["slug"] in seen:
            c["slug"] += "-x"
        seen.add(c["slug"])
    (out_dir / "candidates.json").write_text(json.dumps(
        {"accepted": accepted, "rejected": rejected, "selected": [c["slug"] for c in selected]}, indent=2))
    log.info("proposed %d, rejected %d (upstream leak), selected %d", len(cands), len(rejected), len(selected))
    for c in rejected:
        log.info("  rejected: %s (%s)", c["title"], c["rejected_reason"])
    return selected
