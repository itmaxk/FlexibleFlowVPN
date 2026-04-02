"""Subscription URL generation for auto-updating client configs."""

from __future__ import annotations

import base64

from app.models.server import ServerTier
from app.services import server_manager as mgr
from app.services.vless_parser import build_vless_link


def generate_subscription_content(sub_token: str) -> str | None:
    """Generate base64-encoded VLESS link for a subscription token.

    Returns None if token is invalid or server not deployed.
    """
    from app.database import get_db

    db = get_db()
    try:
        row = db.execute(
            "SELECT * FROM clients WHERE sub_token=? AND enabled=1",
            (sub_token,),
        ).fetchone()
    finally:
        db.close()

    if not row:
        return None

    client = dict(row)
    servers = mgr.list_servers(client["profile_id"])
    s1 = next((s for s in servers if s.tier == ServerTier.RU), None)

    if not s1 or not s1.reality_pubkey:
        return None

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

    return base64.b64encode(vless_link.encode()).decode()
