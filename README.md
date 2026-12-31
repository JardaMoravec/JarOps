# jarops

Generic host tool for firewall, nginx, Certbot and logs.

A data project installs `jarops` as a dependency. Commands take `--data` when needed. If it is omitted, `jarops` uses `JAROPS_DATA`, then the current folder. This repository is the main tool documentation. Concrete IPs, domains and compose files belong in the data repository.

Czech documentation: [README.cz.md](README.cz.md)

## What it does

- Creates a local data repository with `jarops init`, including demo host, firewall and site files.
- Reads host data from `config/host.yaml`, `config/firewall.yaml` and `config/sites/*.yaml`.
- Generates nginx vhosts, snippets and nftables rules from `firewall.yaml`.
- Refreshes geo IP lists used by the firewall.
- Checks that generated nginx and firewall match the YAML data.
- Writes a preview of nginx and firewall files.
- Applies the config on the Linux server: host nginx and host nftables.
- Reloads nginx and rolls nginx back if apply fails.
- Serves a host API for logs, containers and system info.
- Starts, stops or restarts an allow-listed systemd service through that API.
- Lists host package updates and installs them through that API.
- Downloads that API data to the PC for review in the IDE.
- Logs mutating host commands on the VPS and downloads that audit log with `logs pull`.
- Adds a domain and Let's Encrypt certificate.
- Locks admin sites to allowed IPs.
- Switches Certbot renewal to webroot.
- Installs a self-hosted GitHub runner and apply permission.
- Disables Syncthing STUN keepalives on a host with a public IP.

`jarops` does not store server IPs, domains, certificates or raw logs. Those stay in the data repository or on the server.

```bash
python -m pip install .
jarops check --data /path/to/data-repo
# or, from the data repository:
jarops check
```

## Architecture

Three places work together: the local PC, GitHub and the VPS. `jarops` is the tool. The data repository is the source of truth for one host.

| Place | What lives there |
| --- | --- |
| Local PC | Data repo checkout, installed `jarops`, IDE. `check`, `generate` and `logs pull` run here. `apply` does not. |
| GitHub | `JarOps` package repo and the data repo. A `jarops` push only runs tests. A data push starts apply. |
| VPS | Self-hosted runner, installed `jarops`, host nginx, host nftables, Certbot certificates and the logs API. |

```mermaid
flowchart TB
  pcData[PC data repo]
  pcJarops[PC jarops check]
  githubData[GitHub data repo]
  githubJarops[GitHub JarOps]
  runner[VPS self-hosted runner]
  apply[VPS jarops apply]
  nginx[Host nginx]
  nft[Host nftables]
  logsApi[VPS logs API]
  pcLogs[PC jarops logs pull]
  ide[IDE overview.md]
  pcData --> pcJarops --> githubData --> runner --> apply
  githubJarops --> runner
  apply --> nginx
  apply --> nft
  logsApi --> pcLogs --> ide
```

How they communicate:

1. On the PC you edit the data files and run `jarops check` from the data repository. Nothing on the server changes yet.
2. You push the data repo to GitHub.
3. The runner on the VPS picks up the job over outbound HTTPS to GitHub. GitHub never opens SSH to the server.
4. The runner installs `jarops` from GitHub, checks out the data, runs `check` and then `sudo jarops apply`.
5. `apply` writes nginx into `/etc/nginx`, reloads the host nginx service and loads nftables.
6. From the PC, `jarops logs pull` reads `host.logsUrl` over HTTPS with the API token and writes `raw.json` for AI plus markdown reports for the IDE.

SSH is only for the first runner install, sudoers and emergency recovery. Day-to-day deploys do not need SSH from the PC.

## Folders

```
jarops/                 Python package
jarops/cli.py           init, check, generate, apply, api, service, updates, syncthing and logs pull
jarops/syncthing.py     disable Syncthing STUN keepalives
jarops/init.py          create a local data repository with demo files
jarops/model.py         load and validate config/host.yaml, firewall.yaml and sites
jarops/nginx.py         generate vhosts and snippets
jarops/firewall.py      generate nftables
jarops/observe.py       read firewall logs, containers and host status
jarops/api.py           localhost API for logs, service control and package updates
jarops/service.py       start, stop or restart an allow-listed systemd service
jarops/updates.py       list and install host package updates
jarops/check.py         validate generated nginx and firewall
jarops/apply.py         write host nginx, reload nginx, load the firewall
jarops/audit.py         append mutating host commands to the VPS audit log
jarops/logs.py          download API data from host.logsUrl
scripts/                host scripts
scripts/lib.sh          shared --data and host.yaml helpers
scripts/install-host-nginx.sh install host nginx and apply config
scripts/reload-nginx.sh install config and reload host nginx
scripts/add-nginx-site.sh new domain and certificate
scripts/nginx-admin-lock.sh lock admin vhosts
scripts/migrate-certbot-webroot.sh switch renewal to webroot
scripts/sync-debian-nginx.sh generate nginx from YAML and install it on the host
scripts/install-runner.sh self-hosted GitHub runner
scripts/install-sudoers.sh apply permission for the runner
scripts/jarops-apply.sh sudo apply wrapper
scripts/install-api.sh  host API service
tests/                  package tests
.github/workflows/      tests on push
pyproject.toml          package metadata and the jarops command
README.cz.md            Czech documentation
```

Work outputs belong with the data, not here. Run `generate --out .generated` and `logs pull --out .server-state` from the data repository.

## Data

The data repository keeps host settings, firewall settings and one file per site:

```text
config/
  host.yaml
  firewall.yaml
  sites/
    example.com.yaml
```

`config/host.yaml`:

```yaml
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
```

`config/firewall.yaml`:

```yaml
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
  outboundUdp: [53, 123]
  outboundTcp: [53, 80, 443]
output:
  outboundUdp: [53, 123]
  outboundTcp: [53, 80, 443]
```

`config/sites/example.com.yaml`:

```yaml
file: example.com
type: proxy
names: [example.com]
upstream: http://127.0.0.1:8080
```

Required fields are the host addresses, `logsUrl` and at least one site file. `dockerNets` and `dockerWg` stay in the data because application containers still use those networks. `firewall.yaml` holds the packet policy: public ports, SSH, allowed extras, forward, output, mail ports and geo drop. Address names such as `homeIp` resolve from `host.yaml`.

## Local install

The PC needs Python 3.11 or newer. `apply` does not run on Windows. `init`, `check`, `generate` and `logs pull` do.

1. Create a data repository, or open an existing one. Keep `jarops` next to it if you are developing the tool.

From a `jarops` checkout:

```bash
python -m pip install .
mkdir ../data-repo
jarops init --data ../data-repo
```

`init` writes this structure:

```text
data-repo/
  README.md
  requirements.txt
  .gitignore
  .github/workflows/apply.yml
  config/
    host.yaml
    firewall.yaml
    sites/
      default.yaml
      example.com.yaml
      admin.example.com.yaml
      logs.example.com.yaml
```

The demo files use documentation addresses `203.0.113.10` and `203.0.113.20`, domain `example.com`, a public site, an admin site, a logs site and a default redirect. Replace them with the real host before apply. `init` stops if `config/host.yaml` already exists, unless you pass `--force`.

If the data repository already exists:

```text
projekty/
  jarops/
  data-repo/
    config/host.yaml
    config/firewall.yaml
    config/sites/
    requirements.txt
```

2. Install `jarops` on the PC if you have not already.

From the data repository, after `JarOps` is on GitHub:

```bash
python -m pip install -r requirements.txt
```

`requirements.txt` should contain:

```text
jarops @ git+https://github.com/OWNER/JarOps.git@main
```

While developing `jarops` from the sibling folder:

```bash
python -m pip install -e ../jarops
```

From a `jarops` checkout:

```bash
python -m pip install .
```

3. Check that the command works, then run it against the data:

```bash
jarops --help
jarops check
```

Run these commands from the data repository. `--data` is optional: omitted, it uses `JAROPS_DATA`, then the current folder. Pass `--data /path/to/data-repo` from another folder.

The first VPS install is a separate one-time step below. The server later installs `jarops` itself from the data repo `requirements.txt`.

## Commands

Run data commands from the data repository. `--data DIR` is optional. If it is omitted, `jarops` uses `JAROPS_DATA`, then the current folder with `config/host.yaml`. `jarops --help` and `jarops COMMAND --help` print the same parameters.

Each command starts with **Changes:**
- **nothing** — reads or prints only
- **local** — writes files on the PC
- **VPS** — changes the server
- **local and VPS** — writes on both sides

### `jarops init`

**Changes:** local

Create a local data repository with demo files.

- `--data DIR` — target repository, default `.`
- `--force` — overwrite existing demo files

```bash
jarops init --data ../data-repo
```

### `jarops check`

**Changes:** nothing

Generate nginx and firewall from YAML and verify the result. Writes nothing.

- `--data DIR` — data repository; default `JAROPS_DATA` or current folder

```bash
jarops check
```

### `jarops generate`

**Changes:** local

Write a preview of nginx and firewall files.

- `--data DIR` — data repository; default `JAROPS_DATA` or current folder
- `--out DIR` — output folder, required, usually `.generated`

```bash
jarops generate --out .generated
```

### `jarops apply`

**Changes:** VPS

Apply generated config on the Linux server as root. Checks the data, installs host `nginx` and `nftables` if needed, backs up `/etc/nginx`, writes host nginx, reloads nginx, refreshes geo lists and loads nftables. On error it restores nginx. Fails on Windows.

- `--data DIR` — data repository; default `JAROPS_DATA` or current folder

```bash
sudo jarops apply
```

### `jarops geo-update`

**Changes:** VPS

Refresh the geo include file from `geoDrop.sources` and install a weekly cron job. Runs on the server.

- `--data DIR` — data repository; default `JAROPS_DATA` or current folder

```bash
sudo jarops geo-update
```

### `jarops api serve`

**Changes:** nothing

Serve the host API on localhost. On the VPS this is started by `jarops-api.service`. It only serves requests.

- `--data DIR` — data repository for host IP, geo set and `restartServices`; default `JAROPS_DATA` or current folder
- `--host ADDR` — bind address, default `127.0.0.1`
- `--port PORT` — bind port, default `9088`
- `--demo` — serve demo data without reading the live host

```bash
jarops api serve --demo
```

### `jarops api token`

**Changes:** VPS

Create the server API token if it is missing, then print the token path. An existing token file is left unchanged.

- `--file PATH` — token file, default `/etc/jarops/api.token`

```bash
sudo jarops api token
```

### `jarops service start`

**Changes:** VPS

Ask the host API to start one systemd service listed in `host.restartServices`.

- `NAME` — service name, required, for example `nginx`
- `--data DIR` — data repository with `host.logsUrl`; default `JAROPS_DATA` or current folder
- `--url URL` — override `host.logsUrl`

```bash
jarops service start nginx
```

### `jarops service stop`

**Changes:** VPS

Ask the host API to stop one systemd service listed in `host.restartServices`. Stopping `nginx` takes sites down. Stopping `nftables` turns the firewall off.

- `NAME` — service name, required, for example `nginx`
- `--data DIR` — data repository with `host.logsUrl`; default `JAROPS_DATA` or current folder
- `--url URL` — override `host.logsUrl`

```bash
jarops service stop nginx
```

### `jarops service restart`

**Changes:** VPS

Ask the host API to restart one systemd service listed in `host.restartServices`.

- `NAME` — service name, required, for example `nginx`
- `--data DIR` — data repository with `host.logsUrl`; default `JAROPS_DATA` or current folder
- `--url URL` — override `host.logsUrl`

```bash
jarops service restart nginx
```

### `jarops updates check`

**Changes:** VPS

Ask the host API which packages can be installed. By default the API runs `apt-get update` first, which refreshes package lists on the server. `--no-refresh` leaves the lists unchanged.

- `--data DIR` — data repository with `host.logsUrl`; default `JAROPS_DATA` or current folder
- `--url URL` — override `host.logsUrl`
- `--no-refresh` — skip `apt-get update` and use the current package lists

```bash
jarops updates check
```

### `jarops updates install`

**Changes:** VPS

Ask the host API to install available package updates with `apt-get upgrade`.

- `--data DIR` — data repository with `host.logsUrl`; default `JAROPS_DATA` or current folder
- `--url URL` — override `host.logsUrl`

```bash
jarops updates install
```

### `jarops logs pull`

**Changes:** local

Download API data to a local folder. Sends only GET requests with the API token. The server is not changed. Includes the VPS command audit log. Without `--only` it downloads every part.

- `--data DIR` — data repository with `host.logsUrl`; default `JAROPS_DATA` or current folder
- `--url URL` — override `host.logsUrl`
- `--out DIR` — output folder, default `.server-state`
- `--only PART` — download only selected parts; repeat or use a comma list. Parts: `firewall`, `nginx`, `containers`, `host`, `updates`, `commands`, `apply`

```bash
jarops logs pull
jarops logs pull --only firewall
```

### `jarops syncthing disable-stun`

**Changes:** VPS

Set Syncthing STUN keepalives to 0 and restart the service. Run as root on the Linux server. Use it on a host with a public IP when outbound UDP 3478 stays closed.

- `--config PATH` — path to `config.xml`; repeat for more than one file. If omitted, `jarops` searches common locations.

```bash
sudo jarops syncthing disable-stun
```

## PC workflow

```mermaid
flowchart TB
  edit[Edit host.yaml]
  check[jarops check]
  generate[jarops generate]
  commit[Commit and push]
  logs[jarops logs pull]
  ide[IDE overview.md]
  edit --> check --> generate --> commit --> logs --> ide
```

1. Edit `config/host.yaml`, `config/firewall.yaml` or a file in `config/sites/`. A new domain is a new site file. A home IP change is `host.homeIp`.
2. Run `jarops check`.
3. Optionally run `jarops generate --out .generated`.
4. Commit the data. Commit `jarops` only when the tool itself changes.
5. Push the data repository. Its GitHub workflow applies the change on the server.
6. From the data repository run `jarops logs pull` and open `.server-state/overview.md` in the IDE. Give `raw.json` to AI when you want a full analysis.

## Deploy workflow

The data project has its own GitHub Actions. After a push it installs `jarops` and runs it against itself.

```mermaid
flowchart TB
  pushData[Push data]
  runner[Self-hosted runner]
  install[pip install jarops]
  check[jarops check]
  apply[jarops apply]
  nginx[Host nginx]
  firewall[Host nftables]
  pushData --> runner --> install --> check --> apply
  apply --> nginx
  apply --> firewall
```

A `jarops` push only runs tests. It does not deploy a server.

### How the VPS runner works

The runner is a small GitHub service installed on the VPS. It does not wait for someone to connect to the server. It connects to GitHub itself and asks whether there is a job for it.

SSH on the server can stay limited to the home IP, VPN and WireGuard. A normal GitHub cloud machine cannot use that SSH, so the job does not run at GitHub. GitHub only hands over the job. The machine already on the VPS does the work.

Install it once as root:

1. In the data repository on GitHub, create a runner registration token.
2. On the VPS run `install-runner.sh` with the repo URL and that token.
3. The script downloads the runner to `/opt/actions-runner`, registers it to the repo and starts it as a service.
4. After that the token is no longer needed. The runner keeps its own long-lived login.

`install-sudoers.sh` is part of the same first install. The runner user may `sudo` only `/usr/local/sbin/jarops-apply`. It does not get a full root shell.

While it is running:

1. The service keeps an outbound HTTPS connection to GitHub. No inbound port is opened for it.
2. You push the data repository.
3. GitHub reads `.github/workflows/apply.yml`. `runs-on` must match the runner labels, for example `self-hosted` and the host label.
4. The VPS runner takes the job.
5. On the server it checks out the data into its work folder, installs `jarops`, runs `check` and then `sudo jarops-apply`.
6. Apply runs as root on that same machine: it writes nginx, reloads it and loads nftables.
7. GitHub shows the job result under Actions. If a step fails, apply exits with an error and nginx is restored.

From the PC you only git push. The runner starts the server commands because it is already on that server.

The runner is not SSH, not `jarops` and not nginx. It only executes GitHub jobs. It installs `jarops` during the job and starts apply through sudo.

When the runner is installed, GitHub shows it under the data repository Settings → Actions → Runners as online.

## First VPS install

Once over SSH as root:

```bash
sudo python3 -m pip install jarops
sudo bash /opt/jarops/scripts/install-sudoers.sh --user github-runner
sudo bash /opt/jarops/scripts/install-runner.sh --url https://github.com/OWNER/DATA-REPO --token TOKEN --labels HOST
```

`/opt/jarops` is a checkout or script install. Data stay in their own directory, for example `/opt/data-repo`.

`pip install jarops` does not install system packages. On the VPS, missing host tools are installed with `apt-get` when needed: `nginx` and `nftables` during apply or nginx reload, `certbot` when adding a domain, and `openssl` when switching Certbot to webroot. Docker is not installed by `jarops`.

## Scripts

Scripts take `--data DIR` or `JAROPS_DATA`. If both are omitted and the current folder has `config/host.yaml`, they use the current folder. Run them as root on the Linux server. The **Changes:** mark is the same as in Commands.

### `scripts/add-nginx-site.sh`

**Changes:** VPS

Add a domain, request a Let's Encrypt certificate and apply nginx. Writes the site YAML in the data repository on the server.

- `--data DIR` — data repository; default `JAROPS_DATA` or current folder
- `--domain NAME` — domain, certificate name and vhost file name
- `--upstream URL` — `http://` or `https://` target
- `--www` — also add `www.NAME`
- `--admin` — enable the lock from `host.adminAllow`

The DNS A record must already point at the server. If the certificate fails, the HTTP vhost stays and the command can be run again.

```bash
sudo bash scripts/add-nginx-site.sh --domain app.example.com --upstream http://127.0.0.1:8090 --www
```

### `scripts/install-host-nginx.sh`

**Changes:** VPS

Install host nginx if needed and apply generated config.

- `--data DIR` — data repository; default `JAROPS_DATA` or current folder

```bash
sudo bash scripts/install-host-nginx.sh
```

### `scripts/reload-nginx.sh`

**Changes:** VPS

Generate nginx from YAML, install it on the host and reload the service.

- `--data DIR` — data repository; default `JAROPS_DATA` or current folder

```bash
sudo bash scripts/reload-nginx.sh
```

### `scripts/nginx-admin-lock.sh`

**Changes:** VPS

Re-apply generated nginx so admin vhosts use `host.adminAllow`.

- `--data DIR` — data repository; default `JAROPS_DATA` or current folder

```bash
sudo bash scripts/nginx-admin-lock.sh
```

### `scripts/sync-debian-nginx.sh`

**Changes:** VPS

Generate nginx from YAML and install it into `/etc/nginx`. Used by reload.

- `--data DIR` — data repository; default `JAROPS_DATA` or current folder

```bash
sudo bash scripts/sync-debian-nginx.sh
```

### `scripts/migrate-certbot-webroot.sh`

**Changes:** VPS

Switch existing Let's Encrypt renewal from the nginx plugin to webroot `/var/www/letsencrypt`. Does not reissue certificates.

```bash
sudo bash scripts/migrate-certbot-webroot.sh
```

### `scripts/certbot-reload-nginx.sh`

**Changes:** VPS

Certbot deploy hook: reload nginx after certificate renewal. Takes the same `--data` as reload.

```bash
sudo bash scripts/certbot-reload-nginx.sh
```

### `scripts/install-api.sh`

**Changes:** VPS

Install the host API token and `jarops-api.service`.

- `--data DIR` — data repository passed to `jarops api serve`; default `JAROPS_DATA` or current folder

```bash
sudo bash scripts/install-api.sh --data /opt/data-repo
```

### `scripts/install-runner.sh`

**Changes:** VPS

Install a GitHub Actions self-hosted runner. The runner connects outbound to GitHub.

- `--url URL` — data repository URL, required
- `--token TOKEN` — runner registration token, required
- `--name NAME` — runner name, default host short name
- `--labels LABELS` — runner labels, default `jarops`

```bash
sudo bash scripts/install-runner.sh --url https://github.com/OWNER/DATA-REPO --token TOKEN --labels HOST
```

### `scripts/install-sudoers.sh`

**Changes:** VPS

Allow the runner user to run only `/usr/local/sbin/jarops-apply`.

- `--user NAME` — runner user, required, for example `github-runner`

```bash
sudo bash scripts/install-sudoers.sh --user github-runner
```

### `scripts/jarops-apply.sh`

**Changes:** VPS

Sudo wrapper used by the GitHub runner.

- first argument — data repository path

```bash
sudo /usr/local/sbin/jarops-apply /opt/data-repo
```

Nginx, the firewall, the runner and `jarops` run on the host. Docker stays for application containers such as WireGuard or the websites themselves.

## Host API

The VPS runs `jarops api serve` on `127.0.0.1:9088`. nginx publishes it on `host.logsUrl` behind the admin IP lock. Observation uses GET:

- `/api/summary`
- `/api/incidents`
- `/api/ip`
- `/api/nginx-logs`
- `/api/apply-status`
- `/api/containers`
- `/api/host`
- `/api/updates` — package updates; `refresh=0` skips `apt-get update`
- `/api/commands` — recent mutating `jarops` commands from `/var/lib/jarops/commands.log`

Writes:

- `POST /api/service/start` with JSON `{"name":"nginx"}`. The name must be listed in `host.restartServices`.
- `POST /api/service/stop` with JSON `{"name":"nginx"}`. The name must be listed in `host.restartServices`.
- `POST /api/service/restart` with JSON `{"name":"nginx"}`. The name must be listed in `host.restartServices`.
- `POST /api/updates/install` installs available package updates.

Other POST paths, PUT, PATCH and DELETE return 405. Every request needs `Authorization: Bearer` with the token from `/etc/jarops/api.token`. The token stays out of git.

Install once as root:

```bash
sudo bash scripts/install-api.sh --data /path/to/data-repo
```

Copy the token to the PC as `.jarops/api.token` in the data repository, or set `JAROPS_API_TOKEN`.

## Logs in the IDE

From the data repository:

```bash
jarops logs pull
```

`jarops logs pull --only firewall` downloads only firewall rules and incidents.

A full pull creates:

- `raw.json` — complete raw dump for AI analysis
- `overview.md` — human start page
- `incidents.md`
- `firewall.md`
- `containers.md`
- `host.md`
- `nginx.md`
- `updates.md`
- `commands.md`
- `report.md` — same content as `overview.md`

Open the markdown files in the IDE. Use `raw.json` when you want AI to inspect the unfiltered API data.
