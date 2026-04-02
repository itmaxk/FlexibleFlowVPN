"""API: Deploy cascade."""

from fastapi import APIRouter, BackgroundTasks, HTTPException

from app.database import get_db
from app.services.deployer import deploy_cascade

router = APIRouter(prefix="/api/deploy", tags=["deploy"])


@router.post("")
def start_deploy(profile_id: int, background_tasks: BackgroundTasks):
    """Launch full cascade deployment in background."""
    background_tasks.add_task(deploy_cascade, profile_id)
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
            "SELECT * FROM deploy_steps WHERE deploy_log_id=? ORDER BY id",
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
