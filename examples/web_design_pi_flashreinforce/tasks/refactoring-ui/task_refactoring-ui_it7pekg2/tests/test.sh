#!/usr/bin/env bash
set -uo pipefail
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt
export NODE_PATH="/opt/browser-tools/node_modules${NODE_PATH:+:$NODE_PATH}"
node "$(dirname "$0")/verify.cjs" /home/studio/catalog /logs/verifier > /logs/verifier/diagnostics.log 2>&1 || {
  printf '{"media":0,"host_and_icons":0,"first_visit":0}\n' > /logs/verifier/reward.json
}
