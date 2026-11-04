#!/bin/sh
set -eu
mkdir -p "${VERIFIER_LOG_DIR:-/logs/verifier}"
python3 "$(dirname "$0")/verify.py"
