#!/bin/bash
set -euo pipefail
mkdir -p /logs/verifier
export NODE_PATH="${NODE_PATH:-/opt/browser-tools/node_modules}"
unset VERIFIER_LOG_DIR
node "$(dirname "$0")/check.cjs" > /logs/verifier/runner.log 2>&1 || {
  printf '%s\n' '{"daily_navigation":0,"phone_usability":0,"navigation_behavior":0}' > /logs/verifier/reward.json
}
