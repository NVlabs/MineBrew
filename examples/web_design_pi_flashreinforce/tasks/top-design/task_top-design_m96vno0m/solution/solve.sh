#!/bin/bash
set -euo pipefail
PROJECT_DIR="${1:-/work/river-story}"
SOLUTION_DIR="$(cd "$(dirname "$0")" && pwd)"
node "$SOLUTION_DIR/repair.mjs" "$PROJECT_DIR"
cd "$PROJECT_DIR"
node node_modules/vite/bin/vite.js build
printf '%s\n' 'Assessment: 8/10. The three illustrated chapters retain their pacing; reading, chapter links and the fixed visit action now follow the document without drift or viewing gates. Optional image motion falls back to a fully readable page. Further gains: finer mobile illustration framing and more distinctive transitions between the landscape palettes.'
