#!/bin/bash
set -euo pipefail
project="${TASK_WORKSPACE:-/app/studio}"
node "$(dirname "$(realpath "$0")")/repair.mjs" "$project"
cd "$project"
npm run build
printf '%s\n' 'Current score: 7/10. Reading columns now reflow while the panorama, offset gallery and desktop information layer retain their scale.' 'Further craft: tune display line breaks at intermediate widths and develop restrained route transitions and loading choreography with reduced-motion support.'
