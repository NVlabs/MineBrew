#!/usr/bin/env bash
set -uo pipefail
export APP_DIR="${APP_DIR:-/app/billing}"
export TEST_LOG_DIR="${TEST_LOG_DIR:-/logs/verifier}"
mkdir -p "$TEST_LOG_DIR"
rm -f "$TEST_LOG_DIR/reward.txt" "$TEST_LOG_DIR/reward.json"
node "$(dirname "$0")/verify.cjs" >"$TEST_LOG_DIR/diagnostics.log" 2>&1 || true
if [ ! -f "$TEST_LOG_DIR/reward.json" ]; then
  printf '%s\n' '{"hierarchy":0,"spacing":0,"composition":0}' > "$TEST_LOG_DIR/reward.json"
fi
