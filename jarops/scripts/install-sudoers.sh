#!/bin/bash
# Allow the GitHub runner user to apply jarops without a full root shell.
# Usage: sudo bash scripts/install-sudoers.sh --user github-runner

set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Run: sudo bash $0 --user github-runner" >&2
  exit 1
fi

trap 'code=$?; python3 -c "from jarops.audit import log_event; log_event(\"install-sudoers.sh\", ok=($code==0), source=\"script\")" >/dev/null 2>&1 || true; exit $code' EXIT

USER_NAME=""
while [ $# -gt 0 ]; do
  case "$1" in
    --user) USER_NAME=${2:-}; shift 2 ;;
    *) echo "Unknown argument: $1" >&2; exit 1 ;;
  esac
done

if [ -z "$USER_NAME" ]; then
  echo "Missing --user" >&2
  exit 1
fi

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
install -m 755 "$SCRIPT_DIR/jarops-apply.sh" /usr/local/sbin/jarops-apply
FILE=/etc/sudoers.d/jarops
printf '%s ALL=(root) NOPASSWD: /usr/local/sbin/jarops-apply, /usr/local/sbin/jarops-apply *\n' "$USER_NAME" > "$FILE"
chmod 440 "$FILE"
echo "Wrote $FILE"
