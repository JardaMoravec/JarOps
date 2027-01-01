#!/bin/bash
# Install the jarops host API on localhost.
# Usage: sudo bash scripts/install-api.sh --data /path/to/data-repo

set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Run: sudo bash $0 --data DIR" >&2
  exit 1
fi

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=lib.sh
source "$SCRIPT_DIR/lib.sh"
jarops_resolve_data "$@"

if ! python3 -c "import jarops" >/dev/null 2>&1; then
  echo "jarops is not installed. Run: python3 -m pip install \"jarops @ git+https://github.com/JardaMoravec/JarOps.git@main\"" >&2
  exit 1
fi

install -d -m 700 /etc/jarops
install -d -m 755 /var/lib/jarops
if [ ! -s /etc/jarops/api.token ]; then
  python3 - <<'PY'
from pathlib import Path
from jarops.api import ensure_server_token
print(ensure_server_token(Path("/etc/jarops/api.token")))
PY
  chmod 600 /etc/jarops/api.token
fi

PYTHON=$(command -v python3)
cat > /etc/systemd/system/jarops-api.service <<EOF
[Unit]
Description=jarops host API
After=network.target nftables.service docker.service

[Service]
Type=simple
ExecStart=${PYTHON} -m jarops api serve --data ${DATA_DIR}
Restart=on-failure
RestartSec=2
Environment=JAROPS_API_HOST=127.0.0.1
Environment=JAROPS_API_PORT=9088

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now jarops-api.service
systemctl restart jarops-api.service
systemctl --no-pager --full status jarops-api.service | sed -n '1,12p'
echo
echo "API token: /etc/jarops/api.token"
echo "Copy it to the PC as .jarops/api.token in the data repository. Do not commit it."
