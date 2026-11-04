#!/bin/bash
set -uo pipefail
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json
TEST_DIR="$(cd "$(dirname "$0")" && pwd)"
node /work/river-story/node_modules/vite/bin/vite.js /work/river-story --host 127.0.0.1 --port 5317 --strictPort > /logs/verifier/server.log 2>&1 &
SERVER_PID=$!
trap 'kill "$SERVER_PID" 2>/dev/null || true' EXIT
# Readiness waits are operational only, never part of scoring.
for attempt in {1..100}; do
  if node -e "fetch('http://127.0.0.1:5317').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"; then break; fi
  sleep .1
done
node "$TEST_DIR/verify.mjs" http://127.0.0.1:5317 /logs/verifier/reward.json /opt/browser-tools/node_modules/playwright/index.mjs > /logs/verifier/check.log 2>&1
if [ ! -s /logs/verifier/reward.json ]; then
  printf '%s\n' '{"reading_stability":0,"scroll_control":0,"accessible_fallbacks":0}' > /logs/verifier/reward.json
fi
