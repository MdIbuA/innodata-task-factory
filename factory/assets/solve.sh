#!/bin/bash
# Oracle: apply the reference implementation patch to the repository at the base commit.
set -euo pipefail
cd "__WORKDIR__"
git apply --whitespace=nowarn /solution/solution.patch
git status --short
