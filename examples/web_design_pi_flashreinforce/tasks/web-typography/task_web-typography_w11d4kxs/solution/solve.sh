#!/bin/bash
set -euo pipefail
SOLUTION_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REVIEW_DIR=$(mktemp -d .font-review.XXXXXX)
trap 'rm -rf -- "$REVIEW_DIR"' EXIT
python3 "$SOLUTION_DIR/review_packages.py" > "$REVIEW_DIR/packages.json"
for package in candidates/*/package.json; do
  candidate=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["id"])' "$package")
  python3 tools/render.py --candidate "$candidate" --viewport desktop --output "$REVIEW_DIR/$candidate-desktop.png"
  python3 tools/render.py --candidate "$candidate" --viewport phone --output "$REVIEW_DIR/$candidate-phone.png"
done
python3 "$SOLUTION_DIR/connect_choice.py" "$REVIEW_DIR/packages.json"
python3 tools/render.py --viewport desktop --output "$REVIEW_DIR/saved-desktop.png"
python3 tools/render.py --viewport phone --output "$REVIEW_DIR/saved-phone.png"
