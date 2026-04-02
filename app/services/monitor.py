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
