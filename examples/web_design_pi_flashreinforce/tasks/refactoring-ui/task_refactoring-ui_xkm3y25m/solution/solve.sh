#!/bin/bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
node "$here/apply_styles.cjs" "${1:-/app/gallery}"
