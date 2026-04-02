"""API: Health checks."""

from fastapi import APIRouter

from app.database import get_db
from app.services.health_checker import check_all_servers, check_server
from app.services import server_manager as mgr

router = APIRouter(prefix="/api/health", tags=["health"])


@router.get("")
def health_check_all(profile_id: int):
    """Check all servers in profile."""
    results = check_all_servers(profile_id)
    return {
        str(sid): {"healthy": ok, "details": details}
        for sid, (ok, details) in results.items()
    }


@router.get("/{server_id}")
def health_check_one(server_id: int):
    """Check a single server."""
    server = mgr.get_server(server_id)
    if not server:
        return {"error": "Server not found"}
    ok, details = check_server(server)
    return {"healthy": ok, "details": details}


@router.get("/log")
def health_log(server_id: int, limit: int = 20):
    """Get recent health log entries for a server."""
    db = get_db()
    try:
        rows = db.execute(
            "SELECT * FROM health_log WHERE server_id=? ORDER BY id DESC LIMIT ?",
            (server_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        db.close()
