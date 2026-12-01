"""Mutation testing of the reference solution.

Mutants are small, plausible bugs injected only into lines the solution ADDED to Python
source files (comparison flips, boolean operator swaps, negated conditions, removed
raises, altered returns, off-by-one constants, ...). A good hidden test suite must fail on
most of them. Kill rate = killed / valid mutants. A mutant is "killed" if any
FAIL_TO_PASS test does not pass with it.
"""

from __future__ import annotations

import ast
import random
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from .util import run

OPERATORS: list[tuple[str, str, str]] = [
    # (name, regex, replacement)
    ("eq->ne", r"(?<![=!<>])==(?!=)", "!="),
    ("ne->eq", r"!=", "=="),
    ("le->lt", r"<=", "<"),
    ("ge->gt", r">=", ">"),
    ("lt->le", r"(?<![<-])<(?![=<])", "<="),
    ("gt->ge", r"(?<![>-])>(?![=>])", ">="),
    ("and->or", r"\band\b", "or"),
    ("or->and", r"\bor\b", "and"),
    ("drop-not", r"\bnot\s+", ""),
    ("is->is-not", r"\bis\b(?!\s+not)", "is not"),
    ("in->not-in", r"(?<!not )\bin\b(?=\s)", "not in"),
    ("true->false", r"\bTrue\b", "False"),
    ("false->true", r"\bFalse\b", "True"),
    ("plus->minus", r"(?<=\s)\+(?=\s)", "-"),
    ("minus->plus", r"(?<=\s)-(?=\s)", "+"),
    ("int+1", r"(?<![\w.])([1-9])(?![\w.])", None),  # handled specially
    ("break->continue", r"\bbreak\b", "continue"),
    ("continue->break", r"\bcontinue\b", "break"),
    ("min->max", r"\bmin\(", "max("),
    ("max->min", r"\bmax\(", "min("),
]


@dataclass
class Mutant:
    id: str
    file: str
    line: int
    operator: str
    original: str
    mutated: str
    patch: str = ""
    killed: bool | None = None


def _docstring_lines(tree: ast.AST) -> set[int]:
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(getattr(node, "value", None), ast.Constant) \
                and isinstance(node.value.value, str):
            lines.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    return lines


def added_lines(patch: str, suffix: str = ".py") -> dict[str, list[int]]:
    """Map file -> line numbers (in the new file) added by a unified diff."""
    result: dict[str, list[int]] = {}
    current = None
    new_line = 0
    for line in patch.splitlines():
        if line.startswith("+++ "):
            path = line[4:].strip()
            current = path[2:] if path.startswith("b/") else None
            if current and not current.endswith(suffix):
                current = None
            continue
        m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@", line)
        if m:
            new_line = int(m.group(1))
            continue
        if current is None or line.startswith("--- "):
            continue
        if line.startswith("+"):
            result.setdefault(current, []).append(new_line)
            new_line += 1
        elif line.startswith("-"):
            continue
        else:
            new_line += 1
    return result


def _strip_strings(code: str) -> str:
    """Blank out string literals so operators inside messages are not mutated."""
    return re.sub(r"(\"[^\"\\]*(?:\\.[^\"\\]*)*\"|'[^'\\]*(?:\\.[^'\\]*)*')",
                  lambda m: " " * len(m.group(0)), code)


def _line_mutations(line: str) -> list[tuple[str, str]]:
    masked_line = _strip_strings(line)
    if "#" in masked_line:
        idx = masked_line.index("#")
        code, comment = line[:idx], line[idx:]
    else:
        code, comment = line, ""
    masked = _strip_strings(code)
    stripped = code.strip()
    out: list[tuple[str, str]] = []
    if not stripped or stripped.startswith(("def ", "class ", "@", "import ", "from ")):
        return out
    for name, pattern, repl in OPERATORS:
        for m in re.finditer(pattern, masked):
            if name == "int+1":
                new_code = code[: m.start()] + str(int(m.group(1)) + 1) + code[m.end():]
            else:
                new_code = code[: m.start()] + repl + code[m.end():]
            out.append((name, new_code + comment))
            break  # first occurrence per operator per line
    indent = code[: len(code) - len(code.lstrip())]
    if stripped.startswith("raise "):
        out.append(("raise->pass", f"{indent}pass"))
    m = re.match(r"return\s+(.+)$", stripped)
    if m and m.group(1).strip() not in ("None", "True", "False"):
        out.append(("return->None", f"{indent}return None"))
    m = re.match(r"(el)?if\s+(.+):\s*$", stripped)
    if m:
        out.append(("negate-if", f"{indent}{m.group(1) or ''}if not ({m.group(2)}):"))
    return out


def generate_mutants(solved_repo: Path, solution_patch: str, max_mutants: int = 40,
                     seed: int = 7) -> list[Mutant]:
    """Create mutants in `solved_repo` (base + solution) one at a time, capturing each
    as a full patch relative to the base commit."""
    candidates: list[Mutant] = []
    for rel, lines in added_lines(solution_patch).items():
        path = solved_repo / rel
        if not path.exists():
            continue
        text = path.read_text()
        try:
            doc_lines = _docstring_lines(ast.parse(text))
        except SyntaxError:
            continue
        file_lines = text.splitlines(keepends=True)
        for ln in lines:
            if ln in doc_lines or ln > len(file_lines):
                continue
            original = file_lines[ln - 1].rstrip("\n")
            for op, mutated in _line_mutations(original):
                if mutated == original:
                    continue
                new_lines = list(file_lines)
                new_lines[ln - 1] = mutated + "\n"
                try:
                    compile("".join(new_lines), rel, "exec")
                except SyntaxError:
                    continue
                candidates.append(Mutant(f"{rel}:{ln}:{op}", rel, ln, op, original, mutated))
    rng = random.Random(seed)
    if len(candidates) > max_mutants:
        # keep operator/line diversity: shuffle then prefer unseen lines first
        rng.shuffle(candidates)
        seen_lines: set[tuple[str, int]] = set()
        first, rest = [], []
        for m in candidates:
            (rest if (m.file, m.line) in seen_lines else first).append(m)
            seen_lines.add((m.file, m.line))
        candidates = (first + rest)[:max_mutants]
    return candidates


def mutant_patch(solved_repo: Path, base_commit: str, mutant: Mutant, solution_paths: list[str]) -> str:
    path = solved_repo / mutant.file
    original_text = path.read_text()
    lines = original_text.splitlines(keepends=True)
    lines[mutant.line - 1] = mutant.mutated + "\n"
    path.write_text("".join(lines))
    try:
        run(["git", "add", "-N", "--", *solution_paths], cwd=solved_repo, check=False)
        return run(["git", "diff", "--binary", base_commit, "--", *solution_paths], cwd=solved_repo).stdout
    finally:
        path.write_text(original_text)


def evaluate_mutants(env, bundle: Path, mutants: list[Mutant], f2p: list[str], targets: list[str],
                     workers: int = 3) -> dict:
    def judge(m: Mutant) -> Mutant:
        res = env.probe(bundle, [m.patch], targets=targets, timeout=180)
        tests = res.get("tests", {})
        m.killed = bool(res.get("patch_failed") or res.get("timeout")) or any(tests.get(t) != "passed" for t in f2p)
        return m

    with ThreadPoolExecutor(max_workers=workers) as pool:
        judged = list(pool.map(judge, mutants))
    killed = [m for m in judged if m.killed]
    survived = [m for m in judged if not m.killed]
    rate = (len(killed) / len(judged)) if judged else 1.0
    return {
        "total": len(judged),
        "killed": len(killed),
        "kill_rate": round(rate, 3),
        "survivors": [
            {"id": m.id, "operator": m.operator, "original": m.original.strip(), "mutated": m.mutated.strip()}
            for m in survived
        ],
    }
