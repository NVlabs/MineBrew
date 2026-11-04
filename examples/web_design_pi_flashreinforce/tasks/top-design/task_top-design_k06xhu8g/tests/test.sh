#!/bin/bash
set -u
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json
export NODE_PATH="${NODE_PATH:-/opt/browser-tools/node_modules}"
node "$(dirname "$0")/verify.cjs" > /logs/verifier/browser.log 2>&1 || true
if [ ! -f /logs/verifier/reward.json ]; then
  printf '%s\n' '{"choreography":0,"motion_craft":0,"uninterrupted_access":0}' > /logs/verifier/reward.json
fi
