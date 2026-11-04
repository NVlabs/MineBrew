#!/bin/bash
set -eu
solution_dir="$(cd "$(dirname "$0")" && pwd)"
cd "${HARBOR_WORKSPACE:-/home/mara/HarborBackup}"
PYTHONDONTWRITEBYTECODE=1 python3 "$solution_dir/audit_release.py" "$PWD"
