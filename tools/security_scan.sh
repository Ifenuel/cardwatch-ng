#!/bin/sh
# Security tools for this repository, run together.
#   1. bandit      static scan of our own Python for risky calls
#   2. OSV         the pinned dependencies against the public vulnerability database
#   3. tests       the attack cases kept in tests/test_security.py
set -e
cd "$(dirname "$0")/.."
echo "== bandit: our own code"
python3 -m bandit -q -r app -f txt || true
echo "== dependencies against the OSV database"
python3 tools/osv_check.py
echo "== the attack tests"
python3 -m pytest -q tests/test_security.py
