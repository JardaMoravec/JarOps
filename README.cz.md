# jarops

Obecný balíček na správu hostitele: firewall, nginx, Certbot a logy.

Datový projekt nainstaluje `jarops` jako závislost. Příkazy berou `--data`, když je potřeba. Když chybí, `jarops` použije `JAROPS_DATA`, jinak aktuální složku. Tento soubor je česká dokumentace. Hlavní anglický návod je v [README.md](README.md). Konkrétní IP, domény a compose patří do dat.

## Co umí

- Vytvoří lokální datový repozitář příkazem `jarops init`, včetně demo hostitele, firewallu a webů.
- Na serveru po `pip install` připraví pracovní adresář příkazem `jarops init --host`.
- Načte data hostitele z `config/host.yaml`, `config/firewall.yaml` a `config/sites/*.yaml`.
- Vygeneruje nginx vhosty, snippety a pravidla nftables z `firewall.yaml`.
- Obnoví geo seznamy IP používané firewallem.
- Zkontroluje, že vygenerovaný nginx a firewall odpovídají YAML datům.
- Zapíše náhled nginx a firewallu.
- Aplikuje konfiguraci na Linux server: nginx a nftables na hostu.
- Reloadne nginx a při chybě apply vrátí nginx.
- Provozuje API hostitele pro logy, kontejnery a stav systému.
- Spustí, zastaví nebo restartuje povolenou systemd službu přes to API.
- Zjistí aktualizace balíčků hostitele a umí je nainstalovat přes to API.
- Stáhne data z toho API na PC ke kontrole v IDE.
- Na VPS loguje měnící příkazy hostitele a ten audit stáhne přes `logs pull`.
- Přidá doménu a certifikát Let's Encrypt.
- Při apply vytvoří vhost a certifikát pro `host.logsUrl`, pokud ten web v datech chybí.
- Existující certifikáty Let's Encrypt při apply nemění. Nový certifikát vyžádá jen tehdy, když soubory chybí.
- Zamkne admin weby na povolené IP.
- Převede obnovu Certbotu na webroot.
- Nainstaluje self-hosted GitHub runner a právo pro apply.
- Vypne Syncthing STUN keepalive na hostiteli s veřejnou IP.

`jarops` neukládá IP serveru, domény, certifikáty ani surové logy. Ty zůstávají v datovém repozitáři nebo na serveru.

`jarops` je knihovna z GitHubu. Příkaz `jarops check` hledá data v souboru `config/host.yaml`. Když ten soubor v aktuální složce není, skončí chybou.

Když složka ještě data nemá, nejdřív spusť `jarops init`. Až potom `jarops check`.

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

1. Na PC upravíš datové soubory a z datového repozitáře spustíš `jarops check`. Na serveru se ještě nic nemění.
2. Pushneš datové repo na GitHub.
3. Runner na VPS si job vyzvedne odchozím HTTPS na GitHub. GitHub na server SSH neotevírá.
4. Runner nainstaluje `jarops` z GitHubu, checkoutne data, spustí `check` a pak `sudo jarops apply`.
5. `apply` zapíše nginx do `/etc/nginx`, reloadne službu nginx na hostu a nahraje nftables.
6. Z PC `jarops logs pull` přečte `host.logsUrl` přes HTTPS s API tokenem a zapíše `raw.json` pro AI plus markdown reporty pro IDE.

SSH je jen pro první instalaci runneru, sudoers a nouzovou opravu. Běžný deploy SSH z PC nepotřebuje.

## Složky

```
jarops/                 Python balík
jarops/cli.py           příkazy init, check, generate, apply, api, service, updates, syncthing a logs pull
jarops/syncthing.py     vypnutí Syncthing STUN keepalive
jarops/init.py          vytvoření lokálního datového repozitáře s demo soubory
jarops/host.py          příprava pracovního adresáře na serveru
jarops/model.py         načtení a kontrola host.yaml, firewall.yaml a sites
jarops/nginx.py         generování vhostů a snippetů
jarops/firewall.py      generování nftables
jarops/observe.py       čtení firewall logů, kontejnerů a stavu hostitele
jarops/api.py           API na localhostu pro logy, ovládání služby a aktualizace
jarops/service.py       start, stop nebo restart povolené systemd služby
jarops/updates.py       výpis a instalace aktualizací balíčků hostitele
jarops/check.py         kontrola vygenerovaného nginx a firewallu
jarops/apply.py         zápis nginx na hostu, reload nginx, nahrání firewallu
jarops/audit.py         zápis měnících příkazů hostitele do auditu na VPS
jarops/logs.py          stažení dat API z host.logsUrl
jarops/scripts/         hostitelské skripty v balíku
jarops/scripts/lib.sh   společné --data a čtení host.yaml
jarops/scripts/install-host-nginx.sh instalace host nginx a apply konfigurace
jarops/scripts/reload-nginx.sh instalace konfigurace a reload host nginx
jarops/scripts/add-nginx-site.sh nová doména a certifikát
jarops/scripts/nginx-admin-lock.sh zámek admin vhostů
jarops/scripts/migrate-certbot-webroot.sh převod renewal na webroot
jarops/scripts/sync-debian-nginx.sh vygenerování nginx z YAML a instalace na host
jarops/scripts/install-runner.sh self-hosted GitHub runner
jarops/scripts/install-sudoers.sh apply právo pro runner
jarops/scripts/jarops-apply.sh apply wrapper pro sudo
jarops/scripts/install-api.sh služba API hostitele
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

Povinné jsou `name`, `serverIp`, `homeIp`, `vpn`, `logsUrl` a aspoň jeden soubor webu. `dockerNets`, `dockerWg` a `wgPort` jsou volitelné. Nech je, když firewall filtruje Docker nebo WireGuard sítě. `firewall.yaml` drží paketovou politiku: veřejné porty, SSH, další povolené služby, forward, output, poštovní porty a geo drop. Forward s `policy drop` nechá zveřejněné aplikační porty Dockeru zavřené; nginx se k těm aplikacím dostane na localhostu. `forward.allow` otevře jen zveřejněné porty, které nejsou HTTP, třeba poštu nebo Syncthing. `forward.policy: accept` a `output.policy: accept` nechají ty řetězy otevřené. Jména adres jako `homeIp` se berou z `host.yaml`.

## Lokální instalace

Na PC stačí Python 3.11 nebo novější a Git. `apply` na Windows neběží.

`jarops` se instaluje jednou. Data hostitele jsou zvlášť, ve složce s `config/host.yaml`.

Nejdřív nainstaluj knihovnu:

```bash
python -m pip install "jarops @ git+https://github.com/JardaMoravec/JarOps.git@main"
```

Pak se podívej do složky, ve které chceš pracovat.

**Složka už má `config/host.yaml`.** To je hotový datový repozitář, třeba `scheuermann-server-setup`.

```bash
cd /path/to/data-repo
jarops check
```

**Složka soubor `config/host.yaml` nemá.** Sem patří nová nebo skoro prázdná složka, třeba jen s `requirements.txt`. `jarops check` tady skončí hláškou `Missing config/host.yaml`. Nejdřív vytvoř demo data:

```bash
cd /path/to/data-repo
jarops init
jarops check
```

`jarops init` bez `--data` zapíše soubory do aktuální složky. Existující `requirements.txt` nechá být, pokud nepřidáš `--force`.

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

Demo soubory používají dokumentační adresy `203.0.113.10` a `203.0.113.20` a doménu `example.com`. Před apply je nahraď skutečným hostitelem.

Checkout `jarops` a `pip install -e .` patří jen k vývoji samotného nástroje. K běžné instalaci nejsou potřeba.

První instalace na VPS je samostatný jednorázový krok níže. Server si `jarops` později nainstaluje sám z `requirements.txt` datového repa.

## Příkazy

Datové příkazy pouštěj z datového repozitáře. `--data DIR` je volitelné. Když chybí, `jarops` použije `JAROPS_DATA`, jinak aktuální složku s `config/host.yaml`. `jarops --help` a `jarops COMMAND --help` vypíšou stejné parametry.

U každého příkazu je **Mění:**
- **nic** — jen čte nebo vypisuje
- **lokál** — zapisuje soubory na PC
- **VPS** — mění server
- **lokál i VPS** — zapisuje na obou stranách

### `jarops init`

**Mění:** lokál, na serveru VPS

Bez `--host` vytvoří demo data hostitele. Spouštěj ho ve složce, která ještě nemá `config/host.yaml`. Bez toho `jarops check` skončí chybou.

S `--host` připraví Linux server: `/opt/jarops/scripts`, `/opt/jarops/data`, uživatele runneru a právo na apply. S `--url` a `--token` nainstaluje i GitHub runner.

- `--data DIR` — cílový datový repozitář, výchozí `.`
- `--force` — přepíše existující demo soubory
- `--host` — připraví server místo demo dat
- `--dir DIR` — pracovní adresář pro `--host`, výchozí `/opt/jarops`
- `--url URL` — URL datového repa pro runner
- `--token TOKEN` — registrační token runneru
- `--labels LABELS` — štítky runneru; výchozí `host.name` z dat, když tam jsou

```bash
jarops init
jarops check
sudo jarops init --host --url https://github.com/OWNER/DATA-REPO --token TOKEN --labels HOST
```

### `jarops check`

**Mění:** nic

Vygeneruje nginx a firewall z YAML a výsledek ověří. Nic nezapisuje. Potřebuje `config/host.yaml`. Když soubor chybí, nejdřív spusť `jarops init`.

- `--data DIR` — datový repozitář; výchozí `JAROPS_DATA` nebo aktuální složka

```bash
jarops check
```

### `jarops generate`

**Mění:** lokál

Zapíše náhled nginx a firewallu.

- `--data DIR` — datový repozitář; výchozí `JAROPS_DATA` nebo aktuální složka
- `--out DIR` — výstupní složka, povinná, obvykle `.generated`

```bash
jarops generate --out .generated
```

### `jarops apply`

**Mění:** VPS

Aplikuje vygenerovanou konfiguraci na Linux server jako root. Zkontroluje data, případně doinstaluje `nginx`, `nftables`, `openssl` a `certbot`, zazálohuje `/etc/nginx`, zapíše nginx, reloadne službu, obnoví geo seznamy a nahraje nftables. Když certifikát webu chybí, apply nejdřív pustí HTTP ACME výzvu, certifikát vyžádá a teprve potom zapíše HTTPS vhost. Existující certifikáty nemění. Při chybě vrátí nginx. Na Windows skončí chybou.

- `--data DIR` — datový repozitář; výchozí `JAROPS_DATA` nebo aktuální složka

```bash
sudo jarops apply
```

### `jarops geo-update`

**Mění:** VPS

Obnoví geo include soubor z `geoDrop.sources` a nainstaluje týdenní cron. Běží na serveru.

- `--data DIR` — datový repozitář; výchozí `JAROPS_DATA` nebo aktuální složka

```bash
sudo jarops geo-update
```

### `jarops api serve`

**Mění:** nic

Spustí API hostitele na localhostu. Na VPS ho startuje `jarops-api.service`. Jen obsluhuje požadavky.

- `--data DIR` — datový repozitář pro IP hostitele, geo set a `restartServices`; výchozí `JAROPS_DATA` nebo aktuální složka
- `--host ADDR` — adresa, výchozí `127.0.0.1`
- `--port PORT` — port, výchozí `9088`
- `--demo` — demo data bez čtení živého hostitele

```bash
jarops api serve --demo
```

### `jarops api token`

**Mění:** VPS

Vytvoří API token na serveru, pokud chybí, a vypíše cestu k souboru. Existující soubor tokenu nechá beze změny.

- `--file PATH` — soubor tokenu, výchozí `/etc/jarops/api.token`

```bash
sudo jarops api token
```

### `jarops service start`

**Mění:** VPS

Požádá API hostitele o start jedné systemd služby uvedené v `host.restartServices`.

- `NAME` — jméno služby, povinné, třeba `nginx`
- `--data DIR` — datový repozitář s `host.logsUrl`; výchozí `JAROPS_DATA` nebo aktuální složka
- `--url URL` — přepíše `host.logsUrl`

```bash
jarops service start nginx
```

### `jarops service stop`

**Mění:** VPS

Požádá API hostitele o zastavení jedné systemd služby uvedené v `host.restartServices`. Zastavený `nginx` shodí weby. Zastavený `nftables` vypne firewall.

- `NAME` — jméno služby, povinné, třeba `nginx`
- `--data DIR` — datový repozitář s `host.logsUrl`; výchozí `JAROPS_DATA` nebo aktuální složka
- `--url URL` — přepíše `host.logsUrl`

```bash
jarops service stop nginx
```

### `jarops service restart`

**Mění:** VPS

Požádá API hostitele o restart jedné systemd služby uvedené v `host.restartServices`.

- `NAME` — jméno služby, povinné, třeba `nginx`
- `--data DIR` — datový repozitář s `host.logsUrl`; výchozí `JAROPS_DATA` nebo aktuální složka
- `--url URL` — přepíše `host.logsUrl`

```bash
jarops service restart nginx
```

### `jarops updates check`

**Mění:** VPS

Zjistí přes API hostitele, které balíčky jdou nainstalovat. Ve výchozím stavu API nejdřív spustí `apt-get update` a tím obnoví seznamy balíčků na serveru. `--no-refresh` seznamy nechá beze změny.

- `--data DIR` — datový repozitář s `host.logsUrl`; výchozí `JAROPS_DATA` nebo aktuální složka
- `--url URL` — přepíše `host.logsUrl`
- `--no-refresh` — přeskočí `apt-get update` a použije aktuální seznamy balíčků

```bash
jarops updates check
```

### `jarops updates install`

**Mění:** VPS

Požádá API hostitele o instalaci dostupných aktualizací přes `apt-get upgrade`.

- `--data DIR` — datový repozitář s `host.logsUrl`; výchozí `JAROPS_DATA` nebo aktuální složka
- `--url URL` — přepíše `host.logsUrl`

```bash
jarops updates install
```

### `jarops logs pull`

**Mění:** lokál

Stáhne data API do lokální složky. Posílá jen GET s API tokenem. Server nemění. Součástí je i audit příkazů z VPS. Bez `--only` stáhne všechny části.

- `--data DIR` — datový repozitář s `host.logsUrl`; výchozí `JAROPS_DATA` nebo aktuální složka
- `--url URL` — přepíše `host.logsUrl`
- `--out DIR` — výstupní složka, výchozí `.server-state`
- `--only PART` — stáhne jen vybrané části; parametr lze opakovat nebo zadat seznam čárkou. Části: `firewall`, `nginx`, `containers`, `host`, `updates`, `commands`, `apply`

```bash
jarops logs pull
jarops logs pull --only firewall
```

### `jarops syncthing disable-stun`

**Mění:** VPS

Nastaví Syncthing STUN keepalive na 0 a službu restartuje. Spouštěj jako root na Linux serveru. Hodí se na hostitele s veřejnou IP, když odchozí UDP 3478 zůstává zavřené.

- `--config PATH` — cesta k `config.xml`; parametr lze opakovat. Když chybí, `jarops` hledá obvyklá umístění.

```bash
sudo jarops syncthing disable-stun
```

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
2. Spusť `jarops check`.
3. Volitelně `jarops generate --out .generated`.
4. Commitni data. `jarops` commituj jen při změně nástroje.
5. Pushni datový repozitář. Apply na serveru provede jeho GitHub workflow.
6. Z datového repozitáře spusť `jarops logs pull` a v IDE otevři `.server-state/overview.md`. Pro plnou AI analýzu dej `raw.json`.

## Workflow nasazení

Datový projekt má vlastní GitHub Actions. Po pushi nainstaluje `jarops` a spustí ho nad sebou.

```mermaid
flowchart TB
  pushData[Push dat]
  runner[Self-hosted runner]
  install[pip install z requirements.txt]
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
2. Na VPS spustíš `jarops init --host` s URL repa a tím tokenem.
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

Jednou přes SSH. Když chybí `pip`:

```bash
sudo apt-get update
sudo apt-get install -y python3-pip git curl
```

Pak nainstaluj balík a spusť init. Init vytvoří `/opt/jarops` se skripty a adresářem pro data. S `--url` a `--token` nainstaluje i GitHub runner.

Token vezmi v datovém repu: Settings → Actions → Runners → New self-hosted runner. Štítek musí sedět na workflow dat, třeba `nas`. Když je v `/opt/jarops/data` soubor `host.yaml`, `--labels` můžeš vynechat a použije se `host.name`.

```bash
sudo python3 -m pip install "jarops @ git+https://github.com/JardaMoravec/JarOps.git@main"
sudo python3 -m jarops init --host --url https://github.com/OWNER/DATA-REPO --token TOKEN --labels HOST
```

Když pip hlásí `externally-managed-environment`, přidej `--break-system-packages`. Bez tokenu stačí `sudo python3 -m jarops init --host`; runner doplníš později stejným příkazem s `--url` a `--token`.

Instalace `jarops` systémové balíčky jako nginx nedoplní. Ty doinstaluje apply, když chybí.

## Skripty

Po `jarops init --host` jsou skripty v `/opt/jarops/scripts`. Berou `--data DIR` nebo `JAROPS_DATA`. Když obojí chybí, použije se aktuální složka s `config/host.yaml`, jinak `/opt/jarops/data`. Pouštěj je jako root na Linux serveru. Značka **Mění:** je stejná jako u příkazů.

### `scripts/add-nginx-site.sh`

**Mění:** VPS

Přidá doménu, vyžádá certifikát Let's Encrypt a aplikuje nginx. Zapíše YAML webu do datového repozitáře na serveru.

- `--data DIR` — datový repozitář; výchozí `JAROPS_DATA` nebo aktuální složka
- `--domain NAME` — doména, název certifikátu i souboru vhostu
- `--upstream URL` — cíl `http://` nebo `https://`
- `--www` — přidá i `www.NAME`
- `--admin` — zapne zámek z `host.adminAllow`

DNS A záznam musí předem ukazovat na server. Když certifikát selže, HTTP vhost zůstane a příkaz jde spustit znovu.

```bash
sudo bash scripts/add-nginx-site.sh --domain app.example.com --upstream http://127.0.0.1:8090 --www
```

### `scripts/install-host-nginx.sh`

**Mění:** VPS

Případně nainstaluje host nginx a aplikuje vygenerovanou konfiguraci.

- `--data DIR` — datový repozitář; výchozí `JAROPS_DATA` nebo aktuální složka

```bash
sudo bash scripts/install-host-nginx.sh
```

### `scripts/reload-nginx.sh`

**Mění:** VPS

Vygeneruje nginx z YAML, nainstaluje ho na host a službu reloadne.

- `--data DIR` — datový repozitář; výchozí `JAROPS_DATA` nebo aktuální složka

```bash
sudo bash scripts/reload-nginx.sh
```

### `scripts/nginx-admin-lock.sh`

**Mění:** VPS

Znovu aplikuje vygenerovaný nginx, aby admin vhosty použily `host.adminAllow`.

- `--data DIR` — datový repozitář; výchozí `JAROPS_DATA` nebo aktuální složka

```bash
sudo bash scripts/nginx-admin-lock.sh
```

### `scripts/sync-debian-nginx.sh`

**Mění:** VPS

Vygeneruje nginx z YAML a nainstaluje ho do `/etc/nginx`. Používá ho reload.

- `--data DIR` — datový repozitář; výchozí `JAROPS_DATA` nebo aktuální složka

```bash
sudo bash scripts/sync-debian-nginx.sh
```

### `scripts/migrate-certbot-webroot.sh`

**Mění:** VPS

Převede obnovu Let's Encrypt z nginx pluginu na webroot `/var/www/letsencrypt`. Certifikáty znovu nevydává.

```bash
sudo bash scripts/migrate-certbot-webroot.sh
```

### `scripts/certbot-reload-nginx.sh`

**Mění:** VPS

Deploy hook Certbotu: po obnově certifikátu reloadne nginx. Bere stejné `--data` jako reload.

```bash
sudo bash scripts/certbot-reload-nginx.sh
```

### `scripts/install-api.sh`

**Mění:** VPS

Nainstaluje token API a službu `jarops-api.service`.

- `--data DIR` — datový repozitář předaný do `jarops api serve`; výchozí `JAROPS_DATA` nebo aktuální složka

```bash
sudo bash /opt/jarops/scripts/install-api.sh --data /opt/jarops/data
```

### `scripts/install-runner.sh`

**Mění:** VPS

Nainstaluje self-hosted GitHub runner. Runner se k GitHubu připojuje odchozím spojením.

- `--url URL` — URL datového repa, povinné
- `--token TOKEN` — registrační token runneru, povinný
- `--name NAME` — jméno runneru, výchozí krátké jméno hostitele
- `--labels LABELS` — štítky runneru, výchozí `jarops`
- `--user USER` — uživatel runneru, výchozí `github-runner`

```bash
sudo bash scripts/install-runner.sh --url https://github.com/OWNER/DATA-REPO --token TOKEN --labels HOST --user github-runner
```

### `scripts/install-sudoers.sh`

**Mění:** VPS

Povolí uživateli runneru spustit jen `/usr/local/sbin/jarops-apply`.

- `--user NAME` — uživatel runneru, povinný, třeba `github-runner`

```bash
sudo bash scripts/install-sudoers.sh --user github-runner
```

### `scripts/jarops-apply.sh`

**Mění:** VPS

Sudo wrapper pro GitHub runner.

- první argument — cesta k datovému repozitáři

```bash
sudo /usr/local/sbin/jarops-apply /opt/jarops/data
```

Nginx, firewall, runner a `jarops` běží na hostu. Docker zůstává u aplikačních kontejnerů, třeba WireGuardu nebo samotných webů.

## API hostitele

Na VPS běží `jarops api serve` na `127.0.0.1:9088`. nginx ho zveřejní na `host.logsUrl` za admin IP zámkem. Čtení používá GET:

- `/api/summary`
- `/api/incidents`
- `/api/ip`
- `/api/nginx-logs`
- `/api/apply-status`
- `/api/containers`
- `/api/host`
- `/api/updates` — aktualizace balíčků; `refresh=0` přeskočí `apt-get update`
- `/api/commands` — poslední měnící příkazy `jarops` z `/var/lib/jarops/commands.log`

Zápisy:

- `POST /api/service/start` s JSON `{"name":"nginx"}`. Jméno musí být v `host.restartServices`.
- `POST /api/service/stop` s JSON `{"name":"nginx"}`. Jméno musí být v `host.restartServices`.
- `POST /api/service/restart` s JSON `{"name":"nginx"}`. Jméno musí být v `host.restartServices`.
- `POST /api/updates/install` nainstaluje dostupné aktualizace balíčků.

Ostatní POST cesty, PUT, PATCH a DELETE vrátí 405. Každý požadavek potřebuje `Authorization: Bearer` s tokenem z `/etc/jarops/api.token`. Token do gitu nepatří.

Instalace jednou jako root:

```bash
sudo bash /opt/jarops/scripts/install-api.sh --data /opt/jarops/data
```

Token zkopíruj na PC jako `.jarops/api.token` v datovém repozitáři, nebo nastav `JAROPS_API_TOKEN`.

## Logy v IDE

Z datového repozitáře:

```bash
jarops logs pull
```

`jarops logs pull --only firewall` stáhne jen pravidla firewallu a incidenty.

Úplné stažení vytvoří:

- `raw.json` — kompletní surový dump pro AI analýzu
- `overview.md` — úvodní stránka pro člověka
- `incidents.md`
- `firewall.md`
- `containers.md`
- `host.md`
- `nginx.md`
- `updates.md`
- `commands.md`
- `report.md` — stejný obsah jako `overview.md`

Markdown soubory otevři v IDE. `raw.json` použij, když má AI projít nefiltrovaná data z API.
