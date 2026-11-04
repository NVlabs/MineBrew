#!/bin/bash
set -u
verifier_logs="${VERIFY_LOG_DIR:-/logs/verifier}"
export VERIFY_LOG_DIR="$verifier_logs"
mkdir -p "$verifier_logs"
rm -f "$verifier_logs/reward.txt" "$verifier_logs/reward.json"
node "$(dirname "$0")/verify.cjs" > "$verifier_logs/diagnostics.log" 2>&1 || true
if [ ! -f "$verifier_logs/reward.json" ]; then
  printf '%s\n' '{"comparison":0,"exact_lookup":0,"accessible_presentation":0}' > "$verifier_logs/reward.json"
fi
