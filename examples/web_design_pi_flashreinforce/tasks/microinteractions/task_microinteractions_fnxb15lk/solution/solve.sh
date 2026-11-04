#!/bin/bash
set -euo pipefail
SOLUTION_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "${FOLIO_ROOT:-/work/folio}"
node "$SOLUTION_DIR/record-decision.mjs"
node prototypes/replay.mjs batch-delivery --plan planning/release.json
node prototypes/replay.mjs batch-delivery --plan planning/release.json --reduced-motion --audio off --use 100 --next-at 0
