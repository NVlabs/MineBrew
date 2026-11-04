#!/bin/bash
set -eu
mkdir -p /logs/verifier
if ! node "$(dirname "$0")/verify.cjs" "$PWD" /logs/verifier > /logs/verifier/run.log 2>&1; then
  printf '%s\n' '{"companion_contrast":0,"role_discipline":0,"headline_usability":0}' > /logs/verifier/reward.json
fi
