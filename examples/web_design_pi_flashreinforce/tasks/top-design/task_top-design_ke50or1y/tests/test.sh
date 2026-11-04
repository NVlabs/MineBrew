#!/bin/bash
set -uo pipefail
checks="$(dirname "$(realpath "$0")")"
cd "${TASK_WORKSPACE:-/app/studio}"
out="${VERIFIER_LOG_DIR:-/logs/verifier}"
mkdir -p "$out"
rm -f "$out/reward.txt" "$out/reward.json"
if npm run build > "$out/build.log" 2>&1; then
  node "$checks/verify.mjs" "$PWD" "$out" > "$out/check.log" 2>&1 || true
fi
if [ ! -f "$out/reward.json" ]; then
  echo '{"responsive_clarity":0,"desktop_composition":0,"mobile_rhythm":0}' > "$out/reward.json"
fi
