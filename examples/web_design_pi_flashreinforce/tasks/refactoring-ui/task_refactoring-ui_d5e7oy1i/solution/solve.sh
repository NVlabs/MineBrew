#!/bin/bash
set -eu
app_dir="${APP_DIR:-/app}"
solution_dir="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
install -m 644 "$solution_dir/ReturnsPanel.js" "$app_dir/src/ReturnsPanel.js"
install -m 644 "$solution_dir/styles.css" "$app_dir/src/styles.css"
