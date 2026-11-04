#!/bin/sh
set -eu
export PYTHONDONTWRITEBYTECODE=1
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
python3 "$HERE/review_booking.py" "${BOOKING_ROOT:-/home/coordinator/booking}"
