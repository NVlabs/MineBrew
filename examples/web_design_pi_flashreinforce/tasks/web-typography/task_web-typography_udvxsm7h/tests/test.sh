#!/bin/bash
set -u
mkdir -p "${VERIFIER_LOG_DIR:-/logs/verifier}"
node "$(dirname "$0")/verify.cjs"
