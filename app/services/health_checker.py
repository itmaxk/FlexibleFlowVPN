"""Health checks, auto-healing, and failover for cascade servers."""

from __future__ import annotations

import logging

from app.database import get_db
from app.models.server import Server
from app.services.crypto import decrypt
from app.services.ssh_executor import SSHExecutor

logger = logging.getLogger(__name__)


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


def _log_health(server_id: int, status: str, action: str = "none", details: str = ""):
    db = get_db()
    try:
        db.execute(
            """INSERT INTO health_log (server_id, status, action_taken, details)
               VALUES (?,?,?,?)""",
            (server_id, status, action, details),
        )
        db.execute(
            "UPDATE servers SET is_healthy=? WHERE id=?",
            (1 if status == "ok" else 0, server_id),
        )
        db.commit()
    finally:
        db.close()


def check_server(
    server: Server,
    jump: SSHExecutor | None = None,
    auto_heal: bool = True,
) -> tuple[bool, str]:
    """Check if xray is running on a server. Optionally auto-heal."""
    try:
        ssh = _make_ssh(server, jump=jump)
        with ssh:
            result = ssh.run("systemctl is-active xray")
            is_active = result.stdout.strip() == "active"

            if is_active:
                _log_health(server.id, "ok")
                return True, "xray active"

            if auto_heal:
                logger.warning("xray down on %s, attempting restart", server.host)
                restart = ssh.run("systemctl restart xray")
                if restart.ok:
                    check = ssh.run("systemctl is-active xray")
                    if check.stdout.strip() == "active":
                        _log_health(server.id, "ok", "restart", "Auto-restarted successfully")
                        return True, "Auto-restarted"

                _log_health(server.id, "xray_down", "restart", "Restart failed")
                return False, "xray down, restart failed"

            _log_health(server.id, "xray_down")
            return False, "xray not active"

    except Exception as exc:
        _log_health(server.id, "ssh_unreachable", "none", str(exc))
        return False, f"SSH unreachable: {exc}"


def check_all_servers(profile_id: int) -> dict[int, tuple[bool, str]]:
    """Check all servers for a profile."""
    from app.services.server_manager import get_entry_server, get_profile, list_servers

    profile = get_profile(profile_id)
    servers = list_servers(profile_id)
    results: dict[int, tuple[bool, str]] = {}

    entry_server = get_entry_server(profile_id, servers)
    if not profile or not entry_server:
        return results

    results[entry_server.id] = check_server(entry_server)
    if profile.install_mode != "cascade":
        return results

    if results[entry_server.id][0]:
        jump = _make_ssh(entry_server)
        jump.connect()
        try:
            for server in servers:
                if server.id != entry_server.id:
                    results[server.id] = check_server(server, jump=jump)
        finally:
            jump.close()
    else:
        for server in servers:
            if server.id != entry_server.id:
                results[server.id] = (False, "Cannot check: entry server is unreachable")

    return results


def get_consecutive_failures(server_id: int, limit: int = 3) -> int:
    """Count consecutive failures in health_log."""
    db = get_db()
    try:
        rows = db.execute(
            "SELECT status FROM health_log WHERE server_id=? ORDER BY id DESC LIMIT ?",
            (server_id, limit),
        ).fetchall()
        count = 0
        for row in rows:
            if row["status"] != "ok":
                count += 1
            else:
                break
        return count
    finally:
        db.close()
