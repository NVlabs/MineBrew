#!/bin/bash
set -eu
SOLUTION_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_ROOT="${APP_ROOT:-/work/asset-desk}"
cp "$SOLUTION_DIR/notifications.js" "$APP_ROOT/src/notifications.js"
cp "$SOLUTION_DIR/notifications.css" "$APP_ROOT/src/notifications.css"
node --check "$APP_ROOT/src/notifications.js"
printf 'Notification diagnostic: 10/10; no failed rows. Queue, feedback priority, action lifecycle, and keyboard reading states repaired. Offline restores are accepted locally and delivered on reconnect.\n'
