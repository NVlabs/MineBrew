#!/bin/sh
set -eu
VERIFIER_LOG_DIR="${VERIFIER_LOG_DIR:-/logs/verifier}"
export VERIFIER_LOG_DIR
mkdir -p "$VERIFIER_LOG_DIR"
rm -f "$VERIFIER_LOG_DIR/reward.txt"
python3 "$(dirname "$0")/verify.py"
