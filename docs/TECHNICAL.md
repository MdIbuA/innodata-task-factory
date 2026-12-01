# Technical explanation

Innodata AI Hackathon · Track 1 (Coding Task Factory) · target repository **pallets/click**

## 1. Problem framing

A task is only useful for evaluating coding agents if it is all of the following:

| Property | What breaks without it | How the factory enforces it |
|---|---|---|
| **Valid** | nop scores > 0 or oracle < 1, so the reward is noise | Every task is graded inside its own Docker image (base vs. solution) before packaging, then again through the real Harbor CLI (`nop` → 0.0, `oracle` → 1.0) |
| **Fair** | Agents fail because of hidden requirements, not because of skill | instruction.md is the single source of truth. Tests are written *blind* from it, and an auditor checks that every assertion is derivable from it |
| **Discriminative** | Weak tests pass wrong implementations | Mutation testing on the reference solution. Surviving mutants trigger a test-strengthening round |
| **Novel / leak-free** | The task exists upstream and is memorized, or the solution is reachable in git history | Upstream-symbol leak check against `origin/main`. Agents and task images only ever contain the single base commit (depth-1 fetch, no remotes) |
| **Varied** | Five rewordings of one feature | Category taxonomy in the proposal prompt, plus greedy max-min diversity selection over category, touched modules and vocabulary. A pairwise distance matrix is reported |
| **Repeatable** | Works once on a laptop | Deterministic image (pinned image, pinned pytest, exact commit). Test IDs are kept only if stable across repeated runs. One command regenerates everything |

## 2. Architecture

```
profiles/click.toml ──► Workspace ──► sanitized base-only repo (1 commit, no remotes)
                                 └─► DockerEnv: image built once per base commit
                                                 │
   ┌──────────── propose (read-only agent) ──────┘
   │   12 ideas → upstream leak check → diversity selection (5 + 3 spares)
   ▼
   per task, 3 tasks in parallel (TaskBuilder):
   spec writer ─► instruction.md
        ├─► implementer  (sees instruction only) ─► solution.patch
        └─► test writer  (sees instruction only) ─► hidden tests (+ updated existing tests)
   grade in Docker: base vs base+solution ─► problems? ─► adjudicator (≤3 rounds)
   mutation testing ─► kill rate < 70%? ─► strengthen tests ─► re-grade ─► keep the better suite
   fairness audit ─► instruction clarified if tests rely on unstated details
   stability re-runs ─► FAIL_TO_PASS / PASS_TO_PASS ─► Harbor task package
   │
   ▼
   Harbor validation matrix (harbor run -a nop / -a oracle) ─► VALIDATION_REPORT.md
```

### Grading model (identical in the pipeline and in Harbor)

`tests/run_suite.sh` is shared by the factory's own probes and by the Harbor verifier (`tests/test.sh`):

1. **Restore protected paths** (`tests/`, `pyproject.toml`) to the base commit. An agent that edits
   existing tests or pytest config cannot change the verdict.
   Untracked pytest config and plugins anywhere in the repo (`conftest.py`, `pytest.ini`, `tox.ini`,
   `setup.cfg`, gitignored ones included) are deleted, tracked ones are restored, and
   `PYTEST_ADDOPTS`/`PYTEST_PLUGINS` are cleared. Our own red team (`taskfactory anticheat`) found that
   without this step a root `conftest.py` forcing passes scored **1.0 with nothing implemented**. With
   it, all 30 cheat attempts across the 6 tasks score 0.0.
2. Copy in `tests/overrides/` (existing tests updated for behaviour-change tasks) and `tests/feature/`
   (the hidden feature tests).
3. Run the **full** pytest suite with a tiny reporter plugin (`tf_reporter.py`) that records one outcome
   per node id. A setup or teardown error counts as a failure.
4. `compute_reward.py` applies the spec. If any PASS_TO_PASS test fails, the reward is 0.0. Otherwise the
   reward is the fraction of FAIL_TO_PASS tests that pass. A missing report means 0.0.

FAIL_TO_PASS is *computed*, not declared: the tests that fail at the base commit and pass with the
reference solution. PASS_TO_PASS is the tests that pass in both. A test that passes at base but fails with
the solution is a regression, and the adjudicator must resolve it. This is the SWE-bench construction
applied to synthetic features.

## 3. Design decisions and assumptions

- **Instruction-first, blind dual authoring.** If one agent writes both the code and the tests, the tests
  encode that implementation's quirks, and other correct implementations fail. Here the implementer and
  the test writer run in parallel in separate worktrees and see only `instruction.md`. Disagreements are
  real signal: either the spec is ambiguous or one side is wrong. The adjudicator decides against the
  instruction and is explicitly forbidden from weakening a test that encodes it. Its only lever on the
  spec is a clarifying sentence.
- **Mutation testing instead of "LLM, are these tests good?"** Mutants are generated mechanically, only
  on lines the solution added (comparison and boolean flips, negated conditions, `raise`→`pass`,
  `return X`→`return None`, constants off by one, and so on). String literals, comments and docstrings
  are never mutated. The kill rate is an objective, reproducible measure of test strength.
- **Fairness audit.** This is the last LLM step. It sees the instruction, the hidden tests and the
  solution, and it may only add missing requirements to the instruction. It never changes code or tests,
  so it cannot break validity.
- **Leak prevention, two layers.** (a) A *semantic* layer: the proposer gets the upstream changelog delta
  and commit subjects after the base commit, as a "do not propose" list. (b) A *mechanical* layer: every
  new public identifier a candidate declares is `git grep`-ed in `origin/main` (and must not be new
  there). Task images use `git fetch --depth 1 <sha>`, so future history is not in the container.
- **Agent sandboxing.** Each role is a headless Claude Code session (`claude -p`) with
  `--permission-mode dontAsk` and an explicit tool allow-list (read/edit files, `python`, `pytest`,
  `git diff/status`). There is no web access, no sub-agents and no arbitrary shell. MCP servers and user
  settings are stripped, and each call has a `--max-budget-usd` cap. The full JSON result of every call
  (prompt, cost, turns, output) is archived under `runs/<id>/transcripts/`.
- **Behaviour changes are first-class.** The test writer may update existing tests whose expectations
  the instruction changes. Those files ship as `tests/overrides/`, and their changed tests become
  FAIL_TO_PASS automatically.
- **Environment-dependent tests.** The image does not install `less`, so click's 24 `less`-pager tests
  fail at base inside the container. They are excluded from PASS_TO_PASS by construction (they never pass
  at base), so grading is deterministic and identical on any machine. Installing `less` with apt would
  have made the image depend on Debian mirror availability. *(Upstream CI has `less`; nothing about the
  feature tasks depends on it.)*
- **Optional `extra-certs/` hook.** Every `environment/` has an `extra-certs/` directory that holds only a
  README in shipped tasks. Passing `--extra-ca` puts a CA bundle into a *temporary copy* for building
  behind a TLS-intercepting proxy (as in our development sandbox). Shipped tasks are never modified.

## 4. Task variation strategy

1. **Taxonomy-driven ideation.** The proposer must spread 12 ideas over 10 click-specific categories
   (parameter types, option semantics, cross-parameter constraints, command structure, help formatting,
   context lifecycle, testing utilities, terminal UI, shell completion, errors and exit codes), with at
   most two per category and at least two behaviour changes.
2. **Diversity selection.** Pairwise distance = 0.45·[different category] + 0.25·(1 − Jaccard of touched
   modules) + 0.30·(1 − Jaccard of title/summary/API vocabulary). Selection is greedy max-min, seeded with
   the most realistic behaviour-change candidate. The report prints the full distance matrix.
3. **Spares.** Three extra candidates replace tasks that fail a quality gate, so the factory still
   delivers five distinct tasks without hand-editing.

## 5. Reused components

- **Harbor 0.25.x**: task format, Docker orchestration, `nop` and `oracle` agents, verifier.
- **Claude Code CLI (headless)**: the agent runtime for every LLM role.
- **pytest** (click's own runner, pinned to the version in click's `uv.lock`: 9.0.2).
- **Docker** (`python:3.12-bookworm` base image).
- Everything else (leak check, diversity selection, grading scripts, mutation engine, adjudication loop,
  reporting) was written for this project and uses only the Python standard library.

## 6. Models and tools declared

| Use | Tool / model |
|---|---|
| All pipeline agent roles (propose, spec, implement, tests, adjudicate, strengthen, audit) | Claude Code CLI in headless mode, default Claude model of the account (override with `--model`) |
| Development of this repository | Claude Code |
| Validation | Harbor 0.25.0, Docker 29 |
| Demo video narration | Kokoro-82M (open-source TTS, Apache-2.0), `am_michael` voice; captions and on-screen data come from `evidence/` |

## 7. Known limitations and next steps

- The mutation engine is line-level and regex-based, and some mutants are *equivalent* (they cannot be
  detected by any correct test), so 100% kill is not expected. An AST-based engine with equivalence
  filtering would sharpen the signal.
- Python-only for now. The architecture is profile-driven (`profiles/*.toml`). Supporting zod or jsoncpp
  needs a vitest or ctest reporter in place of `tf_reporter.py`; the rest is language-agnostic.
- Next step: difficulty calibration by running real agents (`harbor run -a claude-code` etc.) on each
  task and keeping tasks with a pass rate in a target band.
