"""API: Client CRUD, VLESS links, QR codes."""

from __future__ import annotations

import base64
import io

import qrcode
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from app.models.client import Client, ClientConfig, ClientCreate, ClientUpdate, StealthSettings
from app.models.server import ServerTier
from app.services import server_manager as mgr
from app.services.vless_parser import build_vless_link
from app.services.xray_config import generate_client_config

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

    s1 = next((s for s in servers if s.tier == ServerTier.RU), None)
    if not s1:
        raise HTTPException(400, "No RU server configured")
    if not s1.reality_pubkey:
        raise HTTPException(400, "RU server keys not generated (deploy first)")

    configs = []
    for client in clients:
        if not client.enabled:
            continue

        vless_link = build_vless_link(
            uuid=client.vless_uuid,
            address=s1.domain or s1.host,
            port=s1.xray_port,
            sni=s1.reality_sni,
            pbk=s1.reality_pubkey,
            sid=s1.reality_short_id,
            fp=s1.reality_fp,
            fragment=client.name,
        )

        qr_b64 = _generate_qr_base64(vless_link)

        xray_json = generate_client_config(s1, client.vless_uuid, stealth)

        sub_url = f"/api/sub/{client.sub_token}" if client.sub_token else ""

        configs.append(ClientConfig(
            client_name=client.name,
            vless_link=vless_link,
            subscription_url=sub_url,
            qr_code_base64=qr_b64,
            xray_client_json=xray_json,
        ))

    return configs


@router.get("/stealth", response_model=StealthSettings)
def get_stealth(profile_id: int):
    return mgr.get_stealth(profile_id)


@router.put("/stealth", response_model=StealthSettings)
def update_stealth(profile_id: int, data: dict):
    return mgr.update_stealth(profile_id, data)


def _generate_qr_base64(text: str) -> str:
    """Generate QR code as base64 PNG."""
    qr = qrcode.QRCode(version=1, box_size=6, border=2)
    qr.add_data(text)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()
