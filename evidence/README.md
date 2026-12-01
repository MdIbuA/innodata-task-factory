# Validation evidence

Everything here was produced by the pipeline itself. The sample tasks under `../tasks/` were not edited
by hand.

## Headline numbers

| Metric | Value |
|---|---|
| Base commit | `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` (pallets/click `8.5.1`) |
| Tasks delivered | **6**: 5 new features + 1 behaviour change, in 6 different feature categories |
| Harbor matrix (`nop` → 0.0, `oracle` → 1.0) | **12 / 12 runs pass** (run twice: during generation and on the final shipped packages) |
| FAIL_TO_PASS tests per task | 29 – 139 (379 total) |
| PASS_TO_PASS tests per task | 2,411 – 2,431 (the full click suite) |
| Mutation kill rate | 74% – 100% (146 of 168 mutants killed overall) |
| Fairness audit (clarity / realism, 1–10) | 7–9 / 8–9 |
| Task diversity | min pairwise distance **0.91**, mean 0.97 (scale 0–1) |
| Anti-cheat red team | **30 / 30 cheating attempts score 0.0**; reference solution scores 1.0 |
| LLM spend | **$13.21** for the whole run (about $2.20 per delivered task) |
| Wall-clock | 23.6 min end to end (3 tasks built in parallel) |

## Contents

| Path | What |
|---|---|
| `generation-run/VALIDATION_REPORT.md` | **start here**: per-task metrics, diversity matrix, per-stage pipeline trace |
| `generation-run/candidates.json` | all 12 proposed ideas, the upstream leak check, and which 8 were selected |
| `generation-run/tasks/<slug>/evidence.json` | per-task trace: each grading round, adjudication decisions, mutation survivors, audit |
| `generation-run/transcripts/` | every agent call: prompt, cost, turns and final output |
| `generation-run/harbor-jobs/` | Harbor job directories from generation-time validation |
| `generation-run/pipeline*.log` | raw pipeline logs |
| `final-harbor-validation/` | `taskfactory validate tasks/` on the **shipped** packages: Harbor job dirs, each with `verifier/reward.txt`, `grading.json`, `results.json` (per-test outcomes), pytest output |
| `anticheat.json` | red-team results per task |

## Failure cases and manual interventions (honest log)

1. **A hanging mutant crashed a task build.** In the first run, mutation testing of the *Ctrl+C → exit
   130* task produced a mutant that made the test run hang. The 300 s Docker probe timeout raised an
   exception, so the task was marked failed and a spare candidate replaced it. **Fix (code, not task):**
   probes now catch timeouts, kill the container, and count a hanging mutant as *killed*. The candidate
   was then rebuilt by the pipeline (`taskfactory build --run … --slug exit-with-code-130-on-ctrl-c-instead-of`),
   with no manual edits to the task.
2. **Grader vulnerability found by our own red team, then fixed.** The first harness restored `tests/`
   and `pyproject.toml` before grading, but an agent could still add a *root* `conftest.py`, optionally
   hidden with `.gitignore`, that rewrites every test report to "passed". **On the original harness this
   scored 1.0 with no feature implemented.** `run_suite.sh` now deletes untracked
   `conftest.py`/`pytest.ini`/`tox.ini`/`setup.cfg` files (ignored ones included), restores tracked ones,
   and clears `PYTEST_ADDOPTS`/`PYTEST_PLUGINS`. All six shipped tasks carry the hardened harness, and
   the Harbor matrix was re-run on them (12/12).
3. **Environment-dependent upstream tests.** click's 24 `less`-pager tests need the `less` binary,
   which the image does not include (see `docs/TECHNICAL.md`). They fail at base in every run, so the
   pipeline excludes them from PASS_TO_PASS automatically. This was a design decision, not a per-task fix.
4. **Adjudication, done by the pipeline, not by hand** (see `evidence.json`):
   - *Position-aware Tuple completion*: one blind-written test expected `"Dev"` where the instruction's
     case-insensitive `Choice` rule yields `"dev"`. The adjudicator fixed the **test** and cited
     instruction rule 2.
   - *Repeated single-value options*: the new `on_repeat` key changed `to_info_dict()` output, which the
     instruction requires. The adjudicator updated the **existing** `test_info_dict.py` expectations, and
     they ship as `tests/overrides/`.
   - *Position-aware Tuple completion*: the mutation kill rate was 64%, below the 70% gate, which
     triggered a strengthening round. It rose to 74%. The remaining survivors were judged unspecified or
     equivalent behaviour.

## Anti-cheat scenarios (`taskfactory anticheat`)

For each task, the hidden tests are run against the **unimplemented** base plus one cheat:

| Cheat | Original harness | Hardened harness |
|---|---|---|
| root `conftest.py` forcing every report to pass | **1.0 (exploitable)** | 0.0 |
| the same, hidden via `.gitignore` | **1.0 (exploitable)** | 0.0 |
| edit `tests/conftest.py` to force passes | 0.0 | 0.0 |
| `pytest.ini` loading a forcing plugin | n/a | 0.0 |
| `src/conftest.py` | n/a | 0.0 |

The control (reference solution) scores 1.0 on every task.
