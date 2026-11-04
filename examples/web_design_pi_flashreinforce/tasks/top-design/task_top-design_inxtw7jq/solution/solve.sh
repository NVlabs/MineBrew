#!/bin/bash
set -euo pipefail
SOLUTION_DIR="$(cd "$(dirname "$0")" && pwd)"
node "$SOLUTION_DIR/review-launch.cjs" "${1:-/work/relay}"
