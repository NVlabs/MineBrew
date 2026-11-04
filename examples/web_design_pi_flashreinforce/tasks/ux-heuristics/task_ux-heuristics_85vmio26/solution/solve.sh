#!/bin/bash
set -eu
SOLUTION_DIR="$(cd "$(dirname "$0")" && pwd)"
PYTHONDONTWRITEBYTECODE=1 python3 "$SOLUTION_DIR/write_review.py"
