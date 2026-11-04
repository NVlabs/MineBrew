#!/bin/bash
set -eu
mkdir -p /logs/verifier
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
VERIFIER_LOG_DIR=/logs/verifier python3 "$HERE/verify.py" > /logs/verifier/diagnostics.txt 2>&1 || {
  printf '%s\n' '{"assessment":0,"mode_safety":0,"feedback_and_continuity":0}' > /logs/verifier/reward.json
}
