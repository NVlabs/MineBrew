#!/bin/bash
set -uo pipefail
TEST_DIR="$(cd "$(dirname "$0")" && pwd)"
mkdir -p /logs/verifier
python3 "$TEST_DIR/verify.py" --root /work/relay --logs /logs/verifier > /logs/verifier/diagnostics.txt 2>&1
status=$?
if [ "$status" -ne 0 ]; then
  printf '%s\n' '{"release_issues":0,"sound_judgment":0,"scoring":0}' > /logs/verifier/reward.json
fi
exit 0
