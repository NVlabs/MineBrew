#!/bin/bash
set -eu
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json
export APP_ROOT="${APP_ROOT:-/app/fieldline}"
node "$(dirname "$0")/verify.cjs" > /logs/verifier/diagnostics.log 2>&1 || {
  if [ ! -f /logs/verifier/reward.json ]; then
    printf '{"discovery":0,"deliberate_gesture":0,"feedback_and_loops":0}\n' > /logs/verifier/reward.json
  fi
}
