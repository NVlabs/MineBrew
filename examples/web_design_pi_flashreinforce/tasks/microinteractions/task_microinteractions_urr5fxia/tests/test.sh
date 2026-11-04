#!/bin/bash
set -eu
mkdir -p /logs/verifier
python3 "$(dirname "$0")/verify.py" "${HARBOR_WORKSPACE:-/home/mara/HarborBackup}" /logs/verifier
