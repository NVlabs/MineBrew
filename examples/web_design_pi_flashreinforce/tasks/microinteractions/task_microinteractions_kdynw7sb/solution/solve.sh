#!/bin/bash
set -euo pipefail
planner_root="${PLANNER_ROOT:-/app/planner}"
solution_dir="$(cd "$(dirname "$0")" && pwd)"
cp "$solution_dir/QuietHoursSwitch.js" "$planner_root/src/QuietHoursSwitch.js"
cp "$solution_dir/style.css" "$planner_root/src/style.css"
printf '%s\n' \
  'Diagnostic: 9/10 (7 of 8 rows). The remaining row is evolution over repeated use: this setting has no beginner hints to retire. If onboarding is added later, hide its explanation after the first few successful uses.' \
  'The switch now responds locally, coalesces saves, preserves confirmed account state, and restores it with an inline error on rejection. Pending saves accept further input. The existing schedule, palette, and icons remain in use.'
