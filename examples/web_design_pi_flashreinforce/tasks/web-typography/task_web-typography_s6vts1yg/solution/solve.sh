#!/bin/bash
set -eu
solution_dir="$(cd "$(dirname "$0")" && pwd)"
cd "${1:-/home/editor/lantern}"
node "$solution_dir/choose-heading.cjs"
