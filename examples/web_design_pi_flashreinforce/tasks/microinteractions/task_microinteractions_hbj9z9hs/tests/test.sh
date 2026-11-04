#!/bin/bash
set -eu
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json
TASK_TESTS="$(cd "$(dirname "$0")" && pwd)"
export TASK_TESTS
node "$TASK_TESTS/check.cjs" > /logs/verifier/diagnostics.log 2>&1 || {
  printf '{"queue_and_context":0,"lifetime_and_actions":0,"layout_and_accessibility":0}\n' > /logs/verifier/reward.json
}
