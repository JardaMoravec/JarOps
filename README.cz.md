# jarops

Obecný balíček na správu hostitele: firewall, nginx, Certbot a logy.

Datový projekt nainstaluje `jarops` jako závislost a předá mu `--data`. Tento soubor je česká dokumentace. Hlavní anglický návod je v [README.md](README.md). Konkrétní IP, domény a compose patří do dat.

## Co umí

- Vytvoří lokální datový repozitář příkazem `jarops init`, včetně demo hostitele, firewallu a webů.
- Načte data hostitele z `config/host.yaml`, `config/firewall.yaml` a `config/sites/*.yaml`.
- Vygeneruje nginx vhosty, snippety a pravidla nftables z `firewall.yaml`.
- Obnoví geo seznamy IP používané firewallem.
- Zkontroluje, že vygenerovaný nginx a firewall odpovídají YAML datům.
- Zapíše náhled nginx a firewallu.
- Aplikuje konfiguraci na Linux server: nginx a nftables na hostu.
- Reloadne nginx a při chybě apply vrátí nginx.
- Provozuje read-only API hostitele pro logy, kontejnery a stav systému.
- Stáhne data z toho API na PC ke kontrole v IDE.
- Přidá doménu a certifikát Let's Encrypt.
- Zamkne admin weby na povolené IP.
- Převede obnovu Certbotu na webroot.
- Nainstaluje self-hosted GitHub runner a právo pro apply.
- Vypne Syncthing STUN keepalive na hostiteli s veřejnou IP.

`jarops` neukládá IP serveru, domény, certifikáty ani surové logy. Ty zůstávají v datovém repozitáři nebo na serveru.

```bash
python -m pip install .
jarops check --data /path/to/data-repo
```

## Architektura

Spolu pracují tři místa: lokální PC, GitHub a VPS. `jarops` je nástroj. Datový repozitář je zdroj pravdy pro jeden hostitel.

| Místo | Co tam je |
| --- | --- |
| Lokální PC | Checkout datového repa, nainstalovaný `jarops`, IDE. Tady běží `check`, `generate` a `logs pull`. `apply` ne. |
| GitHub | Repo balíku `JarOps` a datové repo. Push `jarops` jen spustí testy. Push dat spustí apply. |
| VPS | Self-hosted runner, nainstalovaný `jarops`, nginx na hostu, nftables na hostu, certifikáty Certbotu a logs API. |

```mermaid
flowchart TB
  pcData[PC datove repo]
  pcJarops[PC jarops check]
  githubData[GitHub datove repo]
  githubJarops[GitHub JarOps]
  runner[VPS self-hosted runner]
  apply[VPS jarops apply]
  nginx[Host nginx]
  nft[nftables na hostu]
  logsApi[VPS logs API]
  pcLogs[PC jarops logs pull]
  ide[IDE overview.md]
  pcData --> pcJarops --> githubData --> runner --> apply
  githubJarops --> runner
  apply --> nginx
  apply --> nft
  logsApi --> pcLogs --> ide
```

Jak spolu komunikují:

1. Na PC upravíš datové soubory a spustíš `jarops check --data .`. Na serveru se ještě nic nemění.
2. Pushneš datové repo na GitHub.
3. Runner na VPS si job vyzvedne odchozím HTTPS na GitHub. GitHub na server SSH neotevírá.
4. Runner nainstaluje `jarops` z GitHubu, checkoutne data, spustí `check` a pak `sudo jarops apply`.
5. `apply` zapíše nginx do `/etc/nginx`, reloadne službu nginx na hostu a nahraje nftables.
6. Z PC `jarops logs pull` přečte `host.logsUrl` přes HTTPS s API tokenem a zapíše `raw.json` pro AI plus markdown reporty pro IDE.

SSH je jen pro první instalaci runneru, sudoers a nouzovou opravu. Běžný deploy SSH z PC nepotřebuje.

## Složky

```
jarops/                 Python balík
jarops/cli.py           příkazy init, check, generate, apply, api, syncthing a logs pull
jarops/syncthing.py     vypnutí Syncthing STUN keepalive
jarops/init.py          vytvoření lokálního datového repozitáře s demo soubory
jarops/model.py         načtení a kontrola host.yaml, firewall.yaml a sites
jarops/nginx.py         generování vhostů a snippetů
jarops/firewall.py      generování nftables
jarops/observe.py       čtení firewall logů, kontejnerů a stavu hostitele
jarops/api.py           read-only API na localhostu
jarops/check.py         kontrola vygenerovaného nginx a firewallu
jarops/apply.py         zápis nginx na hostu, reload nginx, nahrání firewallu
jarops/logs.py          stažení dat API z host.logsUrl
scripts/                hostitelské skripty
scripts/lib.sh          společné --data a čtení host.yaml
scripts/install-host-nginx.sh instalace host nginx a apply konfigurace
scripts/reload-nginx.sh instalace konfigurace a reload host nginx
scripts/add-nginx-site.sh nová doména a certifikát
scripts/nginx-admin-lock.sh zámek admin vhostů
scripts/migrate-certbot-webroot.sh převod renewal na webroot
scripts/sync-debian-nginx.sh vygenerování nginx z YAML a instalace na host
scripts/install-runner.sh self-hosted GitHub runner
scripts/install-sudoers.sh apply právo pro runner
scripts/jarops-apply.sh apply wrapper pro sudo
scripts/install-api.sh  služba read-only API hostitele
tests/                  testy balíku
.github/workflows/      testy při pushi
pyproject.toml          metadata balíku a příkaz jarops
README.md               anglická dokumentace
README.cz.md            česká dokumentace
```

Výstupy práce patří k datům, ne sem. `generate --out .generated` a `logs pull --out .server-state` spouštěj z datového repozitáře.

## Data

Datový repozitář má nastavení hostitele, firewallu a jeden soubor na web:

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

Povinné jsou adresy hostitele, `logsUrl` a aspoň jeden soubor webu. `dockerNets` a `dockerWg` v datech zůstávají, protože aplikační kontejnery ty sítě dál používají. `firewall.yaml` drží paketovou politiku: veřejné porty, SSH, další povolené služby, forward, output, poštovní porty a geo drop. Jména adres jako `homeIp` se berou z `host.yaml`.

## Lokální instalace

Na PC je potřeba Python 3.11 nebo novější. `apply` na Windows neběží. `init`, `check`, `generate` a `logs pull` ano.

1. Vytvoř datový repozitář, nebo otevři existující. Při vývoji nástroje měj `jarops` vedle něj.

Z checkoutu `jarops`:

```bash
python -m pip install .
mkdir ../data-repo
jarops init --data ../data-repo
```

`init` zapíše tuto strukturu:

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

Demo soubory používají dokumentační adresy `203.0.113.10` a `203.0.113.20`, doménu `example.com`, veřejný web, admin web, logs web a výchozí přesměrování. Před apply je nahraď skutečným hostitelem. `init` skončí, pokud už existuje `config/host.yaml`, pokud nepřidáš `--force`.

Když datový repozitář už existuje:

```text
projekty/
  jarops/
  data-repo/
    config/host.yaml
    config/firewall.yaml
    config/sites/
    requirements.txt
```

2. Nainstaluj `jarops` na PC, pokud ještě není.

Z datového repozitáře, až bude `JarOps` na GitHubu:

```bash
python -m pip install -r requirements.txt
```

V `requirements.txt` má být:

```text
jarops @ git+https://github.com/OWNER/JarOps.git@main
```

Při vývoji `jarops` z vedlejší složky:

```bash
python -m pip install -e ../jarops
```

Z checkoutu `jarops`:

```bash
python -m pip install .
```

3. Ověř příkaz a spusť ho nad daty:

```bash
jarops --help
jarops check --data .
```

Příkazy pouštěj z datového repozitáře, nebo předej `--data /path/to/data-repo`.

První instalace na VPS je samostatný jednorázový krok níže. Server si `jarops` později nainstaluje sám z `requirements.txt` datového repa.

## Příkazy

Spouštěj je z datového repozitáře, nebo předej `--data`.

```bash
jarops check --data .
jarops generate --data . --out .generated
jarops logs pull --data . --out .server-state
sudo jarops apply --data .
```

- `check` vygeneruje nginx a firewall z YAML dat a výsledek ověří. Nic nezapisuje.
- `generate` zapíše náhled do `--out`.
- `apply` běží na Linuxu jako root. Zkontroluje data, případně doinstaluje `nginx` a `nftables`, zazálohuje `/etc/nginx`, zapíše nginx, reloadne službu, obnoví geo seznamy a nahraje nftables. Při chybě vrátí nginx.
- `jarops geo-update --data .` obnoví geo include soubor z `geoDrop.sources` a nainstaluje týdenní cron.
- `logs pull` stáhne summary, incidenty, nginx logy, kontejnery, stav hostitele a stav apply z `host.logsUrl`. Posílá jen GET s API tokenem.
- `sudo jarops syncthing disable-stun` nastaví Syncthing STUN keepalive na 0 a službu restartuje. Hodí se na hostitele s veřejnou IP, když odchozí UDP 3478 zůstává zavřené.

`apply` na Windows skončí chybou.

## Workflow na PC

```mermaid
flowchart TB
  edit[Uprava host.yaml]
  check[jarops check]
  generate[jarops generate]
  commit[Commit a push]
  logs[jarops logs pull]
  ide[IDE overview.md]
  edit --> check --> generate --> commit --> logs --> ide
```

1. Uprav `config/host.yaml`, `config/firewall.yaml` nebo soubor v `config/sites/`. Nová doména je nový soubor webu. Změna domácí IP je `host.homeIp`.
2. Spusť `jarops check --data .`.
3. Volitelně `jarops generate --data . --out .generated`.
4. Commitni data. `jarops` commituj jen při změně nástroje.
5. Pushni datový repozitář. Apply na serveru provede jeho GitHub workflow.
6. Z datového repozitáře spusť `jarops logs pull --data . --out .server-state` a v IDE otevři `.server-state/overview.md`. Pro plnou AI analýzu dej `raw.json`.

## Workflow nasazení

Datový projekt má vlastní GitHub Actions. Po pushi nainstaluje `jarops` a spustí ho nad sebou.

```mermaid
flowchart TB
  pushData[Push dat]
  runner[Self-hosted runner]
  install[pip install jarops]
  check[jarops check]
  apply[jarops apply]
  nginx[Host nginx]
  firewall[nftables na hostu]
  pushData --> runner --> install --> check --> apply
  apply --> nginx
  apply --> firewall
```

`jarops` při vlastním pushi jen spouští testy. Server nenasazuje.

### Jak funguje runner na VPS

Runner je malá služba GitHubu nainstalovaná přímo na VPS. Nečeká, až se k serveru někdo připojí. Sama se hlásí GitHubu a ptá se, jestli pro ni není práce.

SSH na server může zůstat jen z domácí IP, VPN a WireGuardu. Běžný GitHub Actions počítač v cloudu se na to SSH nedostane, proto job neběží u GitHubu. GitHub job jen předá. Práci provede stroj, který už na serveru je.

Instalace je jednou jako root:

1. Na GitHubu u datového repa vygeneruješ registrační token pro runner.
2. Na VPS spustíš `install-runner.sh` s URL repa a tím tokenem.
3. Skript stáhne runner do `/opt/actions-runner`, zaregistruje ho k repu a spustí ho jako službu.
4. Token potom už nepotřebuješ. Runner má vlastní dlouhodobé přihlášení.

K tomu patří `install-sudoers.sh`. Runner běží jako běžný uživatel a smí přes `sudo` spustit jen `/usr/local/sbin/jarops-apply`. Celý root shell nedostane.

Za běhu:

1. Služba na VPS drží odchozí HTTPS spojení na GitHub. Příchozí port se kvůli tomu neotevírá.
2. Pushneš datové repo.
3. GitHub přečte `.github/workflows/apply.yml`. `runs-on` musí sedět na štítky runneru, třeba `self-hosted` a štítek hostitele.
4. Runner na VPS job převezme.
5. Na serveru ve své pracovní složce udělá checkout dat, nainstaluje `jarops`, spustí `check` a pak `sudo jarops-apply`.
6. Apply už běží jako root na tom samém stroji: zapíše nginx, reloadne ho a nahraje nftables.
7. Výsledek jobu GitHub ukáže v záložce Actions. Když krok selže, apply skončí chybou a nginx se vrátí.

Z PC posíláš jen git push. Příkazy na serveru spouští runner, protože už na tom serveru je.

Runner není SSH, není to `jarops` a není to nginx. Jen vykonává GitHub joby. `jarops` nainstaluje až při jobu a apply spustí přes sudo.

Až runner poběží, v GitHubu u datového repa ho uvidíš v Settings → Actions → Runners jako online.

## První instalace na VPS

Jednou přes SSH jako root:

```bash
sudo python3 -m pip install jarops
sudo bash /opt/jarops/scripts/install-sudoers.sh --user github-runner
sudo bash /opt/jarops/scripts/install-runner.sh --url https://github.com/OWNER/DATA-REPO --token TOKEN --labels HOST
```

Cesta `/opt/jarops` je checkout nebo instalace skriptů. Data zůstanou ve svém adresáři, třeba `/opt/data-repo`.

`pip install jarops` systémové balíčky neinstaluje. Na VPS se chybějící nástroje doinstalují přes `apt-get`: `nginx` a `nftables` při apply nebo reloadu nginx, `certbot` při nové doméně a `openssl` při převodu Certbotu na webroot. Docker `jarops` neinstaluje.

## Skripty

Skripty berou `--data DIR` nebo `JAROPS_DATA`. Když je aktuální složka datový repozitář s `config/host.yaml`, `--data` může být `.`.

Nová doména:

```bash
sudo bash scripts/add-nginx-site.sh --data /path/to/data-repo --domain app.example.com --upstream http://127.0.0.1:8090
sudo bash scripts/add-nginx-site.sh --data /path/to/data-repo --domain tools.example.com --upstream https://127.0.0.1:9443 --admin
```

- `--domain` je doména, název certifikátu i souboru vhostu
- `--upstream` je `http://` nebo `https://` cíl
- `--www` přidá `www`
- `--admin` zapne zámek z `host.adminAllow`

DNS A záznam musí předem ukazovat na server. Když certifikát selže, HTTP vhost zůstane a příkaz jde spustit znovu.

Nginx na hostu:

```bash
sudo bash scripts/install-host-nginx.sh --data /path/to/data-repo
sudo bash scripts/reload-nginx.sh --data /path/to/data-repo
sudo bash scripts/nginx-admin-lock.sh --data /path/to/data-repo
```

Nginx, firewall, runner a `jarops` běží na hostu. Docker zůstává u aplikačních kontejnerů, třeba WireGuardu nebo samotných webů.

Certbot používá webroot `/var/www/letsencrypt`:

```bash
sudo bash scripts/migrate-certbot-webroot.sh
```

## Read-only API

Na VPS běží `jarops api serve` na `127.0.0.1:9088`. nginx ho zveřejní na `host.logsUrl` za admin IP zámkem. API přijímá jen GET:

- `/api/summary`
- `/api/incidents`
- `/api/ip`
- `/api/nginx-logs`
- `/api/apply-status`
- `/api/containers`
- `/api/host`

POST, PUT, PATCH a DELETE vrátí 405. Každý požadavek potřebuje `Authorization: Bearer` s tokenem z `/etc/jarops/api.token`. Token do gitu nepatří.

Instalace jednou jako root:

```bash
sudo bash scripts/install-api.sh --data /path/to/data-repo
```

Token zkopíruj na PC jako `.jarops/api.token` v datovém repozitáři, nebo nastav `JAROPS_API_TOKEN`.

## Logy v IDE

Z datového repozitáře:

```bash
jarops logs pull --data . --out .server-state
```

Vznikne:

- `raw.json` — kompletní surový dump pro AI analýzu
- `overview.md` — úvodní stránka pro člověka
- `incidents.md`
- `firewall.md`
- `containers.md`
- `host.md`
- `nginx.md`
- `report.md` — stejný obsah jako `overview.md`

Markdown soubory otevři v IDE. `raw.json` použij, když má AI projít nefiltrovaná data z API.
