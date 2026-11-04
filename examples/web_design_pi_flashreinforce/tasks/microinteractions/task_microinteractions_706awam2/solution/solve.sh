#!/bin/bash
set -euo pipefail
app_dir="${APP_DIR:-/app/recipe-board}"
node "$(dirname "$0")/implement.mjs" "$app_dir"
node "$(dirname "$0")/check.mjs" "$app_dir"
