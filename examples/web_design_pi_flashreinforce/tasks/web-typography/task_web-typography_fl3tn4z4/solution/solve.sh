#!/bin/bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "${CATALOG_ROOT:-/home/shop/catalog}"
cp "$HERE/build_catalog.py" scripts/build.py
python "$HERE/configure_fonts.py"
python scripts/build.py
python "$HERE/inspect_release.py"
