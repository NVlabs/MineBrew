#!/bin/bash
set -u
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json
here="$(cd "$(dirname "$0")" && pwd)"
export NODE_PATH=/app/gallery/node_modules
node "$here/check.cjs" /app/gallery /logs/verifier > /logs/verifier/check.log 2>&1
if [ ! -f /logs/verifier/reward.json ]; then
  printf '{"foundations":0,"elevation":0,"corners_and_roles":0}\n' > /logs/verifier/reward.json
fi
