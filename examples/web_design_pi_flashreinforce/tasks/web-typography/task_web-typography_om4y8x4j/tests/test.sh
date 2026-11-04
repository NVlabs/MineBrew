#!/bin/bash
set -eu
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt
python3 /tests/verify.py > /logs/verifier/runner.log 2>&1 || {
  printf '%s\n' '{"financial_figures":0,"prose_figures":0,"font_features":0}' > /logs/verifier/reward.json
}
