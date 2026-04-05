from __future__ import annotations

import base64

from app.models.client import ClientConfig
from app.models.settings import TelegramSettings
from app.services import telegram_bot


class _FakeResult:
    def __init__(self, ok: bool = True):
        self.exit_code = 0 if ok else 1
        self.stdout = ""
        self.stderr = ""

    @property
    def ok(self) -> bool:
        return self.exit_code == 0


class _FakeSSH:
    def __init__(self):
        self.commands: list[str] = []
        self.uploads: list[tuple[str, bytes]] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    def run(self, cmd: str, timeout: int = 120):
        self.commands.append(cmd)
        return _FakeResult(True)

    def upload_bytes(self, data: bytes, remote_path: str) -> None:
        self.uploads.append((remote_path, data))


def test_send_client_config_sends_message_and_qr(monkeypatch):
    fake_ssh = _FakeSSH()
    monkeypatch.setattr(
        telegram_bot,
        "get_telegram_settings",
        lambda: TelegramSettings(bot_token="bot-token", chat_id="chat-id"),
    )
    monkeypatch.setattr(telegram_bot, "_build_ssh", lambda profile_id: fake_ssh)

    config = ClientConfig(
        client_id=7,
        client_name="Alice",
        vless_link="vless://example",
        subscription_url="https://vpn.example/api/sub/token",
        qr_code_base64=base64.b64encode(b"png-bytes").decode(),
        xray_client_json={},
    )

    assert telegram_bot.send_client_config(3, config) is True
    assert fake_ssh.uploads == [("/tmp/client_qr_7.png", b"png-bytes")]
    assert len(fake_ssh.commands) == 3
    assert "sendMessage" in fake_ssh.commands[0]
    assert "vless://example" in fake_ssh.commands[0]
    assert "https://vpn.example/api/sub/token" in fake_ssh.commands[0]
    assert "sendPhoto" in fake_ssh.commands[1]
    assert "/tmp/client_qr_7.png" in fake_ssh.commands[1]
    assert "rm -f" in fake_ssh.commands[2]
