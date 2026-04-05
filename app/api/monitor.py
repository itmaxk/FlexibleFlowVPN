"""API: WebSocket monitoring and stats."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.models.profile import InstallMode
from app.services import server_manager as mgr
from app.services.crypto import decrypt
from app.services.monitor import get_server_stats, get_system_info, get_vpn_status
from app.services.ssh_executor import SSHExecutor

router = APIRouter(tags=["monitor"])

# ---------------------------------------------------------------------------
# Traffic check helpers
# ---------------------------------------------------------------------------

# Typical test domains with expected routing tier in a standard cascade setup
_TEST_CASES = [
    {"domain": "openai.com",    "label": "OpenAI",       "expected": "us"},
    {"domain": "claude.ai",     "label": "Claude AI",    "expected": "us"},
    {"domain": "netflix.com",   "label": "Netflix",      "expected": "us"},
    {"domain": "facebook.com",  "label": "Facebook",     "expected": "eu"},
    {"domain": "instagram.com", "label": "Instagram",    "expected": "eu"},
    {"domain": "youtube.com",   "label": "YouTube",      "expected": "eu"},
    {"domain": "twitter.com",   "label": "Twitter/X",    "expected": "eu"},
    {"domain": "mail.ru",       "label": "Mail.ru",      "expected": "direct"},
    {"domain": "vk.com",        "label": "ВКонтакте",    "expected": "direct"},
    {"domain": "yandex.ru",     "label": "Яндекс",       "expected": "direct"},
]

# Simplified geosite → domain membership for the most common presets
_GEOSITE_DOMAINS: dict[str, list[str]] = {
    "openai":               ["openai.com", "claude.ai"],
    "category-ai-!cn":      ["openai.com", "claude.ai"],
    "netflix":              ["netflix.com"],
    "facebook":             ["facebook.com", "instagram.com", "whatsapp.com"],
    "twitter":              ["twitter.com", "x.com"],
    "youtube":              ["youtube.com"],
    "google":               ["google.com", "gmail.com", "youtube.com"],
    "geolocation-!cn":      ["openai.com", "netflix.com", "facebook.com", "instagram.com",
                             "twitter.com", "youtube.com", "google.com"],
    "ru":                   ["mail.ru", "vk.com", "vk.me", "yandex.ru", "yandex.net", "ya.ru",
                             "ok.ru", "odnoklassniki.ru", "rambler.ru", "lenta.ru", "rbc.ru",
                             "ria.ru", "tass.ru", "sberbank.ru", "sber.ru", "gosuslugi.ru",
                             "2ip.io", "2ip.ru"],
    "category-social-media": ["facebook.com", "instagram.com", "twitter.com", "x.com"],
    "streaming":            ["netflix.com", "youtube.com"],
    "ai_services":          ["openai.com", "claude.ai"],
    "dev_tools":            ["github.com", "gitlab.com"],
}


def _match_domain(test_domain: str, rule_value: str) -> bool:
    rv = rule_value.lstrip(".")
    return test_domain == rv or test_domain.endswith("." + rv)


def _match_geosite(test_domain: str, rule_value: str) -> bool:
    key = rule_value.lower().removeprefix("geosite:")
    return any(_match_domain(test_domain, d) for d in _GEOSITE_DOMAINS.get(key, []))


def _resolve_target(domain: str, rules: list) -> tuple[str, str]:
    """Return (target, matched_rule_name) for domain based on enabled rules."""
    for rule in sorted(rules, key=lambda r: r.priority):
        if not rule.enabled:
            continue
        if rule.rule_type == "domain" and _match_domain(domain, rule.value):
            return rule.target, rule.name
        if rule.rule_type == "geosite" and _match_geosite(domain, rule.value):
            return rule.target, rule.name
    return "eu", ""  # catch-all: unmatched traffic goes to EU (mirrors routing_engine)


@router.get("/api/monitor/stats")
def get_stats(profile_id: int):
    """Get current stats for all servers in profile (one-shot)."""
    profile = mgr.get_profile(profile_id)
    if not profile:
        return {"error": "Profile not found"}

    servers = mgr.list_servers(profile_id)
    entry_server = mgr.get_entry_server(profile_id, servers)
    if not entry_server:
        return {"error": "No entry server"}

    results = {}

    results[entry_server.id] = {
        "server": entry_server.name,
        "tier": entry_server.tier,
        "stats": get_server_stats(entry_server),
        "system": get_system_info(entry_server),
        "vpn": get_vpn_status(entry_server),
    }

    if profile.install_mode == InstallMode.SINGLE:
        return results

    password = decrypt(entry_server.ssh_password_enc) if entry_server.ssh_password_enc else ""
    jump = SSHExecutor(
        host=entry_server.host, port=entry_server.ssh_port, user=entry_server.ssh_user,
        key_path=entry_server.ssh_key_path, password=password,
    )
    try:
        jump.connect()
        for s in servers:
            if s.id != entry_server.id:
                results[s.id] = {
                    "server": s.name,
                    "tier": s.tier,
                    "stats": get_server_stats(s, jump=jump),
                    "system": get_system_info(s, jump=jump),
                    "vpn": get_vpn_status(s, jump=jump),
                }
    except Exception as exc:
        for s in servers:
            if s.id not in results:
                results[s.id] = {"error": str(exc)}
    finally:
        jump.close()

    return results


@router.get("/api/monitor/traffic-check")
def traffic_check(profile_id: int):
    """Check how configured routing rules handle a set of well-known domains.

    For each test domain the endpoint:
    1. Matches the domain against the profile's enabled routing rules.
    2. Reports the configured target (direct/eu/us/block).
    3. SSHes into every tier server to fetch its public exit IP via ipify.
    """
    profile = mgr.get_profile(profile_id)
    if not profile:
        return {"error": "Profile not found"}

    servers = mgr.list_servers(profile_id)
    rules = mgr.list_rules(profile_id)
    entry_server = mgr.get_entry_server(profile_id, servers)

    # ------------------------------------------------------------------
    # Collect exit IPs for each tier
    # ------------------------------------------------------------------
    tier_exit_ips: dict[str, str] = {}
    tier_errors: dict[str, str] = {}

    _IP_CMD = "curl -s --max-time 6 https://api.ipify.org"

    if entry_server:
        password = decrypt(entry_server.ssh_password_enc) if entry_server.ssh_password_enc else ""
        jump = SSHExecutor(
            host=entry_server.host,
            port=entry_server.ssh_port,
            user=entry_server.ssh_user,
            key_path=entry_server.ssh_key_path,
            password=password,
        )
        try:
            jump.connect()
            res = jump.run(_IP_CMD, timeout=12)
            tier_exit_ips["ru"] = res.stdout.strip() if res.ok and res.stdout.strip() else ""
            if not tier_exit_ips.get("ru"):
                tier_errors["ru"] = res.stderr or "no output"

            if profile.install_mode != InstallMode.SINGLE:
                for s in servers:
                    if s.id == entry_server.id:
                        continue
                    tier = s.tier
                    if tier in tier_exit_ips:
                        continue
                    try:
                        s_password = decrypt(s.ssh_password_enc) if s.ssh_password_enc else ""
                        s_ssh = SSHExecutor(
                            host=s.host,
                            port=s.ssh_port,
                            user=s.ssh_user,
                            key_path=s.ssh_key_path,
                            password=s_password,
                            jump=jump,
                        )
                        with s_ssh:
                            r = s_ssh.run(_IP_CMD, timeout=12)
                            tier_exit_ips[tier] = r.stdout.strip() if r.ok and r.stdout.strip() else ""
                            if not tier_exit_ips.get(tier):
                                tier_errors[tier] = r.stderr or "no output"
                    except Exception as exc:
                        tier_errors[tier] = str(exc)
        except Exception as exc:
            tier_errors["ru"] = str(exc)
        finally:
            jump.close()

    # ------------------------------------------------------------------
    # Match each test domain against routing rules
    # ------------------------------------------------------------------
    is_cascade = profile.install_mode != InstallMode.SINGLE

    checks = []
    for tc in _TEST_CASES:
        domain = tc["domain"]
        if is_cascade:
            target, matched_rule = _resolve_target(domain, rules)
        else:
            target, matched_rule = "direct", "(single mode)"

        exit_tier = target if target not in ("direct", "block") else "ru"
        exit_ip = tier_exit_ips.get(exit_tier, "")

        checks.append({
            "domain": domain,
            "label": tc["label"],
            "target": target,
            "matched_rule": matched_rule,
            "exit_ip": exit_ip,
        })

    return {
        "checks": checks,
        "exit_ips": tier_exit_ips,
        "tier_errors": tier_errors,
        "is_cascade": is_cascade,
    }


@router.get("/api/monitor/check-domain")
def check_domain(profile_id: int, domain: str):
    """Check routing target and exit IP for a single domain."""
    domain = domain.strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0]

    profile = mgr.get_profile(profile_id)
    if not profile:
        return {"error": "Profile not found"}

    servers = mgr.list_servers(profile_id)
    rules = mgr.list_rules(profile_id)
    is_cascade = profile.install_mode != InstallMode.SINGLE

    if is_cascade:
        target, matched_rule = _resolve_target(domain, rules)
    else:
        target, matched_rule = "direct", "(single mode)"

    # Get exit IP for the resolved tier
    exit_ip = ""
    exit_tier = target if target not in ("direct", "block") else "ru"
    entry_server = mgr.get_entry_server(profile_id, servers)
    if entry_server:
        _IP_CMD = "curl -s --max-time 6 https://api.ipify.org"
        password = decrypt(entry_server.ssh_password_enc) if entry_server.ssh_password_enc else ""
        jump = SSHExecutor(
            host=entry_server.host, port=entry_server.ssh_port,
            user=entry_server.ssh_user, key_path=entry_server.ssh_key_path,
            password=password,
        )
        try:
            jump.connect()
            if exit_tier == "ru":
                res = jump.run(_IP_CMD, timeout=12)
                exit_ip = res.stdout.strip() if res.ok else ""
            else:
                target_server = next((s for s in servers if s.tier == exit_tier), None)
                if target_server:
                    t_password = decrypt(target_server.ssh_password_enc) if target_server.ssh_password_enc else ""
                    t_ssh = SSHExecutor(
                        host=target_server.host, port=target_server.ssh_port,
                        user=target_server.ssh_user, key_path=target_server.ssh_key_path,
                        password=t_password, jump=jump,
                    )
                    with t_ssh:
                        res = t_ssh.run(_IP_CMD, timeout=12)
                        exit_ip = res.stdout.strip() if res.ok else ""
        except Exception:
            pass
        finally:
            jump.close()

    return {
        "domain": domain,
        "target": target,
        "matched_rule": matched_rule,
        "exit_ip": exit_ip,
    }


@router.websocket("/api/ws/monitor")
async def ws_monitor(websocket: WebSocket, profile_id: int = 0):
    """WebSocket endpoint pushing stats every 10 seconds."""
    await websocket.accept()
    try:
        while True:
            if profile_id:
                stats = await asyncio.to_thread(get_stats, profile_id)
                await websocket.send_json(stats)
            else:
                await websocket.send_json({"error": "No profile_id"})
            await asyncio.sleep(10)
    except WebSocketDisconnect:
        pass
    except Exception:
        await websocket.close()
