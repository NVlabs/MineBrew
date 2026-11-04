#!/bin/bash
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="${PROJECT_DIR:-/home/editor/alder-ward}"
export NODE_PATH="${NODE_PATH:-/usr/lib/node_modules:/usr/local/lib/node_modules}"
cp "$HERE/article.css" "$PROJECT_DIR/styles/article.css"
node "$HERE/preview.cjs" "$PROJECT_DIR"
