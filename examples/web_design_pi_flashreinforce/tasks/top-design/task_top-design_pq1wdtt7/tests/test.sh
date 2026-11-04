#!/bin/bash
set -uo pipefail
SITE_ROOT="${SITE_ROOT:-/home/mara/kiln-house}"
VERIFY_OUTPUT="${VERIFY_OUTPUT:-/logs/verifier}"
mkdir -p "$VERIFY_OUTPUT"
export SITE_ROOT VERIFY_OUTPUT
# Use the image's installed build and browser packages; no network at verification time.
if ! (cd "$SITE_ROOT" && node node_modules/vite/bin/vite.js build) >"$VERIFY_OUTPUT/build.log" 2>&1; then
  printf '{"type_architecture":0,"readable_responsive":0,"composition":0}\n' > "$VERIFY_OUTPUT/reward.json"
  exit 0
fi
node "$(dirname "$0")/verify.mjs" >"$VERIFY_OUTPUT/check.log" 2>&1 || {
  printf '{"type_architecture":0,"readable_responsive":0,"composition":0}\n' > "$VERIFY_OUTPUT/reward.json"
}
