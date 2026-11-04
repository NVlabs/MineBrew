#!/bin/bash
set -euo pipefail
SOLUTION_DIR="$(cd "$(dirname "$0")" && pwd)"
node "$SOLUTION_DIR/repair.cjs" /work/relay-docs
