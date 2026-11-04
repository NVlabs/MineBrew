#!/bin/bash
set -u
TASK_WORKSPACE="${TASK_WORKSPACE:-/workspace/attachment-panel}"
VERIFY_LOG_DIR="${VERIFY_LOG_DIR:-/logs/verifier}"
export TASK_WORKSPACE VERIFY_LOG_DIR
mkdir -p "$VERIFY_LOG_DIR"
rm -f "$VERIFY_LOG_DIR/reward.txt" "$VERIFY_LOG_DIR/reward.json"
node "$(dirname "$0")/verify.cjs" > "$VERIFY_LOG_DIR/diagnostics.log" 2>&1
status=$?
if [ ! -f "$VERIFY_LOG_DIR/reward.json" ]; then
  printf '%s\n' '{"loading_feedback":0,"motion_feedback":0,"accessible_pending_states":0}' > "$VERIFY_LOG_DIR/reward.json"
fi
exit "$status"
