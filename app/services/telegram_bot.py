"""Telegram notifications via SSH through S1 (in case Telegram is blocked locally)."""

from __future__ import annotations

import base64
import logging
import shlex
from pathlib import PurePosixPath

from app.models.client import ClientConfig
from app.services import server_manager as mgr
from app.services.crypto import decrypt
from app.services.settings_manager import get_telegram_settings
from app.services.ssh_executor import SSHExecutor

logger = logging.getLogger(__name__)


def _build_ssh(profile_id: int) -> SSHExecutor | None:
    telegram_settings = get_telegram_settings()
    token = telegram_settings.bot_token
    chat_id = telegram_settings.chat_id
    if not token or not chat_id:
        return None

    servers = mgr.list_servers(profile_id)
    entry_server = mgr.get_entry_server(profile_id, servers)
    if not entry_server:
        logger.warning("No entry server to send Telegram notification")
        return None

    password = decrypt(entry_server.ssh_password_enc) if entry_server.ssh_password_enc else ""
    return SSHExecutor(
        host=entry_server.host,
        port=entry_server.ssh_port,
        user=entry_server.ssh_user,
        key_path=entry_server.ssh_key_path,
        password=password,
    )


def _shell_quote(value: str) -> str:
    return shlex.quote(value)


def _send_message_via_ssh(ssh: SSHExecutor, token: str, chat_id: str, message: str) -> bool:
    cmd = (
        f"curl -sf --max-time 15 "
        f"{_shell_quote(f'https://api.telegram.org/bot{token}/sendMessage')} "
        f"-d chat_id={_shell_quote(chat_id)} "
        f"-d text={_shell_quote(message)} "
        f"-d parse_mode=HTML"
    )
    result = ssh.run(cmd, timeout=20)
    if result.ok:
        return True
    logger.error("Telegram sendMessage failed: %s", result.stderr or result.stdout)
    return False


def _send_photo_via_ssh(
    ssh: SSHExecutor,
    token: str,
    chat_id: str,
    remote_path: str,
    caption: str,
) -> bool:
    cmd = (
        f"curl -sf --max-time 20 "
        f"{_shell_quote(f'https://api.telegram.org/bot{token}/sendPhoto')} "
        f"-F chat_id={_shell_quote(chat_id)} "
        f"-F photo=@{_shell_quote(remote_path)} "
        f"-F caption={_shell_quote(caption)} "
        f"-F parse_mode=HTML"
    )
    result = ssh.run(cmd, timeout=30)
    if result.ok:
        return True
    logger.error("Telegram sendPhoto failed: %s", result.stderr or result.stdout)
    return False


def send_notification(profile_id: int, message: str) -> bool:
    """Send a Telegram message through S1 server (via SSH curl).

    Returns True on success.
    """
    telegram_settings = get_telegram_settings()
    token = telegram_settings.bot_token
    chat_id = telegram_settings.chat_id
    if not token or not chat_id:
        return False

    ssh = _build_ssh(profile_id)
    if not ssh:
        return False

    try:
        with ssh:
            if _send_message_via_ssh(ssh, token, chat_id, message):
                logger.info("Telegram notification sent")
                return True
            return False
    except Exception as exc:
        logger.error("Telegram notification error: %s", exc)
        return False


def send_client_config(profile_id: int, client_config: ClientConfig, chat_id: str = "") -> bool:
    telegram_settings = get_telegram_settings()
    token = telegram_settings.bot_token
    chat_id = chat_id or telegram_settings.chat_id
    if not token or not chat_id:
        return False

    ssh = _build_ssh(profile_id)
    if not ssh:
        return False

    lines = [
        f"<b>{client_config.client_name}</b>",
        "",
        "<b>VLESS</b>",
        client_config.vless_link,
    ]
    if client_config.subscription_url:
        lines.extend([
            "",
            "<b>Subscription URL</b>",
            client_config.subscription_url,
        ])
    message = "\n".join(lines)

    remote_path = str(PurePosixPath("/tmp") / f"client_qr_{client_config.client_id}.png")
    qr_bytes = base64.b64decode(client_config.qr_code_base64) if client_config.qr_code_base64 else b""

    try:
        with ssh:
            if not _send_message_via_ssh(ssh, token, chat_id, message):
                return False
            if qr_bytes:
                ssh.upload_bytes(qr_bytes, remote_path)
                caption = f"QR code for {client_config.client_name}"
                if not _send_photo_via_ssh(ssh, token, chat_id, remote_path, caption):
                    return False
            return True
    except Exception as exc:
        logger.error("Telegram client config send error: %s", exc)
        return False
    finally:
        if qr_bytes:
            try:
                with ssh:
                    ssh.run(f"rm -f {_shell_quote(remote_path)}", timeout=10)
            except Exception:
                logger.debug("Failed to delete temporary QR file %s", remote_path)


def notify_deploy_complete(profile_id: int, status: str) -> None:
    icon = "&#9989;" if status == "success" else "&#10060;"
    send_notification(profile_id, f"{icon} Deploy {status}")


def notify_server_down(profile_id: int, server_name: str) -> None:
    send_notification(profile_id, f"&#9888; Server <b>{server_name}</b> is DOWN")
