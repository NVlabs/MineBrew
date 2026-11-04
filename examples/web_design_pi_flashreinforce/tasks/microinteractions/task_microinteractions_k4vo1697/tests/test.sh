#!/bin/bash
set -uo pipefail
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt
export NODE_PATH="${NODE_PATH:-/opt/browser/node_modules}"
node "$(dirname "$0")/verify.cjs" > /logs/verifier/run.log 2>&1 || {
  printf '{"actual_progress":0,"background_feedback":0,"recovery":0}\n' > /logs/verifier/reward.json
}
