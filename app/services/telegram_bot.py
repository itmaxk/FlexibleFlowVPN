"""Telegram notifications via SSH through S1 (in case Telegram is blocked locally)."""

from __future__ import annotations

import logging

from app.config import settings
from app.models.server import ServerTier
from app.services import server_manager as mgr
from app.services.crypto import decrypt
from app.services.ssh_executor import SSHExecutor

logger = logging.getLogger(__name__)


def send_notification(profile_id: int, message: str) -> bool:
    """Send a Telegram message through S1 server (via SSH curl).

    Returns True on success.
    """
    token = settings.telegram_bot_token
    chat_id = settings.telegram_chat_id
    if not token or not chat_id:
        return False

    servers = mgr.list_servers(profile_id)
    s1 = next((s for s in servers if s.tier == ServerTier.RU), None)
    if not s1:
        logger.warning("No RU server to send Telegram notification")
        return False

    password = decrypt(s1.ssh_password_enc) if s1.ssh_password_enc else ""
    ssh = SSHExecutor(
        host=s1.host,
        port=s1.ssh_port,
        user=s1.ssh_user,
        key_path=s1.ssh_key_path,
        password=password,
    )

    # Escape message for shell
    safe_msg = message.replace("'", "'\\''")
    cmd = (
        f"curl -sf --max-time 10 "
        f"'https://api.telegram.org/bot{token}/sendMessage' "
        f"-d chat_id='{chat_id}' "
        f"-d text='{safe_msg}' "
        f"-d parse_mode='HTML'"
    )

    try:
        with ssh:
            result = ssh.run(cmd, timeout=15)
            if result.ok:
                logger.info("Telegram notification sent")
                return True
            logger.error("Telegram send failed: %s", result.stderr)
            return False
    except Exception as exc:
        logger.error("Telegram notification error: %s", exc)
        return False


def notify_deploy_complete(profile_id: int, status: str) -> None:
    icon = "&#9989;" if status == "success" else "&#10060;"
    send_notification(profile_id, f"{icon} Deploy {status}")


def notify_server_down(profile_id: int, server_name: str) -> None:
    send_notification(profile_id, f"&#9888; Server <b>{server_name}</b> is DOWN")
