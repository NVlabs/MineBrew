#!/bin/bash
set -eu
TEST_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
LOG_DIR=${VERIFIER_LOG_DIR:-/logs/verifier}
mkdir -p "$LOG_DIR"
export VERIFIER_LOG_DIR="$LOG_DIR"
python3 "$TEST_DIR/verify.py" > "$LOG_DIR/diagnostics.txt" 2>&1
