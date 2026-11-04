#!/bin/bash
set -eu
console_root="${1:-/workspace/asset-console}"
PYTHONDONTWRITEBYTECODE=1 python3 "$(dirname "$0")/write_decision.py" "$console_root"
