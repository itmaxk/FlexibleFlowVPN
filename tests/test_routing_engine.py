"""Tests for routing engine."""

from app.models.routing import RoutingRule, RuleTarget, RuleType
from app.services.routing_engine import compile_routing_rules


def _make_rule(name, rule_type, value, target, priority=100, enabled=True) -> RoutingRule:
    return RoutingRule(
        id=0,
        profile_id=1,
        name=name,
        rule_type=rule_type,
        value=value,
        target=target,
        enabled=enabled,
        priority=priority,
    )


def test_empty_rules():
    routing = compile_routing_rules([])
    assert routing["domainStrategy"] == "IPIfNonMatch"
    # Should have at least private IPs + bittorrent block
    assert len(routing["rules"]) >= 2


def test_direct_geoip_ru():
    rules = [
        _make_rule("RU direct", RuleType.GEOIP, "ru", RuleTarget.DIRECT),
    ]
    routing = compile_routing_rules(rules)
    ip_rules = [r for r in routing["rules"] if r.get("outboundTag") == "direct" and "ip" in r]
    geoips = []
    for r in ip_rules:
        geoips.extend(r["ip"])
    assert "geoip:ru" in geoips


def test_us_domains():
    rules = [
        _make_rule("OpenAI", RuleType.DOMAIN, "openai.com", RuleTarget.US),
        _make_rule("Claude", RuleType.DOMAIN, "claude.ai", RuleTarget.US),
    ]
    routing = compile_routing_rules(rules, has_us=True)
    us_rules = [r for r in routing["rules"] if r.get("outboundTag") == "us-proxy"]
    domains = []
    for r in us_rules:
        if "domain" in r:
            domains.extend(r["domain"])
    assert "openai.com" in domains
    assert "claude.ai" in domains


def test_disabled_rules_excluded():
    rules = [
        _make_rule("Active", RuleType.DOMAIN, "active.com", RuleTarget.EU, enabled=True),
        _make_rule("Disabled", RuleType.DOMAIN, "disabled.com", RuleTarget.EU, enabled=False),
    ]
    routing = compile_routing_rules(rules)
    all_domains = []
    for r in routing["rules"]:
        if "domain" in r:
            all_domains.extend(r["domain"])
    assert "active.com" in all_domains
    assert "disabled.com" not in all_domains


def test_priority_order():
    rules = [
        _make_rule("Low", RuleType.DOMAIN, "low.com", RuleTarget.EU, priority=200),
        _make_rule("High", RuleType.DOMAIN, "high.com", RuleTarget.DIRECT, priority=10),
    ]
    routing = compile_routing_rules(rules)
    # Direct rules should come before EU rules
    direct_idx = None
    eu_idx = None
    for i, r in enumerate(routing["rules"]):
        if r.get("outboundTag") == "direct" and "domain" in r:
            direct_idx = i
        if r.get("outboundTag") == "eu-proxy" and "domain" in r:
            eu_idx = i
    if direct_idx is not None and eu_idx is not None:
        assert direct_idx < eu_idx


def test_block_rules():
    rules = [
        _make_rule("Block ads", RuleType.DOMAIN, "ads.example.com", RuleTarget.BLOCK),
    ]
    routing = compile_routing_rules(rules)
    block_domains = []
    for r in routing["rules"]:
        if r.get("outboundTag") == "block" and "domain" in r:
            block_domains.extend(r["domain"])
    assert "ads.example.com" in block_domains
