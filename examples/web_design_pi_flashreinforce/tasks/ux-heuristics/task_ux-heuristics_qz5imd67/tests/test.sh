#!/bin/bash
set -eu
export PYTHONDONTWRITEBYTECODE=1
TEST_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
python3 "$TEST_DIR/verify.py"
