#!/bin/bash
set -u
TEST_DIR="$(cd "$(dirname "$0")" && pwd)"
mkdir -p /logs/verifier
export NODE_PATH="/opt/reader-tools/node_modules${NODE_PATH:+:$NODE_PATH}"
node "$TEST_DIR/verify.cjs" /work/relay-docs /logs/verifier > /logs/verifier/runner.log 2>&1
status=$?
if [ "$status" -ne 0 ]; then
  printf '%s\n' '{"reading_layout":0,"typography":0,"accessible_content":0}' > /logs/verifier/reward.json
fi
