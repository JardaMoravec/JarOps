#!/bin/bash
# Install a GitHub Actions self-hosted runner.
# Usage:
#   sudo bash scripts/install-runner.sh --url https://github.com/OWNER/REPO --token TOKEN
#
# The runner connects outbound to GitHub. Do not open SSH for GitHub cloud IPs.
# GitHub config.sh must not run as root.

set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Run: sudo bash $0 --url URL --token TOKEN" >&2
  exit 1
fi

trap 'code=$?; python3 -c "from jarops.audit import log_event; log_event(\"install-runner.sh\", ok=($code==0), source=\"script\")" >/dev/null 2>&1 || true; exit $code' EXIT

URL=""
TOKEN=""
NAME=$(hostname -s)
LABELS="jarops"
RUNNER_USER="github-runner"
VERSION="2.329.0"
INSTALL_DIR="/opt/actions-runner"

while [ $# -gt 0 ]; do
  case "$1" in
    --url) URL=${2:-}; shift 2 ;;
    --token) TOKEN=${2:-}; shift 2 ;;
    --name) NAME=${2:-}; shift 2 ;;
    --labels) LABELS=${2:-}; shift 2 ;;
    --user) RUNNER_USER=${2:-}; shift 2 ;;
    *) echo "Unknown argument: $1" >&2; exit 1 ;;
  esac
done

if [ -z "$URL" ] || [ -z "$TOKEN" ]; then
  echo "Usage: sudo bash $0 --url https://github.com/OWNER/REPO --token TOKEN [--name NAME] [--labels LABELS] [--user USER]" >&2
  exit 1
fi

if ! id "$RUNNER_USER" >/dev/null 2>&1; then
  echo "User $RUNNER_USER does not exist. Create it first." >&2
  exit 1
fi

install -d -o "$RUNNER_USER" -g "$RUNNER_USER" "$INSTALL_DIR"
cd "$INSTALL_DIR"
if [ ! -f ./config.sh ]; then
  curl -fsSL -o actions-runner.tar.gz \
    "https://github.com/actions/runner/releases/download/v${VERSION}/actions-runner-linux-x64-${VERSION}.tar.gz"
  tar xzf actions-runner.tar.gz
  rm -f actions-runner.tar.gz
fi
chown -R "$RUNNER_USER:$RUNNER_USER" "$INSTALL_DIR"

sudo -u "$RUNNER_USER" ./config.sh --unattended --url "$URL" --token "$TOKEN" --name "$NAME" --labels "$LABELS" --replace
./svc.sh install "$RUNNER_USER"
./svc.sh start

echo "Runner is running. Do not change SSH firewall rules for GitHub Actions."
