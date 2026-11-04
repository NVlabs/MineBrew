#!/bin/bash
set -euo pipefail
node "$(dirname "$(realpath "$0")")/apply-theme.mjs" "${TASK_WORKSPACE:-/app/signal-archive}"
