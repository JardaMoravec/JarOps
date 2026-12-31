#!/bin/bash
# Certbot deploy hook: reload nginx after certificate renewal.

set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
exec bash "$SCRIPT_DIR/reload-nginx.sh" "$@"
