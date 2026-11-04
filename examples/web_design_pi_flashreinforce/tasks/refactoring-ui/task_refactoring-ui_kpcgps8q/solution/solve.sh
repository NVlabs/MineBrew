#!/usr/bin/env bash
set -euo pipefail
solution_dir="$(cd "$(dirname "$0")" && pwd)"
cd "${APP_DIR:-/app/billing}"
cp "$solution_dir/billing.css" src/billing.css
npm run build
