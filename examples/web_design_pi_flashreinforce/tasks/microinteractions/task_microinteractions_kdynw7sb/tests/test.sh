#!/bin/bash
set -uo pipefail
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt
export PLANNER_ROOT="${PLANNER_ROOT:-/app/planner}"
node "$(dirname "$0")/verify.mjs" > /logs/verifier/diagnostics.log 2>&1 || {
  printf '{"control":0,"response":0,"durability":0}\n' > /logs/verifier/reward.json
}
