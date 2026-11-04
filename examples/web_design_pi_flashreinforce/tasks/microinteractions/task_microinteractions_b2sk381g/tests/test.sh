#!/bin/bash
set -u
mkdir -p /logs/verifier
node /tests/verify.cjs /app/reading-list /logs/verifier > /logs/verifier/run.log 2>&1 || printf '%s\n' '{"layout_and_progressive":0,"skeleton_visual":0,"cache_and_accessibility":0}' > /logs/verifier/reward.json
