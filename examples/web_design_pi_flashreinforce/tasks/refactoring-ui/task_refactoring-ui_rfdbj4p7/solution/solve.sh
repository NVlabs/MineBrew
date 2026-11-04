#!/bin/bash
set -eu
SOLUTION_DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
cd "${APP_DIR:-/app/folio}"
node "$SOLUTION_DIR/repair-dialog.mjs"
