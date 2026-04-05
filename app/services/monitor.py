"""Real-time monitoring via xray Stats API over SSH."""

from __future__ import annotations

import json
import logging
import re

from app.models.server import Server
from app.services.crypto import decrypt
from app.services.ssh_executor import SSHExecutor

logger = logging.getLogger(__name__)

XRAY_API_CMD = '/usr/local/bin/xray api statsquery --server=127.0.0.1:10085 -pattern ""'
XRAY_BINARY = "/usr/local/bin/xray"


def _make_ssh(server: Server, jump: SSHExecutor | None = None) -> SSHExecutor:
    password = decrypt(server.ssh_password_enc) if server.ssh_password_enc else ""
    return SSHExecutor(
        host=server.host,
        port=server.ssh_port,
        user=server.ssh_user,
        key_path=server.ssh_key_path,
        password=password,
        jump=jump,
    )


def get_server_stats(
    server: Server,
    jump: SSHExecutor | None = None,
) -> dict:
    """Query xray stats API on a server.

    Returns dict with:
    - users: {uuid: {uplink: int, downlink: int}}
    - inbounds: {tag: {uplink, downlink}}
    - outbounds: {tag: {uplink, downlink}}
    - system: {uptime, num_goroutine, ...}
    """
    try:
        ssh = _make_ssh(server, jump=jump)
        with ssh:
            result = ssh.run(XRAY_API_CMD, timeout=10)
            if not result.ok:
                return {"error": result.stderr or "stats query failed"}

            return _parse_stats(result.stdout)
    except Exception as exc:
        return {"error": str(exc)}


def summarize_traffic(stats: dict) -> dict:
    """Summarize uplink/downlink counters from xray stats."""
    if stats.get("error"):
        return {
            "uplink": 0,
            "downlink": 0,
            "total": 0,
            "source": "error",
            "error": stats["error"],
        }

    source = "inbounds" if stats.get("inbounds") else "users"
    bucket = stats.get(source, {})
    uplink = sum(int(item.get("uplink", 0)) for item in bucket.values())
    downlink = sum(int(item.get("downlink", 0)) for item in bucket.values())
    return {
        "uplink": uplink,
        "downlink": downlink,
        "total": uplink + downlink,
        "source": source,
    }


def get_vpn_status(
    server: Server,
    jump: SSHExecutor | None = None,
) -> dict:
    """Get xray install/runtime status, recent errors, and traffic summary."""
    try:
        ssh = _make_ssh(server, jump=jump)
        with ssh:
            installed = ssh.run(f'test -x "{XRAY_BINARY}" && echo yes || echo no').stdout.strip() == "yes"
            active = ssh.run("systemctl is-active xray").stdout.strip() == "active" if installed else False
            enabled = ssh.run("systemctl is-enabled xray 2>/dev/null || true").stdout.strip() if installed else ""
            stats_result = ssh.run(XRAY_API_CMD, timeout=10) if installed else None
            stats = _parse_stats(stats_result.stdout) if stats_result and stats_result.ok else {
                "error": stats_result.stderr or stats_result.stdout or "stats query failed"
            }
            traffic = summarize_traffic(stats)

            error_lines: list[str] = []
            if installed:
                journal_cmd = "journalctl -u xray -n 20 --no-pager 2>/dev/null || true"
                journal = ssh.run(journal_cmd, timeout=10).stdout
                for line in journal.splitlines():
                    lowered = line.lower()
                    if any(token in lowered for token in ("failed", "error", "exception", "bind:", "panic")):
                        error_lines.append(line.strip())

            if stats.get("error"):
                error_lines.append(f"Stats API: {stats['error']}")

            deduped_errors: list[str] = []
            for line in error_lines:
                if line and line not in deduped_errors:
                    deduped_errors.append(line)

            return {
                "installed": installed,
                "running": active,
                "enabled": enabled == "enabled" if enabled else False,
                "status_text": "running" if active else ("installed" if installed else "not installed"),
                "errors": deduped_errors[:5],
                "traffic": traffic,
            }
    except Exception as exc:
        return {
            "installed": False,
            "running": False,
            "enabled": False,
            "status_text": "unreachable",
            "errors": [str(exc)],
            "traffic": {"uplink": 0, "downlink": 0, "total": 0, "source": "error", "error": str(exc)},
        }


def _parse_stats(raw: str) -> dict:
    """Parse xray statsquery output into structured dict."""
    stats = {"users": {}, "inbounds": {}, "outbounds": {}}

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        # Fallback: parse line-by-line format
        return _parse_stats_text(raw)

    for entry in data.get("stat", []):
        name = entry.get("name", "")
        value = int(entry.get("value", 0))

        # Format: "user>>>uuid>>>traffic>>>uplink"
        parts = name.split(">>>")
        if len(parts) == 4:
            category, identifier, _, direction = parts
            bucket = stats.get(f"{category}s", {})
            if identifier not in bucket:
                bucket[identifier] = {"uplink": 0, "downlink": 0}
            bucket[identifier][direction] = value

    return stats


def _parse_stats_text(raw: str) -> dict:
    """Parse text-based stats output."""
    stats = {"users": {}, "inbounds": {}, "outbounds": {}}

    for line in raw.split("\n"):
        match = re.match(r'stat:\s*\{name:"([^"]+)"\s+value:(\d+)\}', line.strip())
        if not match:
            continue
        name, value = match.group(1), int(match.group(2))
        parts = name.split(">>>")
        if len(parts) == 4:
            category, identifier, _, direction = parts
            key = f"{category}s"
            if key in stats:
                if identifier not in stats[key]:
                    stats[key][identifier] = {"uplink": 0, "downlink": 0}
                stats[key][identifier][direction] = int(value)

    return stats


def get_system_info(
    server: Server,
    jump: SSHExecutor | None = None,
) -> dict:
    """Get system info (CPU, RAM, uptime) from a server."""
    try:
        ssh = _make_ssh(server, jump=jump)
        with ssh:
            uptime = ssh.run("uptime -p").stdout
            mem = ssh.run("free -m | awk '/Mem:/ {printf \"%.0f\", $3/$2*100}'").stdout
            cpu = ssh.run("top -bn1 | grep 'Cpu(s)' | awk '{print $2}'").stdout

            return {
                "uptime": uptime,
                "memory_percent": mem,
                "cpu_percent": cpu,
            }
    except Exception as exc:
        return {"error": str(exc)}
