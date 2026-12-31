"""Generate nftables rules from host data."""

from __future__ import annotations


DEFAULT_INPUT = {
    "publicTcp": [80, 443],
    "ssh": {"port": 22, "from": ["homeIp", "vpn"]},
    "allow": [],
}
DEFAULT_FORWARD = {
    "internal": [
        {"from": "dockerNets", "to": "dockerNets"},
        {"from": "dockerNets", "to": "vpn"},
        {"from": "vpn", "to": "dockerNets"},
        {"from": "vpn", "to": "vpn"},
        {"from": "dockerWg", "to": "dockerNets"},
        {"from": "dockerNets", "to": "dockerWg"},
    ],
    "outboundUdp": [53, 123],
    "outboundTcp": [53, 80, 443],
}
DEFAULT_OUTPUT = {
    "allowLocal": ["127.0.0.0/8", "dockerNets", "vpn", "dockerWg"],
    "outboundUdp": [53, 123],
    "outboundTcp": [53, 80, 443],
}


def mail_ports(fw: dict) -> list:
    if fw.get("dockerMailTcp"):
        return list(fw["dockerMailTcp"])
    forward = fw.get("forward") or {}
    return list(forward.get("dockerMailTcp") or [])


def _addr(host: dict, name: str) -> str:
    if name in host:
        return str(host[name])
    return str(name)


def _ports(values) -> str:
    items = [str(item) for item in (values or [])]
    if len(items) == 1:
        return items[0]
    return "{ " + ", ".join(items) + " }"


def _log(fw: dict) -> tuple[str, str]:
    log = fw.get("log") or {}
    return str(log.get("rate") or "5/second"), str(log.get("burst") or 10)


def _section(fw: dict, key: str, defaults: dict) -> dict:
    current = fw.get(key)
    if not current:
        return dict(defaults)
    if not isinstance(current, dict):
        raise ValueError(f"firewall.{key} must be a mapping")
    return {**defaults, **current}


def generate_firewall(model: dict) -> str:
    host = model["host"]
    fw = model["firewall"]
    rate, burst = _log(fw)
    geo = fw.get("geoDrop") or {}
    inp = _section(fw, "input", DEFAULT_INPUT)
    fwd = _section(fw, "forward", DEFAULT_FORWARD)
    out = _section(fw, "output", DEFAULT_OUTPUT)
    public_udp = list(inp.get("publicUdp") or [])
    public_tcp = inp.get("publicTcp") or [80, 443]
    mail = mail_ports(fw)

    geo_set = ""
    geo_rules: list[str] = []
    geo_include = ""
    if geo:
        set_name = geo["setName"]
        geo_ports = _ports(geo.get("portsTcp") or public_tcp)
        geo_set = f"""  set {set_name} {{
    type ipv4_addr
    flags interval
    auto-merge
  }}
"""
        geo_rules = [
            f'    ip saddr @{set_name} tcp dport {geo_ports} limit rate {rate} burst {burst} packets log prefix "nft-drop-geo: "',
            f"    ip saddr @{set_name} tcp dport {geo_ports} counter drop",
        ]
        geo_include = f'\ninclude "{geo["include"]}"\n'

    input_rules = []
    if public_udp:
        input_rules.extend(
            [
                f"    udp dport {_ports(public_udp)} counter accept",
                "",
            ]
        )
    ssh = inp.get("ssh") or {}
    ssh_port = ssh.get("port") or 22
    for source in ssh.get("from") or []:
        input_rules.append(
            f"    ip saddr {_addr(host, source)} tcp dport {ssh_port} counter accept"
        )
    if ssh.get("from"):
        input_rules.append("")
    for rule in inp.get("allow") or []:
        proto = rule["proto"]
        port = rule["port"]
        for source in rule.get("from") or []:
            input_rules.append(
                f"    ip saddr {_addr(host, source)} {proto} dport {port} counter accept"
            )

    forward_rules: list[str] = []
    for rule in fwd.get("internal") or []:
        forward_rules.append(
            f"    ip saddr {_addr(host, rule['from'])} ip daddr {_addr(host, rule['to'])} counter accept"
        )
    if fwd.get("internal"):
        forward_rules.append("")
    mail_from = fwd.get("dockerMailFrom") or "dockerNets"
    mail_exclude = fwd.get("dockerMailExclude")
    outbound_sources = []
    for name in ("dockerNets", "vpn", "dockerWg"):
        if name in host or any(
            rule.get("from") == name or rule.get("to") == name
            for rule in (fwd.get("internal") or [])
        ):
            outbound_sources.append(name)
    for source in outbound_sources:
        addr = _addr(host, source)
        forward_rules.append(
            f"    ip saddr {addr} udp dport {_ports(fwd.get('outboundUdp'))} counter accept"
        )
        forward_rules.append(
            f"    ip saddr {addr} tcp dport {_ports(fwd.get('outboundTcp'))} counter accept"
        )
        if source == mail_from:
            extra = f" ip saddr != {_addr(host, mail_exclude)}" if mail_exclude else ""
            for port in mail:
                forward_rules.append(
                    f"    ip saddr {addr}{extra} tcp dport {port} counter accept"
                )
    if fwd.get("tracerouteUdp"):
        forward_rules.append(
            f"    ip saddr {_addr(host, 'dockerNets')} udp dport {fwd['tracerouteUdp']} counter accept"
        )
    forward_rules.append(
        f"    meta nfproto ipv6 udp dport {_ports(fwd.get('outboundUdp'))} counter accept"
    )
    forward_rules.append(
        f"    meta nfproto ipv6 tcp dport {_ports(fwd.get('outboundTcp'))} counter accept"
    )

    output_rules: list[str] = []
    for dest in out.get("allowLocal") or []:
        output_rules.append(f"    ip daddr {_addr(host, dest)} counter accept")
    output_rules.append("")
    output_rules.append(f"    udp dport {_ports(out.get('outboundUdp'))} counter accept")
    output_rules.append(f"    tcp dport {_ports(out.get('outboundTcp'))} counter accept")
    if out.get("tracerouteUdp"):
        output_rules.append(f"    udp dport {out['tracerouteUdp']} counter accept")
    output_rules.append(
        f"    meta nfproto ipv6 udp dport {_ports(out.get('outboundUdp'))} counter accept"
    )
    output_rules.append(
        f"    meta nfproto ipv6 tcp dport {_ports(out.get('outboundTcp'))} counter accept"
    )

    input_body = "\n".join(input_rules).rstrip()
    if geo_rules:
        input_body += "\n\n" + "\n".join(geo_rules)
    input_body += f"\n\n    tcp dport {_ports(public_tcp)} counter accept"

    return f"""#!/usr/sbin/nft -f
table inet filter {{
{geo_set}  chain input {{
    type filter hook input priority filter; policy drop;
    ct state established,related counter accept
    iif "lo" counter accept
    meta l4proto {{ icmp, ipv6-icmp }} counter accept

{input_body}

    limit rate {rate} burst {burst} packets log prefix "nft-drop-in: "
    counter drop
  }}
  chain forward {{
    type filter hook forward priority filter; policy drop;
    ct state established,related counter accept
    ct state invalid counter drop
    iif "lo" counter accept
    meta l4proto {{ icmp, ipv6-icmp }} counter accept

{chr(10).join(forward_rules)}

    limit rate {rate} burst {burst} packets log prefix "nft-drop-fwd: "
    counter drop
  }}
  chain output {{
    type filter hook output priority filter; policy drop;
    ct state established,related counter accept
    oif "lo" counter accept
    meta l4proto {{ icmp, ipv6-icmp }} counter accept

{chr(10).join(output_rules)}

    limit rate {rate} burst {burst} packets log prefix "nft-drop-out: " flags skuid
    counter drop
  }}
}}{geo_include}"""


def required_firewall_tokens(model: dict) -> list[str]:
    host = model["host"]
    fw = model["firewall"]
    inp = _section(fw, "input", DEFAULT_INPUT)
    public_udp = list(inp.get("publicUdp") or [])
    tokens = [
        host["homeIp"],
        host["vpn"],
        host["dockerNets"],
        host["dockerWg"],
        "nft-drop-in:",
        "nft-drop-fwd:",
        "nft-drop-out:",
        "flags skuid",
    ]
    if public_udp:
        tokens.append(str(public_udp[0]))
    ssh = inp.get("ssh") or {}
    if ssh:
        tokens.append(f"tcp dport {ssh.get('port') or 22}")
    for rule in inp.get("allow") or []:
        tokens.append(f"{rule['proto']} dport {rule['port']}")
    public_tcp = inp.get("publicTcp") or [80, 443]
    tokens.append(f"tcp dport {_ports(public_tcp)}")
    for port in mail_ports(fw):
        tokens.append(f"tcp dport {port}")
    geo = fw.get("geoDrop") or {}
    if geo:
        tokens.extend(["nft-drop-geo:", geo["include"]])
    return tokens
