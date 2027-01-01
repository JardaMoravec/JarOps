"""Create a local data repository with demo host files."""

from __future__ import annotations

from pathlib import Path

from jarops.check import check_model
from jarops.model import load_host

DEMO_FILES = {
    ".gitignore": """__pycache__/
*.py[cod]
*.pyc

.env
.env.*
.jarops/

.server-state/
.generated/
""",
    "requirements.txt": "jarops @ git+https://github.com/JardaMoravec/JarOps.git@main\n",
    "README.md": """# Host data

This repository keeps one server as YAML. `jarops` generates nginx and nftables from these files.

```text
config/host.yaml       host addresses and admin allow list
config/firewall.yaml   packet policy
config/sites/*.yaml    one file per site
requirements.txt     jarops dependency
.github/workflows/   apply after push
```

Replace the demo values, then:

```bash
python -m pip install -r requirements.txt
jarops check
jarops generate --out .generated
```
""",
    ".github/workflows/apply.yml": """name: Apply server data

on:
  push:
    branches: [main]
  workflow_dispatch:

permissions:
  contents: read

jobs:
  apply:
    runs-on: [self-hosted, example]
    steps:
      - name: Checkout data
        uses: actions/checkout@v4

      - name: Install jarops
        run: sudo python3 -m pip install -r requirements.txt

      - name: Check generated config
        run: python3 -m jarops check --data .

      - name: Apply on this host
        run: sudo /usr/local/sbin/jarops-apply "$GITHUB_WORKSPACE"
""",
    "config/host.yaml": """# Host settings. Sites are in config/sites/. Firewall is in config/firewall.yaml.
# Replace the demo addresses before apply.

host:
  name: example
  serverIp: 203.0.113.10
  homeIp: 203.0.113.20
  vpn: 10.8.0.0/24
  dockerNets: 172.16.0.0/12
  dockerWg: 172.27.0.0/16
  wgPort: 51820
  logsUrl: https://logs.example.com
  healthHost: example.com
  restartServices: [nginx, nftables]
  adminAllow:
    - 127.0.0.1
    - ::1
    - 203.0.113.10
    - 203.0.113.20
    - 10.8.0.0/24
    - 172.16.0.0/12
""",
    "config/firewall.yaml": """# Packet policy. Address names such as homeIp resolve from config/host.yaml.

log:
  rate: 5/second
  burst: 10

geoDrop:
  setName: geo_drop
  include: /etc/nftables.d/geo-drop.nft
  portsTcp: [80, 443]
  minEntries: 100
  sources:
    - https://example.com/blocked.zone

input:
  publicUdp: [51820]
  publicTcp: [80, 443]
  ssh:
    port: 22
    from: [homeIp, vpn, dockerWg]

forward:
  internal:
    - from: dockerNets
      to: dockerNets
    - from: dockerNets
      to: vpn
    - from: vpn
      to: dockerNets
    - from: vpn
      to: vpn
    - from: dockerWg
      to: dockerNets
    - from: dockerNets
      to: dockerWg
  outboundUdp: [53, 123]
  outboundTcp: [53, 80, 443]

output:
  allowLocal:
    - 127.0.0.0/8
    - dockerNets
    - vpn
    - dockerWg
  outboundUdp: [53, 123]
  outboundTcp: [53, 80, 443]
""",
    "config/sites/default.yaml": """file: default
type: default
cert: example.com
to: https://example.com$request_uri
""",
    "config/sites/example.com.yaml": """file: example.com
type: proxy
names: [example.com, www.example.com]
cert: example.com
upstream: http://127.0.0.1:8080
""",
    "config/sites/admin.example.com.yaml": """file: admin.example.com
type: proxy
names: [admin.example.com]
cert: example.com
upstream: https://127.0.0.1:9443
admin: true
sslVerify: false
""",
    "config/sites/logs.example.com.yaml": """file: logs.example.com
type: proxy
names: [logs.example.com]
cert: logs.example.com
upstream: http://127.0.0.1:9088
admin: true
http11: true
forwarded: false
""",
}


def init_data(data_dir: Path, force: bool = False) -> dict:
    data_dir = data_dir.resolve()
    host_file = data_dir / "config" / "host.yaml"
    if host_file.exists() and not force:
        raise RuntimeError(f"{host_file} already exists. Use --force to overwrite demo files.")

    written = []
    for relative, content in DEMO_FILES.items():
        path = data_dir / relative
        if path.exists() and not force:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
        written.append(relative)

    model = load_host(data_dir)
    problems = check_model(model)
    return {
        "data": str(data_dir),
        "written": written,
        "sites": [site["file"] for site in model["sites"]],
        "check": problems,
    }
