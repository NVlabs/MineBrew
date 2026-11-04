#!/bin/bash
set -u
TASK_APP="${TASK_APP:-/home/mara/portfolio}"
VERIFY_OUT="${VERIFY_OUT:-/logs/verifier}"
mkdir -p "$VERIFY_OUT"
export TASK_APP VERIFY_OUT
# Dependencies and browser were installed at image-build time. No network installs.
node "$(dirname "$0")/verify.cjs" >"$VERIFY_OUT/diagnostics.log" 2>&1 || {
  printf '{"discovery_and_browsing":0,"responsive_containment":0,"visitor_control":0}\n' > "$VERIFY_OUT/reward.json"
}
