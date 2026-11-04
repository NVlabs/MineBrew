#!/bin/bash
set -euo pipefail
solution_dir="$(cd "$(dirname "$0")" && pwd)"
cd "${APP_DIR:-/app/fielddesk}"
node "$solution_dir/repair-shell.cjs"
