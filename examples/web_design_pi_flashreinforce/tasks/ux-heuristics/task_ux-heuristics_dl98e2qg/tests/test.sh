#!/bin/sh
set -eu
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
python3 "$HERE/verify.py" --workspace /home/coordinator/booking --output /logs/verifier/reward.json > /logs/verifier/run.log 2>&1 || {
  printf '%s\n' '{"international_entry":0,"localized_confirmation":0,"triage_and_integrity":0}' > /logs/verifier/reward.json
}
