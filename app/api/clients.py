"""API: Client CRUD, VLESS links, QR codes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.config import settings
from app.models.client import Client, ClientConfig, ClientCreate, ClientUpdate, StealthSettings
from app.services import server_manager as mgr
from app.services.client_config import build_client_config
from app.services.settings_manager import get_telegram_settings
from app.services.telegram_bot import send_client_config

router = APIRouter(prefix="/api/clients", tags=["clients"])


@router.get("", response_model=list[Client])
def list_clients(profile_id: int):
    return mgr.list_clients(profile_id)


@router.post("", response_model=Client, status_code=201)
def create_client(data: ClientCreate):
    return mgr.create_client(data)


@router.delete("/{client_id}")
def delete_client(client_id: int):
    if not mgr.delete_client(client_id):
        raise HTTPException(404, "Client not found")
    return {"ok": True}


@router.put("/{client_id}", response_model=Client)
def update_client(client_id: int, data: ClientUpdate):
    client = mgr.update_client(client_id, data)
    if not client:
        raise HTTPException(404, "Client not found")
    return client


@router.put("/{client_id}/toggle")
def toggle_client(client_id: int, enabled: bool):
    mgr.toggle_client(client_id, enabled)
    return {"ok": True}


@router.get("/configs", response_model=list[ClientConfig])
def get_client_configs(profile_id: int):
    """Generate VLESS links and QR codes for all clients in profile."""
    clients = mgr.list_clients(profile_id)
    servers = mgr.list_servers(profile_id)
    stealth = mgr.get_stealth(profile_id)

    entry_server = mgr.get_entry_server(profile_id, servers)
    if not entry_server:
        raise HTTPException(400, "No entry server configured")
    if not entry_server.reality_pubkey:
        raise HTTPException(400, "Entry server keys not generated (deploy first)")

    if entry_server.domain:
        base_url = f"https://{entry_server.domain}".rstrip("/")
    else:
        base_url = settings.public_base_url.rstrip("/")

    configs = []
    for client in clients:
        if not client.enabled:
            continue

        configs.append(build_client_config(
            client=client,
            s1=entry_server,
            stealth=stealth,
            base_url=base_url,
        ))

    return configs


@router.post("/{client_id}/send-telegram")
def send_client_to_telegram(client_id: int):
    client = mgr.get_client(client_id)
    if not client:
        raise HTTPException(404, "Client not found")
    if not client.enabled:
        raise HTTPException(400, "Client is disabled")

    telegram_settings = get_telegram_settings()
    chat_id = client.telegram_chat_id or telegram_settings.chat_id
    if not telegram_settings.bot_token or not chat_id:
        raise HTTPException(400, "Telegram bot token or chat ID is not configured")

    profile_id = client.profile_id
    servers = mgr.list_servers(profile_id)
    stealth = mgr.get_stealth(profile_id)
    entry_server = mgr.get_entry_server(profile_id, servers)
    if not entry_server:
        raise HTTPException(400, "No entry server configured")
    if not entry_server.reality_pubkey:
        raise HTTPException(400, "Entry server keys not generated (deploy first)")

    if entry_server.domain:
        base_url = f"https://{entry_server.domain}".rstrip("/")
    else:
        base_url = settings.public_base_url.rstrip("/")

    client_config = build_client_config(
        client=client,
        s1=entry_server,
        stealth=stealth,
        base_url=base_url,
    )
    if not send_client_config(profile_id, client_config, chat_id=chat_id):
        raise HTTPException(400, "Failed to send client config to Telegram")
    return {"ok": True}


@router.get("/stealth", response_model=StealthSettings)
def get_stealth(profile_id: int):
    return mgr.get_stealth(profile_id)


@router.put("/stealth", response_model=StealthSettings)
def update_stealth(profile_id: int, data: dict):
    return mgr.update_stealth(profile_id, data)
