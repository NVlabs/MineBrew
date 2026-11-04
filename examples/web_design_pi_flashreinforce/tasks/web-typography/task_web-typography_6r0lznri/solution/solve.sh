#!/bin/bash
set -eu
project="${1:-/home/learner/fieldwork}"
helpers="$(cd "$(dirname "$0")" && pwd)"
python3 "$helpers/repair_fonts.py" "$project"
node "$helpers/smoke.cjs" "$project"
