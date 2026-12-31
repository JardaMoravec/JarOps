#!/bin/bash
# Apply wrapper for the GitHub runner. Keep this path in sudoers.
set -euo pipefail
DATA_DIR=${1:-}
if [ -z "$DATA_DIR" ]; then
  echo "Usage: jarops-apply DATA_DIR" >&2
  exit 1
fi
exec python3 -m jarops apply --data "$DATA_DIR"
