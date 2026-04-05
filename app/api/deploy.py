"""API: Deploy cascade."""

import logging

from fastapi import APIRouter, BackgroundTasks, HTTPException

from app.database import get_db
from app.models.client import ClientCreate
from app.models.profile import InstallMode
from app.models.server import ServerTier
from app.services.deployer import deploy_cascade, push_routing, get_routing_push_state
from app.services import server_manager as mgr

router = APIRouter(prefix="/api/deploy", tags=["deploy"])
logger = logging.getLogger(__name__)


@router.post("")
def start_deploy(profile_id: int, background_tasks: BackgroundTasks):
    """Launch full cascade deployment in background."""
    _validate_deploy_preconditions(profile_id)
    background_tasks.add_task(_run_deploy_safe, profile_id)
    return {"ok": True, "message": "Deployment started"}


@router.get("/status")
def deploy_status(profile_id: int):
    """Get the latest deploy log and steps for a profile."""
    db = get_db()
    try:
        log = db.execute(
            "SELECT * FROM deploy_log WHERE profile_id=? ORDER BY id DESC LIMIT 1",
            (profile_id,),
        ).fetchone()
        if not log:
            return {"deploy": None, "steps": []}

        steps = db.execute(
            """
            SELECT ds.*, s.name AS server_name, s.tier AS server_tier
            FROM deploy_steps ds
            LEFT JOIN servers s ON s.id = ds.server_id
            WHERE ds.deploy_log_id=?
            ORDER BY ds.id DESC
            """,
            (log["id"],),
        ).fetchall()

        return {
            "deploy": dict(log),
            "steps": [dict(s) for s in steps],
        }
    finally:
        db.close()


@router.get("/history")
def deploy_history(profile_id: int, limit: int = 10):
    """Get recent deploy logs."""
    db = get_db()
    try:
        rows = db.execute(
            "SELECT * FROM deploy_log WHERE profile_id=? ORDER BY id DESC LIMIT ?",
            (profile_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        db.close()


@router.post("/apply-routing")
def apply_routing(profile_id: int, background_tasks: BackgroundTasks):
    """Push regenerated xray configs to all servers without full reinstall."""
    profile = mgr.get_profile(profile_id)
    if not profile:
        raise HTTPException(404, "Profile not found")
    background_tasks.add_task(_run_push_routing_safe, profile_id)
    return {"ok": True, "message": "Применение правил запущено"}


@router.get("/routing-status")
def routing_status(profile_id: int):
    """Return the latest routing-push state for a profile."""
    return get_routing_push_state(profile_id)


def _run_push_routing_safe(profile_id: int) -> None:
    try:
        push_routing(profile_id)
    except Exception:
        logger.exception("push_routing failed for profile %s", profile_id)


def _validate_deploy_preconditions(profile_id: int) -> None:
    profile = mgr.get_profile(profile_id)
    if not profile:
        raise HTTPException(404, "Profile not found")

    servers = mgr.list_servers(profile_id)
    clients = mgr.list_clients(profile_id)

    if profile.install_mode == InstallMode.SINGLE:
        if len(servers) != 1:
            raise HTTPException(400, "Single mode requires exactly one server")
    else:
        if not any(s.tier == ServerTier.RU for s in servers):
            raise HTTPException(400, "No RU server configured")
        if not any(s.tier == ServerTier.EU for s in servers):
            raise HTTPException(400, "No EU server configured")

    if not clients:
        mgr.create_client(ClientCreate(profile_id=profile_id, name="Main"))
    elif not any(c.enabled for c in clients):
        raise HTTPException(400, "No enabled clients in profile. Add a client in the Clients tab first.")


def _run_deploy_safe(profile_id: int) -> None:
    try:
        deploy_cascade(profile_id)
    except Exception:
        logger.exception("Background deploy failed for profile %s", profile_id)
