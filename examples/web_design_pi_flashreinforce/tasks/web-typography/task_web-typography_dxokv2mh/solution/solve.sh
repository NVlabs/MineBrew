#!/bin/bash
set -eu
solution_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
python3 "$solution_dir/audit_branch.py" "${DISPATCH_PROJECT_DIR:-/work/dispatch}"
