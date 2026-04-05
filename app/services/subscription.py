"""Subscription URL generation for auto-updating client configs."""

from __future__ import annotations

import base64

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
    entry_server = mgr.get_entry_server(client["profile_id"], servers)

    if not entry_server or not entry_server.reality_pubkey:
        return None

    vless_link = build_vless_link(
        uuid=client["vless_uuid"],
        address=entry_server.domain or entry_server.host,
        port=entry_server.xray_port,
        sni=entry_server.reality_sni,
        pbk=entry_server.reality_pubkey,
        sid=entry_server.reality_short_id,
        fp=entry_server.reality_fp,
        fragment=client["name"],
    )

    return base64.b64encode(vless_link.encode()).decode()
