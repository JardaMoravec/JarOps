"""Validate generated nginx and firewall from host data."""

from __future__ import annotations

from jarops.firewall import generate_firewall, required_firewall_tokens
from jarops.nginx import generate_nginx


def check_model(model: dict) -> list[str]:
    problems: list[str] = []
    generated = generate_nginx(model)
    generated_fw = generate_firewall(model)

    if "nginx/nginx.conf" not in generated:
        problems.append("generated nginx is missing nginx.conf")
    site_files = [name for name in generated if name.startswith("nginx/sites-available/")]
    if len(site_files) != len(model["sites"]):
        problems.append(
            f"generated site count {len(site_files)} does not match data sites {len(model['sites'])}"
        )
    for site in model["sites"]:
        key = f"nginx/sites-available/{site['file']}"
        if key not in generated:
            problems.append(f"generated nginx missing {site['file']}")
            continue
        text = generated[key]
        if site.get("type") == "proxy" and f"proxy_pass {site.get('upstream')};" not in text:
            problems.append(f"{site['file']}: generated vhost missing upstream")
        if site.get("admin") and "admin-allow.conf" not in text:
            problems.append(f"{site['file']}: generated admin vhost missing admin lock")

    for token in required_firewall_tokens(model):
        if token not in generated_fw:
            problems.append(f"generated firewall missing {token}")
    return problems
