#!/bin/bash
set -euo pipefail
SOLUTION_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${SITE_ROOT:-/home/mara/kiln-house}"
node "$SOLUTION_DIR/install-hero.mjs"
npm run build
node "$SOLUTION_DIR/inspect-hero.mjs"
printf '%s\n' 'Hero: 8/10. The monumental two-line title and small vessel study give the studio a clear opening. Next: refine the photographic crops with Mara and test the short entrance sequence on a low-power phone before calling the hero finished.'
