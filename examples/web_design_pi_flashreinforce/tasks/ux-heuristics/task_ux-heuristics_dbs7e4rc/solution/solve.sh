#!/bin/sh
set -eu
export PYTHONDONTWRITEBYTECODE=1
python3 "$(dirname "$0")/audit_application.py"
