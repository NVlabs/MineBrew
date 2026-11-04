#!/bin/bash
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
app="${APP_ROOT:-/app/fieldline}"
cp "$here/feed.js" "$app/public/feed.js"
cp "$here/refresh.css" "$app/public/refresh.css"
