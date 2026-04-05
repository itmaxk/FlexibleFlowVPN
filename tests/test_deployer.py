from __future__ import annotations

from app.models.client import Client, StealthSettings
from app.models.server import Server
from app.services import deployer


def test_send_clients_to_telegram_after_deploy_sends_enabled_clients(monkeypatch):
    entry_server = Server(
        id=1,
        profile_id=9,
        name="RU Server",
        tier="ru",
        host="1.2.3.4",
        domain="vpn.example.com",
        reality_pubkey="pubkey",
    )
    clients = [
        Client(id=10, profile_id=9, name="Alice", vless_uuid="uuid-a", sub_token="sub-a", enabled=True),
        Client(id=11, profile_id=9, name="Bob", vless_uuid="uuid-b", sub_token="sub-b", enabled=False),
        Client(id=12, profile_id=9, name="Carol", vless_uuid="uuid-c", sub_token="sub-c", enabled=True),
    ]
    stealth = StealthSettings(profile_id=9)

    built_for: list[str] = []
    sent_for: list[str] = []
    step_messages: list[tuple[str, str, str]] = []

    monkeypatch.setattr(deployer.mgr, "list_servers", lambda profile_id: [entry_server])
    monkeypatch.setattr(deployer.mgr, "get_entry_server", lambda profile_id, servers=None: entry_server)
    monkeypatch.setattr(
        deployer,
        "build_client_config",
        lambda client, s1, stealth=None, base_url="": built_for.append(client.name) or {"name": client.name},
    )
    monkeypatch.setattr(
        deployer,
        "send_client_config",
        lambda profile_id, client_config: sent_for.append(client_config["name"]) or True,
    )
    monkeypatch.setattr(
        deployer,
        "_log_step",
        lambda deploy_id, server_id, step, status, msg="": step_messages.append((step, status, msg)),
    )

    deployer._send_clients_to_telegram_after_deploy(9, 77, clients, stealth)

    assert built_for == ["Alice", "Carol"]
    assert sent_for == ["Alice", "Carol"]
    assert step_messages[0][0] == "send_clients_to_telegram"
    assert step_messages[-1] == ("send_clients_to_telegram", "success", "Sent 2 client configs to Telegram")
