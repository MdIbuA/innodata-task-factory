"""Prompts and output schemas for every agent role in the factory.

Design principle: instruction.md is the single source of truth.
  * The implementer and the test writer each see ONLY instruction.md + the base repo,
    never each other's work ("blind" dual authoring).
  * Disagreements are adjudicated against instruction.md, never by weakening tests to
    match whatever the implementation happens to do.
  * The auditor checks every hidden test is derivable from instruction.md, which is what
    makes the task fair to the coding agent being evaluated.
"""

from __future__ import annotations

COMMON_RULES = """\
Ground rules:
- You are working on the {repo} repository checked out at its base commit, in the current directory.
- Do not use the network. Do not try to look up how upstream {repo} implemented anything.
- Only touch files inside the current directory.
"""

# --------------------------------------------------------------------------- proposer
PROPOSE = """\
You are a senior maintainer of {repo} ({language}) designing realistic feature-development
work items. The repository in the current directory is checked out at commit {base_commit}
({base_ref}). Explore it (source in {source_dirs}, tests in {test_dir}, docs, {changelog})
until you understand its architecture and its public API.

Propose {n} candidate tasks. Each must be:
1. A NEW FEATURE or a deliberate CHANGE TO EXISTING BEHAVIOUR that a real {repo} user could
   plausibly request in an issue. Bug fixes, refactors, typing-only, docs-only and
   performance-only changes are OUT OF SCOPE.
2. Implementable on top of the base commit in roughly 40-400 lines of source changes,
   touching real logic (not just a new constant or a trivial alias).
3. Fully testable offline and deterministically through the public API (e.g. CliRunner),
   with observable behaviour that has several distinct rules and edge cases.
4. Backward compatible unless kind is "behavior_change"; a behavior_change must change a
   documented default or rule in a way an issue would argue for.
5. NOT already present at the base commit, and NOT one of the features {repo} added after it.
   These upstream changes happened after the base commit; do not propose them or anything
   overlapping them:
<upstream_changes>
{upstream_changes}
</upstream_changes>
6. Free of security anti-patterns: no tasks about exploiting or creating vulnerabilities,
   no network access, no credentials.

The {n} candidates must be SUBSTANTIVELY different from each other: different behaviour,
different rules, different parts of the codebase. Spread them across these categories,
at most two per category:
{categories}
Include at least two candidates of kind "behavior_change".

For every candidate list `new_symbols`: the exact new public identifiers it introduces
(new parameter names, functions, classes, methods, settings). These are checked
against upstream history to reject features that already exist upstream.
"""

PROPOSE_SCHEMA = {
    "type": "object",
    "properties": {
        "candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "category": {"type": "string"},
                    "kind": {"type": "string", "enum": ["new_feature", "behavior_change"]},
                    "summary": {"type": "string", "description": "3-6 sentences: what and why"},
                    "public_api": {"type": "array", "items": {"type": "string"}},
                    "new_symbols": {"type": "array", "items": {"type": "string"}},
                    "modules": {"type": "array", "items": {"type": "string"},
                                "description": "source files that would change"},
                    "rules": {"type": "array", "items": {"type": "string"},
                              "description": "distinct behavioural rules / edge cases"},
                    "difficulty": {"type": "string", "enum": ["easy", "medium", "hard"]},
                    "realism": {"type": "integer", "minimum": 1, "maximum": 10},
                },
                "required": ["title", "category", "kind", "summary", "public_api",
                             "new_symbols", "modules", "rules", "difficulty", "realism"],
            },
        }
    },
    "required": ["candidates"],
}

# --------------------------------------------------------------------------- spec writer
SPEC = """\
You are writing the task statement (instruction.md) for a coding agent that will implement
a feature in {repo}. The repository in the current directory is at the base commit.

Feature to specify:
<candidate>
{candidate}
</candidate>

First study the relevant code so every name, signature and behaviour you specify fits
the existing architecture and conventions of {repo}. Confirm the feature does not already
exist. If the candidate is underspecified, decide the details yourself the way a careful
{repo} maintainer would.

Then write instruction.md. Requirements:
- Write it like a high-quality GitHub issue / mini design doc from a maintainer:
  "## Summary", "## Motivation", "## Required behaviour" (numbered, precise, testable rules),
  "## API" (exact names, signatures, defaults, types), "## Examples" (short runnable code
  with the exact expected output or exception), "## Compatibility / out of scope".
- Be precise about everything a hidden test could check: exact exception classes, exact
  user-facing message text where it matters, exit codes, ordering, defaults, interaction
  with existing features. If a detail is NOT part of the contract (e.g. exact help-text
  wording), say explicitly that it is unspecified.
- Do not prescribe internal implementation details (private helpers, file layout) unless
  they are part of the public contract. Mention which public module/class it belongs to.
- Never mention tests, test files, hidden tests, grading, or this factory.
- 350-1000 words. Markdown.

Return the full instruction.md text in `instruction_md`.
"""

SPEC_SCHEMA = {
    "type": "object",
    "properties": {
        "instruction_md": {"type": "string"},
        "feature_exists_already": {"type": "boolean"},
        "notes": {"type": "string"},
    },
    "required": ["instruction_md", "feature_exists_already"],
}

# --------------------------------------------------------------------------- implementer
IMPLEMENT = """\
You are an expert {repo} contributor. Implement the feature described in
TASK_INSTRUCTION.md (in the current directory) on top of this checkout.

- Follow the instruction exactly; it is the contract. Where it is silent, follow the
  existing conventions of {repo}.
- Production quality: clean code consistent with the surrounding style, type hints where
  the codebase uses them, docstrings for new public API, update the relevant docs page and
  add an entry to {changelog} under the unreleased/next version.
- Keep every existing behaviour not covered by the instruction unchanged.
- Verify: write throwaway checks if useful, and run the existing suite with
  `python -m pytest -q -x -p no:cacheprovider {test_dir}`. Some tests about the `less`
  pager may fail because `less` is not installed; ignore only those.
- Do not modify existing tests unless the instruction changes the behaviour they check.
  Do not leave new test files behind; tests are written separately.
- Do NOT edit TASK_INSTRUCTION.md.
When finished, reply with a short summary of the change.
"""

# --------------------------------------------------------------------------- test writer
TESTS = """\
You are a meticulous QA engineer for {repo}. Write the hidden acceptance tests for the
feature described in TASK_INSTRUCTION.md (current directory). The feature is NOT implemented
in this checkout; you are writing tests from the specification alone, as in test-first
development. Your tests will be run against independent implementations.

Write them in `{feature_test_path}` using pytest and the repository's existing testing style
(look at {test_dir}/ and its conftest.py fixtures, e.g. `runner`).

Rules:
- Every assertion must follow directly from TASK_INSTRUCTION.md. Do not test details the
  instruction leaves unspecified (e.g. exact help wording if not given) and do not assume
  any particular internal implementation; use only the public API the instruction defines.
- Cover every numbered rule of "Required behaviour", the examples, the edge cases and the
  error paths; also check the feature does not break related existing behaviour where the
  instruction says it must be preserved. Aim for 10-25 focused test functions with
  descriptive names; parametrize where natural.
- A trivially wrong implementation must fail: assert on concrete values, not just
  "no exception".
- Deterministic, offline, fast (< 2s total), no sleeping, no reliance on the terminal or
  on environment variables other than ones the test sets via monkeypatch.
- Import names lazily inside tests or at module level, but the module must still be
  importable by pytest's collector if a symbol is missing: prefer `click.<name>` attribute
  access inside test bodies over `from click import <new_name>` at module level, so each test
  fails individually rather than the whole file erroring at collection.
{behavior_change_rule}
- Check the file at least collects:
  `python -m pytest --collect-only -q -p no:cacheprovider {feature_test_path}`.
- Do NOT implement the feature and do NOT edit files under {source_dirs} or TASK_INSTRUCTION.md.
Reply with a one-paragraph summary of what the tests cover.
"""

BEHAVIOR_CHANGE_RULE = """\
- This task CHANGES existing behaviour. Find existing tests in {test_dir}/ whose expectations
  contradict the new behaviour in TASK_INSTRUCTION.md and update exactly those assertions
  in place (keep everything else in those files untouched)."""

# --------------------------------------------------------------------------- adjudicator
ADJUDICATE = """\
You are the lead maintainer reviewing a feature for {repo}. The current directory contains
the base checkout plus (a) an implementation of TASK_INSTRUCTION.md written by one engineer
and (b) acceptance tests written independently by another engineer from the same
instruction. TASK_INSTRUCTION.md is the contract.

Running the graded suite produced these problems:
<problems>
{problems}
</problems>

For EACH problem decide who is wrong according to TASK_INSTRUCTION.md and fix that side:
- If the implementation violates the instruction, fix the implementation (files under
  {source_dirs}).
- If a test asserts something the instruction does not state, or contradicts it, fix or
  delete that test assertion. Never weaken a test that correctly encodes the instruction.
- If an existing test (not a feature test) now fails, the implementation broke backward
  compatibility: fix the implementation, unless TASK_INSTRUCTION.md explicitly changes that
  behaviour, in which case update that existing test's expectation.
- If the instruction itself is genuinely ambiguous on the point, you may clarify
  TASK_INSTRUCTION.md with a precise sentence that resolves it in favour of the more
  natural behaviour, without changing what it already requires.
Use `python -m pytest -q -p no:cacheprovider <paths>` to check (tests about the `less` pager
may fail because `less` is missing; ignore those). Stop when the feature tests pass and
nothing else regressed.
Reply with a short log: for each problem, which side you fixed and why.
"""

STRENGTHEN = """\
You are a meticulous QA engineer for {repo}. The current directory contains the base checkout
plus an implementation of TASK_INSTRUCTION.md and the acceptance tests in {test_files}.

Mutation testing found deliberately broken variants of the implementation that the
acceptance tests do NOT detect. Each mutant is a small change to the implementation:
<surviving_mutants>
{mutants}
</surviving_mutants>

Add or sharpen tests in {test_files} so that the mutants that violate TASK_INSTRUCTION.md
are detected. Rules:
- Every new assertion must follow from TASK_INSTRUCTION.md; if a mutant does not violate the
  instruction (an equivalent or unspecified behaviour), leave it alone.
- Do not edit the implementation or TASK_INSTRUCTION.md.
- Run `python -m pytest -q -p no:cacheprovider {test_files}`: all tests must still pass
  against the current (correct) implementation.
Reply with which mutants you targeted and how.
"""

# --------------------------------------------------------------------------- auditor
AUDIT = """\
You are auditing a coding task for fairness and clarity before it is used to evaluate
AI coding agents. The agent will see ONLY the instruction below and the {repo} repository at
the base commit (current directory). It is then graded by hidden tests.

<instruction_md>
{instruction}
</instruction_md>

<hidden_tests>
{tests}
</hidden_tests>

<reference_solution_diff>
{solution}
</reference_solution_diff>

Check:
1. Is every hidden test assertion derivable from the instruction (names, signatures,
   messages, exit codes, ordering, defaults)? A competent engineer who never saw the tests
   must be able to pass them.
2. Is the instruction unambiguous, self-contained and realistic (reads like a real issue)?
3. Does it leak the solution (code that should be written) beyond the public API contract?
4. Is the task a feature / behaviour change (not a bug fix)?

If the hidden tests rely on details missing from the instruction, produce a revised
instruction that adds those details as requirements (keep the same structure and
style, do not mention tests). If no change is needed, set revised_instruction_md to "".
"""

AUDIT_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["pass", "revised", "reject"]},
        "issues": {"type": "array", "items": {"type": "string"}},
        "revised_instruction_md": {"type": "string"},
        "clarity_score": {"type": "integer", "minimum": 1, "maximum": 10},
        "realism_score": {"type": "integer", "minimum": 1, "maximum": 10},
        "difficulty": {"type": "string", "enum": ["easy", "medium", "hard"]},
        "expert_minutes": {"type": "integer"},
    },
    "required": ["verdict", "issues", "revised_instruction_md", "clarity_score",
                 "realism_score", "difficulty", "expert_minutes"],
}
