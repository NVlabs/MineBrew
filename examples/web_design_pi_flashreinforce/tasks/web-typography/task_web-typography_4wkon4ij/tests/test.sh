#!/bin/bash
set -uo pipefail
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json
TEST_DIR="$(cd "$(dirname "$0")" && pwd)"
export NODE_PATH="/opt/browser/node_modules${NODE_PATH:+:$NODE_PATH}"
node "$TEST_DIR/verify.cjs" /work/story-gallery /logs/verifier > /logs/verifier/diagnostics.txt 2>&1 || {
  printf '{"adaptive_typography":0,"readable_content":0,"heading_hierarchy":0}\n' > /logs/verifier/reward.json
}
