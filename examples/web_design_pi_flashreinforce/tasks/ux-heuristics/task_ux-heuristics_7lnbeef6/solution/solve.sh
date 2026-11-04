#!/bin/sh
set -eu
python3 "$(dirname "$0")/audit_docs.py" --root "${DOCS_ROOT:-/workspace/docs}"
