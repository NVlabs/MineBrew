#!/bin/bash
set -u
mkdir -p "${VERIFIER_LOG_DIR:-/logs/verifier}"
node "$(dirname "$0")/verify.cjs" >"${VERIFIER_LOG_DIR:-/logs/verifier}/run.log" 2>&1 || {
  printf '{"directional_layout":0,"content_integrity":0,"localized_display":0}\n' >"${VERIFIER_LOG_DIR:-/logs/verifier}/reward.json"
}
