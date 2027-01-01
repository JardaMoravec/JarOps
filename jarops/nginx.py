"""Generate nginx vhosts and snippets from host data."""

from __future__ import annotations

from pathlib import Path


def generate_nginx(model: dict) -> dict[str, str]:
    host = model["host"]
    files = {
        "nginx/nginx.conf": _nginx_conf(),
        "nginx/snippets/acme-challenge.conf": _acme_snippet(),
        "nginx/snippets/admin-allow.conf": _admin_allow(host),
        "nginx/html/admin-403.html": _admin_403(),
    }
    for site in model["sites"]:
        files[f"nginx/sites-available/{site['file']}"] = render_site(site, host)
    return files


def render_acme_bootstrap(site: dict) -> str:
    if site.get("type") == "default":
        return (
            "server {\n"
            "    listen 80 default_server;\n"
            "    listen [::]:80 default_server;\n"
            "    server_name _;\n"
            "    include /etc/nginx/snippets/acme-challenge.conf;\n\n"
            "    location / {\n"
            "        return 404;\n"
            "    }\n"
            "}\n"
        )
    return (
        "server {\n"
        + _listen_http(site)
        + f"    server_name {_names(site)};\n"
        + "    include /etc/nginx/snippets/acme-challenge.conf;\n\n"
        + "    location / {\n"
        + "        return 404;\n"
        + "    }\n"
        + "}\n"
    )


def render_site(site: dict, host: dict) -> str:
    kind = site["type"]
    if kind == "proxy":
        return _proxy_site(site, host)
    if kind == "redirect":
        return _redirect_site(site, host)
    if kind == "wildcard-redirect":
        return _wildcard_redirect(site, host)
    if kind == "default":
        return _default_site(site, host)
    raise ValueError(f"Unknown site type: {kind}")


def _names(site: dict) -> str:
    names = site.get("names") or [site.get("domain") or site["file"]]
    return " ".join(names)


def _cert_name(site: dict) -> str:
    return str(site.get("cert") or site.get("domain") or site["file"])


def _admin(site: dict) -> str:
    return "    include /etc/nginx/snippets/admin-allow.conf;\n" if site.get("admin") else ""


def _ssl(site: dict) -> str:
    cert = _cert_name(site)
    lines = [
        f"    ssl_certificate /etc/letsencrypt/live/{cert}/fullchain.pem;",
        f"    ssl_certificate_key /etc/letsencrypt/live/{cert}/privkey.pem;",
    ]
    if site.get("sslOptions", True):
        lines.append("    include /etc/letsencrypt/options-ssl-nginx.conf;")
        lines.append("    ssl_dhparam /etc/letsencrypt/ssl-dhparams.pem;")
    return "\n".join(lines) + "\n"


def _listen_https(site: dict) -> str:
    http2 = " http2" if site.get("http2") else ""
    lines = []
    if site.get("listenIpv6"):
        extra = " ipv6only=on" if site.get("ipv6Only") else ""
        ssl = "" if site.get("ipv6Ssl") is False else " ssl"
        lines.append(f"    listen [::]:443{ssl}{http2}{extra};")
    lines.append(f"    listen 443 ssl{http2};")
    return "\n".join(lines) + "\n"


def _listen_http(site: dict) -> str:
    lines = ["    listen 80;"]
    if site.get("listenIpv6"):
        lines.append("    listen [::]:80;")
    return "\n".join(lines) + "\n"


def _proxy_headers(site: dict) -> str:
    headers = [
        "        proxy_set_header Host $host;",
        "        proxy_set_header X-Real-IP $remote_addr;",
        "        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;",
        "        proxy_set_header X-Forwarded-Proto $scheme;",
    ]
    if site.get("forwarded", True):
        headers.append("        proxy_set_header X-Forwarded-Host $host;")
        headers.append("        proxy_set_header X-Forwarded-Port 443;")
    if site.get("websocket") or site.get("http11"):
        headers.append("        proxy_http_version 1.1;")
    if site.get("websocket"):
        headers.append("        proxy_set_header Upgrade $http_upgrade;")
        headers.append('        proxy_set_header Connection "upgrade";')
    if site.get("sslVerify") is False:
        headers.append("        proxy_ssl_verify off;")
    return "\n".join(headers) + "\n"


def _proxy_location(site: dict, extra: str = "") -> str:
    body = [f"        proxy_pass {site['upstream']};"]
    if extra:
        body.append(extra.rstrip())
    return "    location / {\n" + "\n".join(body) + "\n" + _proxy_headers(site) + "    }\n"


def _http_redirect(site: dict, target: str | None = None) -> str:
    dest = target or "https://$host$request_uri"
    return (
        "server {\n"
        + _listen_http(site)
        + f"    server_name {_names(site)};\n"
        + _admin(site)
        + "    include /etc/nginx/snippets/acme-challenge.conf;\n\n"
        + "    location / {\n"
        + f"        return 301 {dest};\n"
        + "    }\n"
        + "}\n"
    )


def _proxy_site(site: dict, host: dict) -> str:
    chunks = []
    canonical = site.get("canonical")
    if site.get("www") and canonical:
        chunks.append(
            "server {\n"
            + _listen_http(site)
            + f"    server_name {_names(site)};\n"
            + "    include /etc/nginx/snippets/acme-challenge.conf;\n\n"
            + "    location / {\n"
            + f"        return 301 https://{canonical}$request_uri;\n"
            + "    }\n"
            + "}\n"
        )
        chunks.append(
            "server {\n"
            + _listen_https(site)
            + f"    server_name www.{canonical};\n"
            + _ssl(site)
            + f"    return 301 https://{canonical}$request_uri;\n"
            + "}\n"
        )
        https_names = canonical
    else:
        chunks.append(_http_redirect(site))
        https_names = _names(site)

    extras = []
    if site.get("clientMaxBodySize") is not None:
        extras.append(f"    client_max_body_size {site['clientMaxBodySize']};")
    if site.get("root"):
        extras.append(f"    root {site['root']};")
        extras.append("    index index.html;")
    location_extra = ""
    if site.get("proxyReadTimeout"):
        location_extra += f"        proxy_read_timeout {site['proxyReadTimeout']};\n"
    if site.get("proxySendTimeout"):
        location_extra += f"        proxy_send_timeout {site['proxySendTimeout']};\n"
    if site.get("proxyBufferingOff"):
        location_extra += "        proxy_buffering off;\n"

    https = (
        "server {\n"
        + _listen_https(site)
        + f"    server_name {https_names};\n"
        + _admin(site)
        + _ssl(site)
        + (("\n".join(extras) + "\n") if extras else "")
        + "\n"
        + _proxy_location(site, location_extra)
    )
    if site.get("imageCache"):
        https += (
            "\n    location ~* \\.(jpg|jpeg|png|gif|webp|svg)$ {\n"
            "        expires 1y;\n"
            '        add_header Cache-Control "public, must-revalidate, proxy-revalidate";\n'
            f"        proxy_pass {site['upstream']};\n"
            + _proxy_headers(site)
            + "    }\n"
        )
    https += "}\n"
    chunks.append(https)
    return "\n".join(chunks)


def _redirect_site(site: dict, host: dict) -> str:
    target = site["to"]
    https = (
        "server {\n"
        + _listen_https(site)
        + f"    server_name {_names(site)};\n"
        + _ssl(site)
        + f"    return 301 {target};\n"
        + "}\n"
    )
    return https + "\n" + _http_redirect(site)


def _wildcard_redirect(site: dict, host: dict) -> str:
    names = _names(site)
    return (
        "server {\n"
        "    listen 80;\n"
        f"    server_name {names};\n"
        "    include /etc/nginx/snippets/acme-challenge.conf;\n\n"
        "    location / {\n"
        "        return 301 https://$host$request_uri;\n"
        "    }\n"
        "}\n\n"
        "server {\n"
        "    listen 443 ssl;\n"
        f"    server_name {names};\n"
        + _ssl(site)
        + "\n"
        + f"    if ($host ~* {site['hostPattern']}) {{\n"
        + f"        return 301 {site['subdomainTo']};\n"
        + "    }\n\n"
        + f"    return 301 {site['to']};\n"
        + "}\n"
    )


def _group_redirects(site: dict) -> str:
    blocks = []
    for group in site.get("groups") or []:
        names = " ".join(group["names"])
        blocks.append(
            "server {\n"
            "    listen 80;\n"
            "    listen 443 ssl;\n"
            f"    server_name {names};\n"
            "    include /etc/nginx/snippets/acme-challenge.conf;\n"
            "    location / {\n"
            f"        return 301 {group['to']};\n"
            "    }\n"
            "}\n"
        )
    return "\n".join(blocks)


def _default_site(site: dict, host: dict) -> str:
    body = _group_redirects(site)
    body += (
        "\nserver {\n"
        "    listen 80 default_server;\n"
        "    listen [::]:80 default_server;\n"
        "    listen 443 ssl default_server;\n"
        "    listen [::]:443 ssl default_server;\n"
        "    server_name _;\n"
        + _ssl(site)
        + "    include /etc/nginx/snippets/acme-challenge.conf;\n"
        + "    location / {\n"
        + f"        return 301 {site['to']};\n"
        + "    }\n"
        + "}\n"
    )
    return body


def _nginx_conf() -> str:
    return """user www-data;
worker_processes auto;
pid /run/nginx.pid;
error_log /var/log/nginx/error.log warn;

events {
    worker_connections 768;
}

http {
    sendfile on;
    tcp_nopush on;
    types_hash_max_size 2048;
    server_names_hash_bucket_size 128;

    include /etc/nginx/mime.types;
    default_type application/octet-stream;

    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_prefer_server_ciphers on;

    access_log /var/log/nginx/access.log;

    gzip on;

    include /etc/nginx/sites-enabled/*;
}
"""


def _acme_snippet() -> str:
    return """location ^~ /.well-known/acme-challenge/ {
    allow all;
    default_type text/plain;
    root /var/www/letsencrypt;
}
"""


def _admin_allow(host: dict) -> str:
    allows = host.get("adminAllow")
    if not allows:
        allows = [
            "127.0.0.1",
            "::1",
            host["serverIp"],
            host["homeIp"],
            host["vpn"],
        ]
        docker = host.get("dockerNets")
        if docker:
            allows.extend(docker if isinstance(docker, list) else [docker])
    lines = [
        "# Generated by jarops from host data.",
        "# Include inside the admin server {} block.",
        "",
    ]
    for item in allows:
        lines.append(f"allow {item};")
    lines.extend(
        [
            "deny all;",
            "",
            "error_page 403 /admin-403.html;",
            "",
            "location = /admin-403.html {",
            "    allow all;",
            "    internal;",
            "    root /etc/nginx/html;",
            "    default_type text/html;",
            "    charset utf-8;",
            "}",
            "",
        ]
    )
    return "\n".join(lines)


def _admin_403() -> str:
    return """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>403 Forbidden</title>
    <style>
        :root {
            color-scheme: light dark;
            --bg: #f4f6f8;
            --card: #ffffff;
            --text: #1b2430;
            --muted: #5b6775;
            --line: #d7dee6;
            --code: #8a3b2a;
        }
        @media (prefers-color-scheme: dark) {
            :root {
                --bg: #10151c;
                --card: #18202a;
                --text: #edf2f7;
                --muted: #9aa7b5;
                --line: #2b3644;
                --code: #e08a74;
            }
        }
        * { box-sizing: border-box; }
        html, body { height: 100%; }
        body {
            margin: 0;
            display: grid;
            place-items: center;
            padding: 24px;
            background: var(--bg);
            color: var(--text);
            font: 16px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif;
        }
        main {
            width: min(28rem, 100%);
            padding: 2rem 1.75rem 1.75rem;
            background: var(--card);
            border: 1px solid var(--line);
            border-radius: 16px;
        }
        .code {
            margin: 0 0 0.5rem;
            color: var(--code);
            font-size: 0.85rem;
            font-weight: 700;
            letter-spacing: 0.12em;
            text-transform: uppercase;
        }
        h1 {
            margin: 0 0 0.75rem;
            font-size: 1.6rem;
            line-height: 1.2;
        }
        p { margin: 0; color: var(--muted); }
    </style>
</head>
<body>
    <main>
        <p class="code">403</p>
        <h1>Access denied</h1>
        <p>This page is only available from an allowed network.</p>
    </main>
</body>
</html>
"""


def write_generated(files: dict[str, str], out_dir: Path) -> None:
    for relative, content in files.items():
        path = out_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
