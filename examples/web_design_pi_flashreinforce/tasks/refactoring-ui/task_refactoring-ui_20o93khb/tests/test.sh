#!/bin/bash
set -uo pipefail
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt
export NODE_PATH=/opt/browser-tools/node_modules
node "$(dirname "$0")/verify.cjs" /work/support-console /logs/verifier > /logs/verifier/run.log 2>&1
status=$?
if [ "$status" -ne 0 ] || [ ! -f /logs/verifier/reward.json ]; then
  printf '{"dark_palette":0,"component_readability":0,"theme_preference":0}\n' > /logs/verifier/reward.json
fi
