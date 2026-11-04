#!/bin/bash
set -uo pipefail
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.json /logs/verifier/reward.txt
node "$(dirname "$0")/verify.cjs" /logs/verifier > /logs/verifier/runner.log 2>&1
if [ ! -f /logs/verifier/reward.json ]; then
  printf '%s\n' '{"responsive_delivery":0,"stable_reading":0,"deferred_effect":0}' > /logs/verifier/reward.json
fi
