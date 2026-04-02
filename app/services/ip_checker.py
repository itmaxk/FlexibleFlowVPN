"""Check server IPs against block lists (via SSH through S1)."""

from __future__ import annotations

import logging

from app.services.ssh_executor import SSHExecutor

logger = logging.getLogger(__name__)


def check_ip_blocked(
    ssh: SSHExecutor,
    ip: str,
) -> dict:
    """Check if an IP is in known block lists. Runs curl on the remote server.

    Returns dict with check results.
    """
    results = {}

    # Check antizapret (Russian block list)
    az_result = ssh.run(
        f'curl -sf --max-time 10 "https://check.antizapret.info/ip/{ip}" 2>/dev/null || echo "error"',
        timeout=15,
    )
    if az_result.ok and az_result.stdout != "error":
        blocked = "blocked" in az_result.stdout.lower() or "yes" in az_result.stdout.lower()
        results["antizapret"] = {
            "blocked": blocked,
            "raw": az_result.stdout[:200],
        }
    else:
        results["antizapret"] = {"blocked": None, "raw": "Check unavailable"}

    # Check via ipinfo.io for general info
    info_result = ssh.run(
        f'curl -sf --max-time 10 "https://ipinfo.io/{ip}/json" 2>/dev/null || echo "{{}}"',
        timeout=15,
    )
    if info_result.ok:
        results["ipinfo"] = info_result.stdout[:500]

    return results


def check_all_ips(
    ssh_jump: SSHExecutor,
    ips: list[str],
) -> dict[str, dict]:
    """Check multiple IPs through the jump host."""
    results = {}
    for ip in ips:
        results[ip] = check_ip_blocked(ssh_jump, ip)
    return results
