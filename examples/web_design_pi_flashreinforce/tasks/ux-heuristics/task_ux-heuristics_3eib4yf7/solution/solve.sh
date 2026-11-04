#!/bin/bash
set -euo pipefail
app_dir="${APP_DIR:-/app/support-desk}"
node "$(dirname "$0")/repair_dashboard.cjs" "$app_dir"
node --check "$app_dir/public/app.js"
