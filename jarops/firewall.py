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


PRIVATE_NETS = ["10.0.0.0/8", "100.64.0.0/10", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16"]


def _nets(value) -> list[str]:
    return [str(v) for v in value] if isinstance(value, list) else [str(value)]


def _match(value) -> str:
    """One network as is, several as an nftables set."""
    nets = _nets(value)
    return nets[0] if len(nets) == 1 else "{ " + ", ".join(nets) + " }"


def _addr(host: dict, name: str) -> str:
    if name in host:
        return _match(host[name])
    return str(name)


def _known_addr(host: dict, name: str) -> str | None:
    if name in host:
        return _match(host[name])
    if name in ("dockerNets", "dockerWg", "homeIp", "vpn", "serverIp"):
        return None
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
    forward_accept = str(fwd.get("policy") or "drop") == "accept"
    output_accept = str(out.get("policy") or "drop") == "accept"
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
    ssh_sources = []
    for source in ssh.get("from") or []:
        addr = _known_addr(host, source)
        if addr:
            ssh_sources.append(addr)
    for addr in ssh_sources:
        input_rules.append(
            f"    ip saddr {addr} tcp dport {ssh_port} counter accept"
        )
    if ssh_sources:
        input_rules.append("")
    for rule in inp.get("allow") or []:
        proto = rule["proto"]
        port = rule["port"]
        for source in rule.get("from") or []:
            addr = _known_addr(host, source)
            if not addr:
                continue
            input_rules.append(
                f"    ip saddr {addr} {proto} dport {port} counter accept"
            )

    forward_rules: list[str] = []
    icmp_rule = "    meta l4proto { icmp, ipv6-icmp } counter accept\n"
    block_private = bool(fwd.get("blockPrivate")) and not forward_accept
    if block_private and not host.get("dockerNets"):
        raise ValueError("firewall.forward.blockPrivate needs host.dockerNets")
    if not forward_accept:
        for rule in fwd.get("internal") or []:
            src = _known_addr(host, rule["from"])
            dst = _known_addr(host, rule["to"])
            if src and dst:
                forward_rules.append(
                    f"    ip saddr {src} ip daddr {dst} counter accept"
                )
        if fwd.get("internal"):
            forward_rules.append("")
        mail_from = fwd.get("dockerMailFrom") or "dockerNets"
        mail_exclude = fwd.get("dockerMailExclude")
        outbound_sources = []
        for name in ("dockerNets", "vpn", "dockerWg"):
            if name in host:
                outbound_sources.append(name)
        if block_private:
            docker = _addr(host, "dockerNets")
            # Containers may still use a DNS resolver on the LAN, such as the router.
            for proto, key in (("udp", "outboundUdp"), ("tcp", "outboundTcp")):
                if "53" in [str(port) for port in fwd.get(key) or []]:
                    forward_rules.append(f"    ip saddr {docker} {proto} dport 53 counter accept")
            private = f"    ip saddr {docker} ip daddr {_match(PRIVATE_NETS)}"
            forward_rules += [
                f'{private} limit rate {rate} burst {burst} packets log prefix "nft-drop-fwd: "',
                f"{private} counter drop",
                icmp_rule.rstrip(),
                "",
            ]
            icmp_rule = ""
        for source in outbound_sources:
            addr = _addr(host, source)
            forward_rules.append(
                f"    ip saddr {addr} udp dport {_ports(fwd.get('outboundUdp'))} counter accept"
            )
            forward_rules.append(
                f"    ip saddr {addr} tcp dport {_ports(fwd.get('outboundTcp'))} counter accept"
            )
            if source == mail_from:
                extra = ""
                if mail_exclude:
                    excluded = _known_addr(host, mail_exclude)
                    if excluded:
                        extra = f" ip saddr != {excluded}"
                for port in mail:
                    forward_rules.append(
                        f"    ip saddr {addr}{extra} tcp dport {port} counter accept"
                    )
        if fwd.get("tracerouteUdp") and "dockerNets" in host:
            forward_rules.append(
                f"    ip saddr {_addr(host, 'dockerNets')} udp dport {fwd['tracerouteUdp']} counter accept"
            )
        docker_dest = _addr(host, "dockerNets") if host.get("dockerNets") else ""
        for rule in fwd.get("allow") or []:
            proto = rule["proto"]
            port = rule["port"]
            dest = f"ip daddr {docker_dest} " if docker_dest else ""
            sources = rule.get("from") or []
            if sources:
                for source in sources:
                    addr = _known_addr(host, source)
                    if not addr:
                        continue
                    forward_rules.append(
                        f"    ip saddr {addr} {dest}{proto} dport {port} counter accept"
                    )
            else:
                forward_rules.append(
                    f"    {dest}{proto} dport {port} counter accept"
                )
        if fwd.get("allow"):
            forward_rules.append("")
        # These rules match any direction, so strict mode leaves IPv6 forwarding closed.
        if not block_private:
            forward_rules.append(
                f"    meta nfproto ipv6 udp dport {_ports(fwd.get('outboundUdp'))} counter accept"
            )
            forward_rules.append(
                f"    meta nfproto ipv6 tcp dport {_ports(fwd.get('outboundTcp'))} counter accept"
            )

    output_rules: list[str] = []
    if not output_accept:
        for dest in out.get("allowLocal") or []:
            addr = _known_addr(host, dest)
            if not addr:
                continue
            output_rules.append(f"    ip daddr {addr} counter accept")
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
    # After every accept rule, so allowed discovery traffic still passes.
    if (fw.get("log") or {}).get("ignoreBroadcast") is True:
        input_body += "\n\n    meta pkttype broadcast counter drop\n    meta pkttype multicast counter drop"

    if forward_accept:
        forward_chain = """  chain forward {
    type filter hook forward priority filter; policy accept;
  }"""
    else:
        forward_chain = f"""  chain forward {{
    type filter hook forward priority filter; policy drop;
    ct state established,related counter accept
    ct state invalid counter drop
    iif "lo" counter accept
{icmp_rule}
{chr(10).join(forward_rules)}

    limit rate {rate} burst {burst} packets log prefix "nft-drop-fwd: "
    counter drop
  }}"""

    if output_accept:
        output_chain = """  chain output {
    type filter hook output priority filter; policy accept;
  }"""
    else:
        output_chain = f"""  chain output {{
    type filter hook output priority filter; policy drop;
    ct state established,related counter accept
    oif "lo" counter accept
    meta l4proto {{ icmp, ipv6-icmp }} counter accept

{chr(10).join(output_rules)}

    limit rate {rate} burst {burst} packets log prefix "nft-drop-out: " flags skuid
    counter drop
  }}"""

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
{forward_chain}
{output_chain}
}}{geo_include}"""


def required_firewall_tokens(model: dict) -> list[str]:
    host = model["host"]
    fw = model["firewall"]
    inp = _section(fw, "input", DEFAULT_INPUT)
    public_udp = list(inp.get("publicUdp") or [])
    fwd = _section(fw, "forward", DEFAULT_FORWARD)
    out = _section(fw, "output", DEFAULT_OUTPUT)
    tokens = [
        host["homeIp"],
        host["vpn"],
        "nft-drop-in:",
    ]
    forward_drop = str(fwd.get("policy") or "drop") != "accept"
    output_drop = str(out.get("policy") or "drop") != "accept"
    if forward_drop or output_drop:
        for key in ("dockerNets", "dockerWg"):
            if host.get(key):
                tokens.extend(_nets(host[key]))
    if forward_drop:
        tokens.append("nft-drop-fwd:")
    if output_drop:
        tokens.extend(["nft-drop-out:", "flags skuid"])
    if public_udp:
        tokens.append(str(public_udp[0]))
    if (fw.get("log") or {}).get("ignoreBroadcast") is True:
        tokens.append("meta pkttype broadcast")
    ssh = inp.get("ssh") or {}
    if ssh:
        tokens.append(f"tcp dport {ssh.get('port') or 22}")
    for rule in inp.get("allow") or []:
        tokens.append(f"{rule['proto']} dport {rule['port']}")
    if forward_drop:
        for rule in fwd.get("allow") or []:
            tokens.append(f"{rule['proto']} dport {rule['port']}")
    public_tcp = inp.get("publicTcp") or [80, 443]
    tokens.append(f"tcp dport {_ports(public_tcp)}")
    public_tcp_set = {str(port) for port in public_tcp}
    for port in mail_ports(fw):
        if str(port) in public_tcp_set or forward_drop:
            tokens.append(f"tcp dport {port}")
    geo = fw.get("geoDrop") or {}
    if geo:
        tokens.extend(["nft-drop-geo:", geo["include"]])
    return tokens
