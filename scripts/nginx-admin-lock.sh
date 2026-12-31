#!/bin/bash
# Re-apply generated nginx so admin vhosts use host.adminAllow.

set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Run: sudo $0 --data DIR" >&2
  exit 1
fi

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=lib.sh
source "$SCRIPT_DIR/lib.sh"
jarops_resolve_data "$@"

bash "$SCRIPT_DIR/reload-nginx.sh" --data "$DATA_DIR"
echo "Admin lock applied from config/host.yaml."
