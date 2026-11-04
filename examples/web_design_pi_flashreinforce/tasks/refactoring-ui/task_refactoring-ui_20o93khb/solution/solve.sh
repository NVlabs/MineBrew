#!/bin/bash
set -euo pipefail
solution_dir="$(cd "$(dirname "$0")" && pwd)"
project_dir="${1:-/work/support-console}"
cp "$solution_dir/styles.css" "$project_dir/styles.css"
cp "$solution_dir/theme.js" "$project_dir/theme.js"
