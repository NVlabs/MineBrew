#!/bin/bash
set -euo pipefail
solution_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd -- "${1:-/home/museum/guide}"
python "$solution_dir/repair.py"
