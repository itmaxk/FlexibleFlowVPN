"""Compile routing rules from DB into xray routing section."""

from __future__ import annotations

from app.models.routing import RoutingRule, RuleTarget, RuleType


def compile_routing_rules(rules: list[RoutingRule], has_us: bool = True) -> dict:
    """Build xray routing section from a list of RoutingRule objects.

    Rule evaluation order (first match wins):
    1. Private IPs -> direct
    2. Rules with target=direct (geoip:ru, custom domains, etc.)
    3. Block rules
    4. Rules with target=us (AI, streaming, geoip:us)
    5. Rules with target=eu
    6. Catch-all -> eu-proxy (first outbound)
    """
    enabled = [r for r in rules if r.enabled]
    enabled.sort(key=lambda r: r.priority)

    xray_rules: list[dict] = []

    # 1. Private IPs always direct
    xray_rules.append({
        "type": "field",
        "outboundTag": "direct",
        "ip": ["geoip:private"],
    })

    # Group rules by target
    direct_rules = [r for r in enabled if r.target == RuleTarget.DIRECT]
    block_rules = [r for r in enabled if r.target == RuleTarget.BLOCK]
    us_rules = [r for r in enabled if r.target == RuleTarget.US]
    eu_rules = [r for r in enabled if r.target == RuleTarget.EU]

    # 2. Direct rules
    _append_grouped(xray_rules, direct_rules, "direct")

    # 3. Block
    xray_rules.append({
        "type": "field",
        "outboundTag": "block",
        "protocol": ["bittorrent"],
    })
    _append_grouped(xray_rules, block_rules, "block")

    # 4. US rules
    if has_us:
        tag = "us-proxy"
        _append_grouped(xray_rules, us_rules, tag)

    # 5. EU rules
    _append_grouped(xray_rules, eu_rules, "eu-proxy")

    # 6. Catch-all: everything else goes to EU (not direct)
    xray_rules.append({
        "type": "field",
        "outboundTag": "eu-proxy",
        "network": "tcp,udp",
    })

    return {
        "domainStrategy": "IPIfNonMatch",
        "rules": xray_rules,
    }


def _append_grouped(
    xray_rules: list[dict],
    rules: list[RoutingRule],
    outbound_tag: str,
) -> None:
    """Group rules by type and append xray routing entries."""
    geoip: list[str] = []
    geosite: list[str] = []
    domains: list[str] = []
    ips: list[str] = []

    for r in rules:
        if r.rule_type == RuleType.GEOIP:
            geoip.append(f"geoip:{r.value}")
        elif r.rule_type == RuleType.GEOSITE:
            geosite.append(f"geosite:{r.value}")
        elif r.rule_type == RuleType.DOMAIN:
            domains.append(r.value)
        elif r.rule_type == RuleType.IP_CIDR:
            ips.append(r.value)

    if geoip or ips:
        xray_rules.append({
            "type": "field",
            "outboundTag": outbound_tag,
            "ip": geoip + ips,
        })

    if geosite or domains:
        xray_rules.append({
            "type": "field",
            "outboundTag": outbound_tag,
            "domain": geosite + domains,
        })
