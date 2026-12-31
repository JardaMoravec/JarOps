#!/bin/bash
# Add a domain or subdomain: site YAML, Let's Encrypt certificate and apply.
# Usage:
#   sudo bash scripts/add-nginx-site.sh --data DIR --domain app.example.com --upstream http://127.0.0.1:8090

set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Run: sudo bash $0 --data DIR --domain example.com --upstream http://127.0.0.1:8080" >&2
  exit 1
fi

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=lib.sh
source "$SCRIPT_DIR/lib.sh"
jarops_resolve_data "$@"
set -- "${JAROPS_ARGS[@]}"

WEBROOT=/var/www/letsencrypt
DOMAIN=""
UPSTREAM=""
WITH_WWW=0
ADMIN=0

usage() {
  echo "Usage: sudo bash $0 --data DIR --domain NAME --upstream http://127.0.0.1:PORT [--www] [--admin]" >&2
}

while [ $# -gt 0 ]; do
  case "$1" in
    --domain) DOMAIN=${2:-}; shift 2 ;;
    --upstream) UPSTREAM=${2:-}; shift 2 ;;
    --www) WITH_WWW=1; shift ;;
    --admin) ADMIN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; usage; exit 1 ;;
  esac
done

if [ -z "$DOMAIN" ] || [ -z "$UPSTREAM" ]; then
  usage
  exit 1
fi

if ! printf '%s' "$DOMAIN" | grep -Eq '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$'; then
  echo "Invalid domain: $DOMAIN" >&2
  exit 1
fi

if ! printf '%s' "$UPSTREAM" | grep -Eq '^https?://[^[:space:]]+$'; then
  echo "Upstream must be an http:// or https:// URL, for example http://127.0.0.1:8080" >&2
  exit 1
fi

jarops_ensure_cmd certbot certbot
jarops_ensure_host_nginx

SITE_YAML="$DATA_DIR/config/sites/$DOMAIN.yaml"
if [ -f "$SITE_YAML" ]; then
  echo "Site already exists: $DOMAIN" >&2
  exit 1
fi

NAMES="$DOMAIN"
CERT_ARGS=(-d "$DOMAIN")
if [ "$WITH_WWW" -eq 1 ]; then
  NAMES="$DOMAIN www.$DOMAIN"
  CERT_ARGS+=(-d "www.$DOMAIN")
fi

install -d "$DATA_DIR/config/sites" "$WEBROOT/.well-known/acme-challenge"
chmod -R a+rX "$WEBROOT" || true

{
  echo "file: $DOMAIN"
  echo "type: proxy"
  if [ "$WITH_WWW" -eq 1 ]; then
    echo "names: [$DOMAIN, www.$DOMAIN]"
  else
    echo "names: [$DOMAIN]"
  fi
  echo "cert: $DOMAIN"
  echo "upstream: $UPSTREAM"
  if [ "$ADMIN" -eq 1 ]; then
    echo "admin: true"
  fi
  if [[ "$UPSTREAM" == https://* ]]; then
    echo "sslVerify: false"
  fi
} > "$SITE_YAML"

admin_include=""
if [ "$ADMIN" -eq 1 ]; then
  admin_include=$'    include /etc/nginx/snippets/admin-allow.conf;\n'
fi

CONF="/etc/nginx/sites-available/$DOMAIN"
install -d /etc/nginx/sites-available /etc/nginx/sites-enabled
cat > "$CONF" <<EOF
server {
    listen 80;
    listen [::]:80;
    server_name $NAMES;
${admin_include}    include /etc/nginx/snippets/acme-challenge.conf;

    location / {
        return 301 https://\$host\$request_uri;
    }
}
EOF
ln -sfn "$CONF" "/etc/nginx/sites-enabled/$DOMAIN"
nginx -t
systemctl reload nginx || systemctl start nginx

echo "Requesting certificate for $NAMES"
if ! certbot certonly --webroot -w "$WEBROOT" --cert-name "$DOMAIN" \
    --non-interactive --agree-tos "${CERT_ARGS[@]}"; then
  echo "Certbot failed. The HTTP vhost remains for $DOMAIN. Fix DNS and run the command again." >&2
  exit 1
fi

python3 -m jarops apply --data "$DATA_DIR"

echo
echo "Done. Open https://$DOMAIN"
if [ "$ADMIN" -eq 1 ]; then
  echo "The admin vhost is reachable only from an allowed IP or VPN."
fi
