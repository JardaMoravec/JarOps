#!/bin/bash
# Generate nginx from YAML, install it on the host and reload the service.

set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=lib.sh
source "$SCRIPT_DIR/lib.sh"
jarops_resolve_data "$@"
jarops_ensure_host_nginx

bash "$SCRIPT_DIR/sync-debian-nginx.sh" --data "$DATA_DIR"
nginx -t
systemctl enable nginx >/dev/null 2>&1 || true
if systemctl is-active --quiet nginx; then
  systemctl reload nginx
else
  systemctl start nginx
fi
echo "Host nginx reloaded."
