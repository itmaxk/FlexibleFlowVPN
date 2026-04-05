"""Generate client VLESS links and QR codes."""

from __future__ import annotations

import base64
import io

import qrcode

from app.models.client import Client, ClientConfig, StealthSettings
from app.models.server import Server
from app.services.vless_parser import build_vless_link
from app.services.xray_config import generate_client_config


def build_client_config(
    client: Client,
    s1: Server,
    stealth: StealthSettings | None = None,
    base_url: str = "",
) -> ClientConfig:
    """Build a complete client config with VLESS link, QR, and xray JSON."""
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

    qr_b64 = _generate_qr(vless_link)
    xray_json = generate_client_config(s1, client.vless_uuid, stealth)
    sub_url = f"{base_url}/api/sub/{client.sub_token}" if client.sub_token else ""

    return ClientConfig(
        client_id=client.id,
        client_name=client.name,
        vless_link=vless_link,
        subscription_url=sub_url,
        qr_code_base64=qr_b64,
        xray_client_json=xray_json,
    )


def _generate_qr(text: str) -> str:
    qr = qrcode.QRCode(version=1, box_size=6, border=2)
    qr.add_data(text)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()
