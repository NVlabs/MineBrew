#!/bin/bash
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
export NODE_PATH="${NODE_PATH:-/usr/lib/node_modules:/usr/local/lib/node_modules}"
export PROJECT_DIR="${PROJECT_DIR:-/home/editor/alder-ward}"
export VERIFIER_LOG_DIR="${VERIFIER_LOG_DIR:-/logs/verifier}"
mkdir -p "$VERIFIER_LOG_DIR"
# Always leave one authoritative reward, including on an infrastructure error.
rm -f "$VERIFIER_LOG_DIR/reward.txt" "$VERIFIER_LOG_DIR/reward.json"
if ! node "$HERE/check.cjs" > "$VERIFIER_LOG_DIR/run.log" 2>&1; then
  printf '{"reading_comfort":0,"responsive_reading":0,"prose_rhythm":0}\n' > "$VERIFIER_LOG_DIR/reward.json"
fi
