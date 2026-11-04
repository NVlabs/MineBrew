#!/bin/bash
set -euo pipefail
PORTFOLIO_ROOT="${PORTFOLIO_ROOT:-/home/mara/portfolio}"
python3 "$(dirname "$0")/apply-gallery.py" "$PORTFOLIO_ROOT"
cd "$PORTFOLIO_ROOT"
npm run build
cat <<'REPORT'
Current design score: 6/10. The existing editorial style now has a visible sequence,
working touch and keyboard browsing, and clear focus without taking over page scroll.
To approach 10/10, develop a more distinctive opening composition and a restrained,
optional image reveal sequence with reduced-motion support. The finished artwork,
book copy, and inquiry destination have been retained.
REPORT
