#!/bin/bash
set -u
TASK_TEST_DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
export APP_DIR="${APP_DIR:-/app/folio}"
export VERIFIER_LOG_DIR="${VERIFIER_LOG_DIR:-/logs/verifier}"
mkdir -p "$VERIFIER_LOG_DIR"
rm -f "$VERIFIER_LOG_DIR/reward.txt"
printf '%s\n' '{"keyboard_context":0,"confirmation_context":0,"dialog_presentation":0}' > "$VERIFIER_LOG_DIR/reward.json"
node "$TASK_TEST_DIR/check.cjs" > "$VERIFIER_LOG_DIR/diagnostics.log" 2>&1
