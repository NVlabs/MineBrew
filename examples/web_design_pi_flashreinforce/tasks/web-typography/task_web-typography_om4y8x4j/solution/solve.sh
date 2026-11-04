#!/bin/bash
set -eu
SOLUTION_DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
cd "${DASHBOARD_ROOT:-/home/developer/ledger-demo}"
python3 "$SOLUTION_DIR/apply_typography.py"
