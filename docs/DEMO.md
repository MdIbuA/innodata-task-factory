# Walkthrough demo script (about 4 minutes)

Record the terminal plus an editor. Pre-build the Docker image once (`taskfactory propose`) so the build
step is cached on camera.

| Time | Show | Say |
|---|---|---|
| 0:00 | README diagram | "We built a factory that produces tasks, not individual tasks. Point it at click at a pinned release, and it invents, specifies, implements, tests and validates features in Harbor format." |
| 0:20 | `profiles/click.toml` | "Everything repo-specific lives in a profile: commit, image, test runner, protected paths, and a feature taxonomy that forces variety." |
| 0:40 | `taskfactory run --tasks 5 ...` (sped up) and the log | "The proposer brainstorms 12 features. Each one's new symbols are grepped against upstream main, and anything click added after 8.5.1 is rejected. Then max-min diversity selection picks 5 plus spares." |
| 1:20 | log lines for `implement` and `tests` running in parallel | "Key idea: blind dual authoring. One agent implements and another writes tests, and both see only instruction.md. When they disagree, an adjudicator decides against the spec and is never allowed to weaken a correct test." |
| 1:50 | `runs/<id>/VALIDATION_REPORT.md`: mutation column | "We then inject bugs into the reference solution: flipped comparisons, removed raises, off-by-ones. The hidden tests must catch them. Weak suites get a strengthening round." |
| 2:20 | one `instruction.md` next to its test file | "A fairness auditor checks that every assertion is derivable from the instruction, so an agent fails for lack of skill, not for hidden requirements." |
| 2:50 | `tasks/<task>/tests/run_suite.sh` | "Grading restores the original test suite first, so a cheating agent cannot edit tests. It runs the whole suite. Any regression gives 0, otherwise the reward is the fraction of feature tests passing." |
| 3:15 | `taskfactory validate tasks/`, the reward table | "Here is the official matrix: nop gives 0.0 and oracle gives 1.0 on every task." |
| 3:40 | report: diversity matrix and cost | "Five substantively different tasks, at about $N each, fully reproducible from one command." |
