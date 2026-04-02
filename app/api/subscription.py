"""API: Subscription URL for auto-updating client configs."""

from __future__ import annotations

import base64

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse

from app.database import get_db
from app.models.server import ServerTier
from app.services import server_manager as mgr
from app.services.vless_parser import build_vless_link

router = APIRouter(tags=["subscription"])


@router.get("/api/sub/{token}", response_class=PlainTextResponse)
def get_subscription(token: str):
    """Return VLESS link for a client by subscription token.

    v2rayNG/Streisand/Hiddify auto-update from this URL.
    """
    db = get_db()
    try:
        row = db.execute(
            "SELECT * FROM clients WHERE sub_token=? AND enabled=1",
            (token,),
        ).fetchone()
    finally:
        db.close()

    if not row:
        raise HTTPException(404, "Invalid subscription token")

    client = dict(row)
    profile_id = client["profile_id"]
    servers = mgr.list_servers(profile_id)

    s1 = next((s for s in servers if s.tier == ServerTier.RU), None)
    if not s1 or not s1.reality_pubkey:
        raise HTTPException(503, "Server not deployed")

    vless_link = build_vless_link(
        uuid=client["vless_uuid"],
        address=s1.domain or s1.host,
        port=s1.xray_port,
        sni=s1.reality_sni,
        pbk=s1.reality_pubkey,
        sid=s1.reality_short_id,
        fp=s1.reality_fp,
        fragment=client["name"],
    )

    # v2rayNG expects base64-encoded content
    encoded = base64.b64encode(vless_link.encode()).decode()
    return PlainTextResponse(
        content=encoded,
        headers={
            "Content-Disposition": "inline",
            "Subscription-Userinfo": f"upload=0; download=0",
            "Profile-Title": f"base64:{base64.b64encode(client['name'].encode()).decode()}",
        },
    )
