#!/bin/bash
set -euo pipefail
solution_dir=$(cd "$(dirname "$0")" && pwd)
cd "${CATALOGUE_ROOT:-/home/publisher/catalogue}"
python3 "$solution_dir/font_repair.py"
python3 "$solution_dir/stabilize_layout.py"
printf '%s\n' 'Re-exported the variable fonts with the catalogue characters, repaired loading, and stabilized text geometry.' 'Current craft score: 6/10. To approach 10, a separate approved design pass could refine optical headline alignment and develop a signature editorial interaction.'
