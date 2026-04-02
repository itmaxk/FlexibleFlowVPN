"""API: Backup and restore database."""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import JSONResponse

from app.database import get_db, init_db
from app.services.crypto import encrypt, decrypt

router = APIRouter(prefix="/api/backup", tags=["backup"])

BACKUP_TABLES = [
    "profiles", "servers", "clients", "routing_rules",
    "stealth_settings", "settings",
]


@router.get("")
def create_backup():
    """Export all configuration data as JSON."""
    db = get_db()
    try:
        data = {}
        for table in BACKUP_TABLES:
            rows = db.execute(f"SELECT * FROM {table}").fetchall()
            data[table] = [dict(r) for r in rows]
        return JSONResponse(content={"version": 1, "data": data})
    finally:
        db.close()


@router.post("/restore")
async def restore_backup(file: UploadFile):
    """Restore configuration from a backup JSON file."""
    content = await file.read()
    try:
        backup = json.loads(content)
    except json.JSONDecodeError:
        raise HTTPException(400, "Invalid JSON file")

    if "data" not in backup:
        raise HTTPException(400, "Invalid backup format")

    db = get_db()
    try:
        # Clear existing data (in reverse FK order)
        for table in reversed(BACKUP_TABLES):
            db.execute(f"DELETE FROM {table}")

        # Restore
        for table in BACKUP_TABLES:
            rows = backup["data"].get(table, [])
            for row in rows:
                cols = ", ".join(row.keys())
                placeholders = ", ".join("?" for _ in row)
                db.execute(
                    f"INSERT INTO {table} ({cols}) VALUES ({placeholders})",
                    list(row.values()),
                )

        db.commit()
        return {"ok": True, "message": "Backup restored successfully"}
    except Exception as exc:
        db.rollback()
        raise HTTPException(500, f"Restore failed: {exc}")
    finally:
        db.close()
