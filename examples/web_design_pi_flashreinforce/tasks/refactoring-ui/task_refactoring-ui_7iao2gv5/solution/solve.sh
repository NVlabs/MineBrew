#!/bin/bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
python3 "$(dirname "$0")/inspect_checkout.py"
