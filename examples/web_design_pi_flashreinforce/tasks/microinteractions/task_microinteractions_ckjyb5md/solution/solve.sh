#!/bin/bash
set -euo pipefail
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
python3 "$HERE/review_editor.py" "${CMS_WORKSPACE:-/work/cms-preview}"
