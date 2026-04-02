"""API: WebSocket monitoring and stats."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.models.server import ServerTier
from app.services import server_manager as mgr
from app.services.crypto import decrypt
from app.services.monitor import get_server_stats, get_system_info
from app.services.ssh_executor import SSHExecutor

router = APIRouter(tags=["monitor"])


@router.get("/api/monitor/stats")
def get_stats(profile_id: int):
    """Get current stats for all servers in profile (one-shot)."""
    servers = mgr.list_servers(profile_id)
    s1 = next((s for s in servers if s.tier == ServerTier.RU), None)
    if not s1:
        return {"error": "No RU server"}

    results = {}

    # S1 stats directly
    results[s1.id] = {
        "server": s1.name,
        "tier": s1.tier,
        "stats": get_server_stats(s1),
        "system": get_system_info(s1),
    }

    # Others via S1 tunnel
    password = decrypt(s1.ssh_password_enc) if s1.ssh_password_enc else ""
    jump = SSHExecutor(
        host=s1.host, port=s1.ssh_port, user=s1.ssh_user,
        key_path=s1.ssh_key_path, password=password,
    )
    try:
        jump.connect()
        for s in servers:
            if s.tier != ServerTier.RU:
                results[s.id] = {
                    "server": s.name,
                    "tier": s.tier,
                    "stats": get_server_stats(s, jump=jump),
                    "system": get_system_info(s, jump=jump),
                }
    except Exception as exc:
        for s in servers:
            if s.id not in results:
                results[s.id] = {"error": str(exc)}
    finally:
        jump.close()

    return results


@router.websocket("/api/ws/monitor")
async def ws_monitor(websocket: WebSocket, profile_id: int = 0):
    """WebSocket endpoint pushing stats every 10 seconds."""
    await websocket.accept()
    try:
        while True:
            if profile_id:
                stats = await asyncio.to_thread(get_stats, profile_id)
                await websocket.send_json(stats)
            else:
                await websocket.send_json({"error": "No profile_id"})
            await asyncio.sleep(10)
    except WebSocketDisconnect:
        pass
    except Exception:
        await websocket.close()
