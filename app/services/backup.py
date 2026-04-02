"""Backup and restore database configuration."""

from __future__ import annotations

import json

from app.database import get_db

BACKUP_TABLES = [
    "profiles", "servers", "clients", "routing_rules",
    "stealth_settings", "settings",
]


def create_backup() -> dict:
    """Export all configuration tables as a dict."""
    db = get_db()
    try:
        data = {}
        for table in BACKUP_TABLES:
            rows = db.execute(f"SELECT * FROM {table}").fetchall()
            data[table] = [dict(r) for r in rows]
        return {"version": 1, "data": data}
    finally:
        db.close()


def restore_backup(backup: dict) -> None:
    """Restore configuration from a backup dict.

    Clears existing data and imports from backup.
    """
    if "data" not in backup:
        raise ValueError("Invalid backup format")

    db = get_db()
    try:
        for table in reversed(BACKUP_TABLES):
            db.execute(f"DELETE FROM {table}")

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
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
