#!/usr/bin/env bash
set -euo pipefail
project="${1:-/home/studio/catalog}"
helpers="$(cd "$(dirname "$0")" && pwd)"
cp "$helpers/catalog.js" "$project/catalog.js"
cp "$helpers/styles.css" "$project/styles.css"
