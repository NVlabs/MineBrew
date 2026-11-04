#!/bin/sh
set -eu
solution_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "${PROJECT_DIR:-/home/morgan/common-ground}"
python3 "$solution_dir/write_review.py"
