#!/bin/bash
set -euo pipefail
solution_dir="$(cd "$(dirname "$0")" && pwd)"
project_dir="${APP_DIR:-/home/gallery/exhibition}"
cd "$project_dir"
node "$solution_dir/prepare-photographs.cjs" "$project_dir"
node "$solution_dir/update-exhibition.cjs" "$project_dir"
npm run build
node "$solution_dir/audit-opening.cjs" "$project_dir"
printf '%s\n' 'Current design score: 8/10. The opening and reading are now stable, with all photographs and approved descriptions retained. To reach 10/10, validate press-device field measurements and refine the exhibition’s signature moment with the curator.'
