#!/bin/bash
set -eu
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt
printf '%s\n' '{"variable_registration":0,"role_matching":0,"single_family_delivery":0}' > /logs/verifier/reward.json
node "$(dirname "$0")/verify.cjs" /home/learner/fieldwork /logs/verifier > /logs/verifier/run.log 2>&1 || true
