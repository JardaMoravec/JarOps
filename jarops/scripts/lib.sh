# Shared helpers for jarops host scripts.

jarops_audit() {
  local ok=$1
  local detail=${2:-}
  python3 - "$0" "$ok" "$detail" <<'PY' >/dev/null 2>&1 || true
import sys
from pathlib import Path
from jarops.audit import log_event
script = Path(sys.argv[1]).name
ok = sys.argv[2] == "0"
detail = sys.argv[3]
log_event(script, ok=ok, source="script", detail="" if ok else detail)
PY
}

jarops_resolve_data() {
  DATA_DIR=${JAROPS_DATA:-}
  JAROPS_ARGS=()
  while [ $# -gt 0 ]; do
    case "$1" in
      --data)
        DATA_DIR=${2:-}
        shift 2
        ;;
      *)
        JAROPS_ARGS+=("$1")
        shift
        ;;
    esac
  done

  if [ -z "$DATA_DIR" ] && [ -f ./config/host.yaml ]; then
    DATA_DIR=$(pwd)
  fi
  if [ -z "$DATA_DIR" ] && [ -f /opt/jarops/data/config/host.yaml ]; then
    DATA_DIR=/opt/jarops/data
  fi
  if [ -z "$DATA_DIR" ]; then
    echo "Missing --data DIR or JAROPS_DATA. Run the script against the data repository." >&2
    exit 1
  fi
  DATA_DIR=$(cd "$DATA_DIR" && pwd)
  if [ ! -f "$DATA_DIR/config/host.yaml" ]; then
    echo "Missing $DATA_DIR/config/host.yaml" >&2
    exit 1
  fi
}

jarops_ensure_cmd() {
  local cmd=$1
  local pkg=$2
  if command -v "$cmd" >/dev/null 2>&1; then
    return 0
  fi
  if [ "$(id -u)" -ne 0 ]; then
    echo "$cmd is not installed. Run as root to install $pkg." >&2
    exit 1
  fi
  if ! command -v apt-get >/dev/null 2>&1; then
    echo "$cmd is not installed and apt-get is not available." >&2
    exit 1
  fi
  echo "Installing $pkg..."
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get install -y "$pkg"
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "$pkg install finished but $cmd is still missing." >&2
    exit 1
  fi
}

jarops_ensure_host_nginx() {
  jarops_ensure_cmd nginx nginx
}

jarops_host_value() {
  local key=$1
  python3 - "$DATA_DIR" "$key" <<'PY'
import sys
from pathlib import Path
from jarops.model import load_host
print(load_host(Path(sys.argv[1]))["host"][sys.argv[2]])
PY
}

trap 'jarops_audit $?' EXIT
