#!/bin/bash
# Generate nginx from data YAML and install it on the host.

set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=lib.sh
source "$SCRIPT_DIR/lib.sh"
jarops_resolve_data "$@"

if ! python3 -c "import jarops" >/dev/null 2>&1; then
  echo "jarops is not installed. Run: python3 -m pip install \"jarops @ git+https://github.com/JardaMoravec/JarOps.git@main\"" >&2
  exit 1
fi

TMP=$(mktemp -d)
trap 'code=$?; rm -rf "$TMP"; jarops_audit "$code"; exit "$code"' EXIT
python3 -m jarops generate --data "$DATA_DIR" --out "$TMP"
SRC="$TMP/nginx"

if [ ! -d "$SRC/sites-available" ]; then
  echo "Generated nginx is missing sites-available" >&2
  exit 1
fi

install -d /etc/nginx/sites-available /etc/nginx/sites-enabled /etc/nginx/snippets /etc/nginx/html

if [ -f "$SRC/nginx.conf" ]; then
  install -m 644 "$SRC/nginx.conf" /etc/nginx/nginx.conf
fi

find /etc/nginx/sites-available -mindepth 1 -maxdepth 1 -type f -exec rm -f {} +
for conf in "$SRC/sites-available"/*; do
  [ -f "$conf" ] || continue
  install -m 644 "$conf" "/etc/nginx/sites-available/$(basename "$conf")"
done

find /etc/nginx/sites-enabled -mindepth 1 -maxdepth 1 -exec rm -rf {} +
for conf in /etc/nginx/sites-available/*; do
  [ -f "$conf" ] || continue
  ln -sfn "$conf" "/etc/nginx/sites-enabled/$(basename "$conf")"
done

for snippet in admin-allow.conf acme-challenge.conf; do
  install -m 644 "$SRC/snippets/$snippet" "/etc/nginx/snippets/$snippet"
done

install -m 644 "$SRC/html/admin-403.html" /etc/nginx/html/admin-403.html

echo "Host nginx config generated from $DATA_DIR"
