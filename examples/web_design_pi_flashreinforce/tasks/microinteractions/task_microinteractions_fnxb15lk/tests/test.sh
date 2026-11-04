#!/bin/bash
set -uo pipefail
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt
TASK_TESTS_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
node "$TASK_TESTS_DIR/verify.mjs" > /logs/verifier/diagnostics.log 2>&1 || {
  printf '%s\n' '{"selection":0,"brand_fit":0,"confirmation":0}' > /logs/verifier/reward.json
}
