#!/bin/bash
# Install host nginx if needed and apply generated config.
# Usage:
#   sudo bash scripts/install-host-nginx.sh --data DIR

set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Run: sudo bash $0 --data DIR" >&2
  exit 1
fi

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=lib.sh
source "$SCRIPT_DIR/lib.sh"
jarops_resolve_data "$@"
jarops_ensure_host_nginx

bash "$SCRIPT_DIR/reload-nginx.sh" --data "$DATA_DIR"
echo "Host nginx is running."
