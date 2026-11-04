#!/bin/bash
set -uo pipefail
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt
printf '{"feature_learning":0,"recoverable_actions":0,"remembered_experience":0}\n' > /logs/verifier/reward.json
node "$(dirname "$0")/verify.cjs" > /logs/verifier/diagnostics.log 2>&1
