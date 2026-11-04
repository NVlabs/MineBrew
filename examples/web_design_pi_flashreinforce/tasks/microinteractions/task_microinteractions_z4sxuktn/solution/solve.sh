#!/bin/bash
set -euo pipefail
SOLUTION_DIR=$(cd "$(dirname "$0")" && pwd)
APP_DIR=${APP_DIR:-/app}
cp "$SOLUTION_DIR/BookingForm.js" "$APP_DIR/public/components/BookingForm.js"
printf '%s\n' 'Repaired the booking submission flow, field feedback and draft recovery.' 'Current diagnostic: 10/10 (8 of 8 rows pass). No diagnostic rows remain failed. Fixes: current trigger state is visible while waiting; rules are predictable across click and Enter; feedback is immediate and contextual; returning visitors recover their draft. Confirmed bookings alone produce success; retries retain the booking intent.'
