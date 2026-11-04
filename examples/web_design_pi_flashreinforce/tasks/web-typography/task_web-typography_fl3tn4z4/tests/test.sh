#!/bin/bash
set -uo pipefail
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt
python "$(dirname "$0")/verify.py" > /logs/verifier/diagnostics.json 2> /logs/verifier/errors.log || {
  printf '%s\n' '{"immediate_text":0,"efficient_fonts":0,"selective_preloads":0}' > /logs/verifier/reward.json
}
