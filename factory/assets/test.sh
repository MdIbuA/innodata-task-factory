#!/bin/bash
# Harbor verifier entry point. Runs the repository's own test runner (pytest) on the
# full suite plus the hidden feature tests, then grades FAIL_TO_PASS / PASS_TO_PASS.
set -uo pipefail
mkdir -p /logs/verifier
bash /tests/run_suite.sh "__WORKDIR__" /tests /logs/verifier/results.json | tee /logs/verifier/pytest_tail.txt
python /tests/compute_reward.py /logs/verifier/results.json \
  /tests/fail_to_pass.json /tests/pass_to_pass.json /logs/verifier
