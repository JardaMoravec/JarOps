#!/bin/bash
# Switch existing Let's Encrypt renewal from the nginx plugin to webroot.
# Does not reissue certificates, only edits /etc/letsencrypt/renewal/*.conf.

set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Run: sudo $0" >&2
  exit 1
fi

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=lib.sh
source "$SCRIPT_DIR/lib.sh"
jarops_ensure_cmd openssl openssl

WEBROOT=/var/www/letsencrypt
RENEWAL_DIR=/etc/letsencrypt/renewal
install -d "$WEBROOT/.well-known/acme-challenge"
chmod -R a+rX "$WEBROOT" || true

if [ ! -d "$RENEWAL_DIR" ]; then
  echo "Missing $RENEWAL_DIR"
  exit 1
fi

rewrite_conf() {
  local conf=$1
  local tmp
  tmp=$(mktemp)

  awk -v webroot="$WEBROOT" '
    BEGIN { in_map=0 }
    { sub(/\r$/, "") }
    /^\[\[webroot_map\]\]/ { in_map=1; next }
    in_map && /^\[/ { in_map=0 }
    in_map { next }
    /^authenticator = / { print "authenticator = webroot"; next }
    /^installer = nginx/ { next }
    /^webroot_path = / { next }
    { print }
    END {
      print "webroot_path = " webroot ","
    }
  ' "$conf" > "$tmp"

  {
    cat "$tmp"
    echo "[[webroot_map]]"
    local d
    shift
    for d in "$@"; do
      echo "$d = $WEBROOT"
    done
  } > "$conf"
  rm -f "$tmp"
}

failed=0
for conf in "$RENEWAL_DIR"/*.conf; do
  [ -f "$conf" ] || continue
  name=$(basename "$conf" .conf)
  cert="/etc/letsencrypt/live/$name/cert.pem"
  if [ ! -f "$cert" ]; then
    echo "Skipping $name (missing cert.pem)"
    continue
  fi

  mapfile -t domains < <(
    openssl x509 -in "$cert" -noout -ext subjectAltName 2>/dev/null \
      | tr ',' '\n' \
      | sed -n 's/.*DNS://p' \
      | tr -d ' '
  )
  if [ "${#domains[@]}" -eq 0 ]; then
    echo "Skipping $name (no DNS SAN)"
    failed=1
    continue
  fi

  cp -a "$conf" "$conf.bak-nginx-auth"
  rewrite_conf "$conf" "${domains[@]}"
  echo "Webroot renewal: $name (${domains[*]})"
done

echo
echo "Authenticator check:"
grep -H '^authenticator' "$RENEWAL_DIR"/*.conf

if grep -q '^authenticator = nginx' "$RENEWAL_DIR"/*.conf; then
  echo "Some renewal files still use nginx." >&2
  exit 1
fi

if [ "$failed" -ne 0 ]; then
  echo "Some certificates could not be switched to webroot." >&2
  exit 1
fi

echo "Certbot renewal is set to webroot."
