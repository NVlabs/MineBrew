#!/bin/sh
set -eu
mkdir -p /logs/verifier
python3 "$(dirname "$0")/verify.py" /home/producer/maritime /logs/verifier > /logs/verifier/check.log 2>&1 || {
  rm -f /logs/verifier/reward.txt
  printf '%s\n' '{"decision_fit":0,"content_and_motion":0,"weighted_score":0}' > /logs/verifier/reward.json
}
