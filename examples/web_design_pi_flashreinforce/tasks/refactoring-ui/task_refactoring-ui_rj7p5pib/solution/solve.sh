#!/usr/bin/env bash
set -euo pipefail
app_dir="${1:-/app}"
solution_dir="$(cd "$(dirname "$0")" && pwd)"
cp "$solution_dir/CompanyDetails.tsx" "$app_dir/src/CompanyDetails.tsx"
cp "$solution_dir/form.css" "$app_dir/src/form.css"
