#!/bin/bash
set -eu
TEST_DIR="$(cd "$(dirname "$0")" && pwd)"
mkdir -p /logs/verifier
printf '{"interaction_and_content":0,"visual_and_feedback":0,"release_judgment":0}\n' > /logs/verifier/reward.json
python3 "$TEST_DIR/verify.py" "$PWD" > /logs/verifier/run.txt 2>&1
