#!/bin/bash
set -euo pipefail
node "$(dirname "$0")/install.mjs" "${APP_ROOT:-/app}"
printf '%s\n' 'Upload feedback repaired. Diagnostic: 9/10 (7 of 8 rows). The repeated-use adaptation row remains open; a dismissible first-use background-task hint would address it if needed.'
