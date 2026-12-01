#!/bin/bash
# Prepare the graded test suite inside the repo and run it with the outcome reporter.
#   run_suite.sh <repo_dir> <tests_bundle_dir> <report_path> [pytest targets...]
# The tests bundle holds: base_commit, protected_paths, overrides/, feature/, tf_reporter.py.
# Used both by the Harbor verifier (tests/test.sh) and by the factory's own Docker probes,
# so the pipeline grades exactly the way Harbor does.
set -uo pipefail
REPO="$1"; BUNDLE="$2"; REPORT="$3"; shift 3
cd "$REPO"
BASE_COMMIT="$(cat "$BUNDLE/base_commit")"

# 1. Restore protected paths (test suite, pytest config) to the base commit:
#    edits an agent made to existing tests or pytest config cannot change the verdict.
while IFS= read -r p; do
  [ -z "$p" ] && continue
  git checkout -q "$BASE_COMMIT" -- "$p" 2>/dev/null || true
  git clean -fdq -- "$p" 2>/dev/null || true
done < "$BUNDLE/protected_paths"

# 1b. Neutralise pytest configuration/plugins an agent could add OUTSIDE the protected paths
#     (e.g. a root conftest.py forcing passes, or a pytest.ini that overrides pyproject.toml):
#     delete untracked ones (ignored files included) and restore tracked ones to the base commit.
git ls-files --others -z -- '*conftest.py' 'pytest.ini' '.pytest.ini' 'tox.ini' 'setup.cfg' \
  | xargs -0 -r rm -f
git ls-tree -r --name-only "$BASE_COMMIT" \
  | grep -E '(^|/)(conftest\.py|pytest\.ini|\.pytest\.ini|tox\.ini|setup\.cfg)$' \
  | while IFS= read -r f; do git checkout -q "$BASE_COMMIT" -- "$f"; done
unset PYTEST_ADDOPTS PYTEST_PLUGINS

# 2. Apply updated versions of existing tests (behaviour-change tasks only).
if [ -d "$BUNDLE/overrides" ]; then cp -a "$BUNDLE/overrides/." "$REPO/"; fi

# 3. Add the hidden feature tests.
cp -a "$BUNDLE/feature/." "$REPO/"

# 4. Run the whole suite (or the given targets); every test outcome is written to $REPORT.
export PYTHONPATH="$BUNDLE${PYTHONPATH:+:$PYTHONPATH}"
TF_REPORT="$REPORT" python -m pytest -p tf_reporter -p no:cacheprovider -q -o console_output_style=classic \
  --tb=short -rfE "$@" 2>&1 | tail -n 60
exit 0
