#!/bin/bash
set -euo pipefail
SOLUTION_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${STORY_GALLERY_DIR:-/work/story-gallery}"
cp "$SOLUTION_DIR/type.css" src/type.css
cp "$SOLUTION_DIR/story-card.css" src/story-card.css
