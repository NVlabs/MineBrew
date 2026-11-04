#!/bin/bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
SOLUTION_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
python3 "$SOLUTION_DIR/review_flow.py"
