#!/bin/bash
set -euo pipefail
TEST_ROOT=$(cd "$(dirname "$0")" && pwd)
export APP_DIR=${APP_DIR:-/app}
export VERIFIER_LOG_DIR=${VERIFIER_LOG_DIR:-/logs/verifier}
mkdir -p "$VERIFIER_LOG_DIR"
# Leave a deterministic zero reward even if startup or restoration fails.
node --input-type=module <<'JSZERO'
import {writeFileSync} from 'node:fs';
writeFileSync(process.env.VERIFIER_LOG_DIR+'/reward.json',JSON.stringify({constraints_and_repetition:0,feedback:0,recovery:0}));
JSZERO
# Only these two user-declared protected files are restored.
cp "$TEST_ROOT/venue/server.mjs" "$APP_DIR/server.mjs"
mkdir -p "$APP_DIR/data"
cp "$TEST_ROOT/venue/workshops.json" "$APP_DIR/data/workshops.json"
node "$TEST_ROOT/verify.mjs" > "$VERIFIER_LOG_DIR/diagnostics.txt" 2>&1 || node --input-type=module <<'JSFALLBACK'
import {writeFileSync} from 'node:fs';
writeFileSync(process.env.VERIFIER_LOG_DIR+'/reward.json',JSON.stringify({constraints_and_repetition:0,feedback:0,recovery:0}));
JSFALLBACK
