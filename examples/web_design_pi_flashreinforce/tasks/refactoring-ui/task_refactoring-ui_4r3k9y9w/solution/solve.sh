#!/bin/bash
set -euo pipefail
app="${TASK_WORKSPACE:-/workspace/attachment-panel}"
solution_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
cp "$solution_dir/uploader.js" "$app/src/main.js"
cp "$solution_dir/uploader.css" "$app/src/style.css"
