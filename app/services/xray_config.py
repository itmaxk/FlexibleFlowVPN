"""Xray JSON config generation for three cascade tiers."""

from __future__ import annotations

import random
import secrets

from app.models.client import StealthSettings
from app.models.routing import RoutingRule
from app.models.server import Server
from app.services.routing_engine import compile_routing_rules


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _vless_outbound(
    tag: str,
    address: str,
    port: int,
    uuid: str,
    pubkey: str,
    short_id: str,
    sni: str = "google.com",
    fp: str = "chrome",
    flow: str = "xtls-rprx-vision",
) -> dict:
    """Build a VLESS+Reality outbound block."""
    return {
        "tag": tag,
        "protocol": "vless",
        "settings": {
            "vnext": [{
                "address": address,
                "port": port,
                "users": [{
                    "id": uuid,
                    "encryption": "none",
                    "flow": flow,
                }],
            }],
        },
        "streamSettings": {
            "network": "tcp",
            "security": "reality",
            "realitySettings": {
                "serverName": sni,
                "fingerprint": fp,
                "publicKey": pubkey,
                "shortId": short_id,
            },
        },
    }


def _vless_inbound(
    tag: str,
    port: int,
    client_uuids: list[str],
    private_key: str,
    short_id: str,
    sni: str = "google.com",
    dest_port: int = 8080,
    flow: str = "xtls-rprx-vision",
    extra_snis: list[str] | None = None,
) -> dict:
    """Build a VLESS+Reality inbound block."""
    short_ids = [short_id]
    # Add a few random short IDs for rotation
    for _ in range(3):
        short_ids.append(secrets.token_hex(4))

    server_names = list(dict.fromkeys([sni] + (extra_snis or [])))

    return {
        "tag": tag,
        "port": port,
        "protocol": "vless",
        "settings": {
            "clients": [
                {"id": uid, "flow": flow} for uid in client_uuids
            ],
            "decryption": "none",
        },
        "streamSettings": {
            "network": "tcp",
            "security": "reality",
            "realitySettings": {
                "dest": f"127.0.0.1:{dest_port}",
                "serverNames": server_names,
                "privateKey": private_key,
                "shortIds": short_ids,
            },
        },
        "sniffing": {
            "enabled": True,
            "destOverride": ["http", "tls", "quic"],
        },
    }


def _stats_and_api() -> tuple[dict, dict, dict, dict]:
    """Return stats, api, policy, and api-inbound for xray stats."""
    api_inbound = {
        "tag": "api-in",
        "port": 10085,
        "listen": "127.0.0.1",
        "protocol": "dokodemo-door",
        "settings": {"address": "127.0.0.1"},
    }
    api_section = {
        "tag": "api",
        "services": ["StatsService"],
    }
    stats = {}
    policy = {
        "levels": {"0": {"statsUserUplink": True, "statsUserDownlink": True}},
        "system": {"statsInboundUplink": True, "statsInboundDownlink": True,
                   "statsOutboundUplink": True, "statsOutboundDownlink": True},
    }
    return stats, api_section, policy, api_inbound


def _parse_sni_list(stealth: StealthSettings | None) -> list[str]:
    """Return extra SNIs from stealth sni_list (excluding empty entries)."""
    if not stealth or not stealth.sni_list:
        return []
    return [s.strip() for s in stealth.sni_list.split(",") if s.strip()]


def _dns_section(stealth: StealthSettings | None) -> dict | None:
    """Build DNS-over-HTTPS section if enabled."""
    if not stealth or not stealth.doh_enabled:
        return None
    return {
        "servers": [
            {"address": stealth.doh_provider, "domains": ["geosite:geolocation-!cn"]},
            "localhost",
        ],
    }


# ---------------------------------------------------------------------------
# Per-tier config generators
# ---------------------------------------------------------------------------

def generate_s1_config(
    s1: Server,
    s2_primary: Server,
    s2_servers: list[Server],
    client_uuids: list[str],
    rules: list[RoutingRule],
    stealth: StealthSettings | None = None,
    has_us: bool = True,
) -> dict:
    """Generate xray config for S1 (RU) — entry point + router.

    S1 has:
    - Inbound: VLESS+Reality for clients
    - Outbounds: eu-proxy (→S2:443), us-proxy (→S2:chain_port), direct, block
    - Routing: full rule set
    - Stats API for monitoring
    """
    s1_privkey = s1.reality_privkey_enc  # caller must decrypt before passing

    # --- Inbounds ---
    inbounds = [
        _vless_inbound(
            tag="vless-in",
            port=s1.xray_port,
            client_uuids=client_uuids,
            private_key=s1_privkey,
            short_id=s1.reality_short_id,
            sni=s1.reality_sni,
            extra_snis=_parse_sni_list(stealth),
        ),
    ]

    # --- Outbounds ---
    # Inter-server UUID: use a deterministic UUID derived from S2 short_id
    s2_uuid = s2_primary.reality_short_id  # will be set by deployer as proper UUID

    outbounds: list[dict] = []

    # EU proxy outbounds (with balancer support for multiple EU servers)
    for i, s2 in enumerate(s2_servers):
        suffix = f"-{i + 1}" if len(s2_servers) > 1 else ""
        outbounds.append(_vless_outbound(
            tag=f"eu-proxy{suffix}",
            address=s2.host,
            port=s2.xray_port,
            uuid=s2_uuid,
            pubkey=s2.reality_pubkey,
            short_id=s2.reality_short_id,
            sni=s2.reality_sni,
            fp=s2.reality_fp,
        ))

    # US proxy (goes to S2 chain port, S2 forwards to S3)
    if has_us:
        outbounds.append(_vless_outbound(
            tag="us-proxy",
            address=s2_primary.host,
            port=s2_primary.xray_chain_port,
            uuid=s2_uuid,
            pubkey=s2_primary.reality_pubkey,
            short_id=s2_primary.reality_short_id,
            sni=s2_primary.reality_sni,
            fp=s2_primary.reality_fp,
        ))

    outbounds.append({"tag": "direct", "protocol": "freedom", "settings": {}})
    outbounds.append({"tag": "block", "protocol": "blackhole",
                       "settings": {"response": {"type": "http"}}})

    # --- Routing ---
    routing = compile_routing_rules(rules, has_us=has_us)

    # If multiple EU servers, use balancer
    if len(s2_servers) > 1:
        eu_tags = [f"eu-proxy-{i + 1}" for i in range(len(s2_servers))]
        routing["balancers"] = [{
            "tag": "eu-balancer",
            "selector": eu_tags,
            "strategy": {"type": "leastPing"},
        }]
        # Replace outboundTag with balancerTag in catch-all
        for rule in routing["rules"]:
            if rule.get("outboundTag") == "eu-proxy":
                del rule["outboundTag"]
                rule["balancerTag"] = "eu-balancer"

    # API routing rule
    routing["rules"].insert(0, {
        "type": "field",
        "inboundTag": ["api-in"],
        "outboundTag": "api",
    })

    # --- Stats ---
    stats, api_section, policy, api_inbound = _stats_and_api()
    inbounds.append(api_inbound)
    outbounds.insert(0, {"tag": "api", "protocol": "freedom", "settings": {}})

    config: dict = {
        "log": {"loglevel": "warning"},
        "stats": stats,
        "api": api_section,
        "policy": policy,
        "inbounds": inbounds,
        "outbounds": outbounds,
        "routing": routing,
    }

    # DNS
    dns = _dns_section(stealth)
    if dns:
        config["dns"] = dns

    return config


def generate_s2_config(
    s2: Server,
    s3_primary: Server | None,
    inter_uuid: str,
    stealth: StealthSettings | None = None,
) -> dict:
    """Generate xray config for S2 (EU) — relay + exit.

    S2 has:
    - Inbound 1 (xray_port=443): accepts from S1, exits to internet
    - Inbound 2 (xray_chain_port=8443): accepts from S1, chains to S3
    - Outbounds: direct (freedom), us-chain (→S3)
    """
    s2_privkey = s2.reality_privkey_enc  # caller must decrypt

    inbounds = [
        _vless_inbound(
            tag="eu-in",
            port=s2.xray_port,
            client_uuids=[inter_uuid],
            private_key=s2_privkey,
            short_id=s2.reality_short_id,
            sni=s2.reality_sni,
        ),
    ]

    outbounds: list[dict] = [
        {"tag": "direct", "protocol": "freedom", "settings": {}},
        {"tag": "block", "protocol": "blackhole",
         "settings": {"response": {"type": "http"}}},
    ]

    routing_rules: list[dict] = []

    # Chain inbound → S3 (if US tier exists)
    if s3_primary:
        inbounds.append(
            _vless_inbound(
                tag="us-chain-in",
                port=s2.xray_chain_port,
                client_uuids=[inter_uuid],
                private_key=s2_privkey,
                short_id=s2.reality_short_id,
                sni=s2.reality_sni,
            ),
        )
        outbounds.insert(0, _vless_outbound(
            tag="us-chain",
            address=s3_primary.host,
            port=s3_primary.xray_port,
            uuid=inter_uuid,
            pubkey=s3_primary.reality_pubkey,
            short_id=s3_primary.reality_short_id,
            sni=s3_primary.reality_sni,
            fp=s3_primary.reality_fp,
        ))
        routing_rules.append({
            "type": "field",
            "inboundTag": ["us-chain-in"],
            "outboundTag": "us-chain",
        })

    # WARP outbound
    if s2.warp_enabled:
        outbounds.append({
            "tag": "warp-socks",
            "protocol": "socks",
            "settings": {
                "servers": [{"address": "127.0.0.1", "port": 40000}],
            },
        })
        # Route eu-in through WARP
        routing_rules.append({
            "type": "field",
            "inboundTag": ["eu-in"],
            "outboundTag": "warp-socks",
        })

    # Stats
    stats, api_section, policy, api_inbound = _stats_and_api()
    inbounds.append(api_inbound)
    outbounds.append({"tag": "api", "protocol": "freedom", "settings": {}})
    routing_rules.insert(0, {
        "type": "field",
        "inboundTag": ["api-in"],
        "outboundTag": "api",
    })

    config: dict = {
        "log": {"loglevel": "warning"},
        "stats": stats,
        "api": api_section,
        "policy": policy,
        "inbounds": inbounds,
        "outbounds": outbounds,
        "routing": {
            "domainStrategy": "AsIs",
            "rules": routing_rules,
        },
    }

    return config


def generate_s3_config(
    s3: Server,
    inter_uuid: str,
    stealth: StealthSettings | None = None,
) -> dict:
    """Generate xray config for S3 (US) — exit node.

    S3 has:
    - Inbound: VLESS+Reality (accepts from S2)
    - Outbound: direct (freedom)
    """
    s3_privkey = s3.reality_privkey_enc  # caller must decrypt

    inbounds = [
        _vless_inbound(
            tag="us-in",
            port=s3.xray_port,
            client_uuids=[inter_uuid],
            private_key=s3_privkey,
            short_id=s3.reality_short_id,
            sni=s3.reality_sni,
        ),
    ]

    outbounds: list[dict] = [
        {"tag": "direct", "protocol": "freedom", "settings": {}},
        {"tag": "block", "protocol": "blackhole",
         "settings": {"response": {"type": "http"}}},
    ]

    routing_rules: list[dict] = []

    # WARP
    if s3.warp_enabled:
        outbounds.append({
            "tag": "warp-socks",
            "protocol": "socks",
            "settings": {
                "servers": [{"address": "127.0.0.1", "port": 40000}],
            },
        })
        routing_rules.append({
            "type": "field",
            "inboundTag": ["us-in"],
            "outboundTag": "warp-socks",
        })

    # Stats
    stats, api_section, policy, api_inbound = _stats_and_api()
    inbounds.append(api_inbound)
    outbounds.append({"tag": "api", "protocol": "freedom", "settings": {}})
    routing_rules.insert(0, {
        "type": "field",
        "inboundTag": ["api-in"],
        "outboundTag": "api",
    })

    config: dict = {
        "log": {"loglevel": "warning"},
        "stats": stats,
        "api": api_section,
        "policy": policy,
        "inbounds": inbounds,
        "outbounds": outbounds,
        "routing": {
            "domainStrategy": "AsIs",
            "rules": routing_rules,
        },
    }

    return config


def generate_single_server_config(
    server: Server,
    client_uuids: list[str],
    stealth: StealthSettings | None = None,
) -> dict:
    """Generate xray config for a single standalone VPN server."""
    server_privkey = server.reality_privkey_enc  # caller must decrypt

    inbounds = [
        _vless_inbound(
            tag="single-in",
            port=server.xray_port,
            client_uuids=client_uuids,
            private_key=server_privkey,
            short_id=server.reality_short_id,
            sni=server.reality_sni,
        ),
    ]

    outbounds: list[dict] = [
        {"tag": "direct", "protocol": "freedom", "settings": {}},
        {"tag": "block", "protocol": "blackhole",
         "settings": {"response": {"type": "http"}}},
    ]

    routing_rules: list[dict] = []
    if server.warp_enabled:
        outbounds.insert(0, {
            "tag": "warp-socks",
            "protocol": "socks",
            "settings": {
                "servers": [{"address": "127.0.0.1", "port": 40000}],
            },
        })
        routing_rules.append({
            "type": "field",
            "inboundTag": ["single-in"],
            "outboundTag": "warp-socks",
        })
    else:
        routing_rules.append({
            "type": "field",
            "inboundTag": ["single-in"],
            "outboundTag": "direct",
        })

    stats, api_section, policy, api_inbound = _stats_and_api()
    inbounds.append(api_inbound)
    outbounds.append({"tag": "api", "protocol": "freedom", "settings": {}})
    routing_rules.insert(0, {
        "type": "field",
        "inboundTag": ["api-in"],
        "outboundTag": "api",
    })

    config: dict = {
        "log": {"loglevel": "warning"},
        "stats": stats,
        "api": api_section,
        "policy": policy,
        "inbounds": inbounds,
        "outbounds": outbounds,
        "routing": {
            "domainStrategy": "AsIs",
            "rules": routing_rules,
        },
    }

    dns = _dns_section(stealth)
    if dns:
        config["dns"] = dns

    return config


def generate_client_config(
    s1: Server,
    client_uuid: str,
    stealth: StealthSettings | None = None,
) -> dict:
    """Generate client-side xray config (connects to S1 only)."""
    outbounds: list[dict] = []

    # Fragment outbound (if enabled)
    if stealth and stealth.fragment_enabled:
        outbounds.append({
            "tag": "fragment",
            "protocol": "freedom",
            "settings": {
                "fragment": {
                    "packets": "tlshello",
                    "length": stealth.fragment_length,
                    "interval": stealth.fragment_interval,
                },
            },
        })

    # Main proxy outbound — pick random SNI if rotation list is set
    _sni_pool = _parse_sni_list(stealth)
    _sni = random.choice(_sni_pool) if _sni_pool else s1.reality_sni

    proxy = _vless_outbound(
        tag="proxy",
        address=s1.domain or s1.host,
        port=s1.xray_port,
        uuid=client_uuid,
        pubkey=s1.reality_pubkey,
        short_id=s1.reality_short_id,
        sni=_sni,
        fp=s1.reality_fp,
    )

    # Fragment dialer
    if stealth and stealth.fragment_enabled:
        proxy["streamSettings"]["sockopt"] = {"dialerProxy": "fragment"}

    # MUX
    if stealth and stealth.mux_enabled:
        proxy["mux"] = {
            "enabled": True,
            "concurrency": stealth.mux_concurrency,
            "xudpConcurrency": stealth.mux_concurrency * 2,
            "xudpProxyUDP443": "reject",
        }

    outbounds.insert(0, proxy)
    outbounds.append({"tag": "direct", "protocol": "freedom", "settings": {}})

    config: dict = {
        "log": {"loglevel": "warning"},
        "inbounds": [{
            "tag": "socks-in",
            "port": 10808,
            "listen": "127.0.0.1",
            "protocol": "socks",
            "settings": {"udp": True},
        }, {
            "tag": "http-in",
            "port": 10809,
            "listen": "127.0.0.1",
            "protocol": "http",
        }],
        "outbounds": outbounds,
        "routing": {
            "domainStrategy": "IPIfNonMatch",
            "rules": [{
                "type": "field",
                "outboundTag": "direct",
                "ip": ["geoip:private"],
            }],
        },
    }

    # DNS
    dns = _dns_section(stealth)
    if dns:
        config["dns"] = dns

    return config
