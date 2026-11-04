#!/bin/bash
set -euo pipefail
cd "${SITE_ROOT:-/workspace/low-tide}"
node "$(dirname "$(realpath "$0")")/rework-opening.cjs"
