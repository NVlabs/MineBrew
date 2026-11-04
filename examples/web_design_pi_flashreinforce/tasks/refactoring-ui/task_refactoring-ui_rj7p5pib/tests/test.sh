#!/usr/bin/env bash
set -uo pipefail
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json
node "$(dirname "$0")/verify.mjs" > /logs/verifier/run.log 2>&1 || true
if [ ! -f /logs/verifier/reward.json ]; then
  printf '%s\n' '{"responsive_layout":0,"labels_and_actions":0,"error_accessibility":0}' > /logs/verifier/reward.json
fi
