#!/bin/bash
set -uo pipefail
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json
export TASK_WORKSPACE="${TASK_WORKSPACE:-/app/signal-archive}"
export NODE_PATH="${NODE_PATH:-/opt/browser/node_modules}"
node "$(dirname "$0")/verify.cjs" > /logs/verifier/diagnostics.log 2>&1 || true
if [ ! -f /logs/verifier/reward.json ]; then
  printf '%s\n' '{"identity":0,"context_hierarchy":0,"system_and_craft":0}' > /logs/verifier/reward.json
fi
