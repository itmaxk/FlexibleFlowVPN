"""Persistent application settings stored in the SQLite settings table."""

from __future__ import annotations

from app.config import settings as env_settings
from app.database import get_db
from app.models.settings import TelegramContact, TelegramContactCreate, TelegramSettings


def get_setting(key: str, default: str = "") -> str:
    db = get_db()
    try:
        row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default
    finally:
        db.close()


def set_setting(key: str, value: str) -> None:
    db = get_db()
    try:
        db.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        db.commit()
    finally:
        db.close()


def get_telegram_settings() -> TelegramSettings:
    return TelegramSettings(
        bot_token=get_setting("telegram_bot_token", env_settings.telegram_bot_token),
        chat_id=get_setting("telegram_chat_id", env_settings.telegram_chat_id),
    )


def update_telegram_settings(data: TelegramSettings) -> TelegramSettings:
    set_setting("telegram_bot_token", data.bot_token.strip())
    set_setting("telegram_chat_id", data.chat_id.strip())
    return get_telegram_settings()


def list_telegram_contacts() -> list[TelegramContact]:
    db = get_db()
    try:
        rows = db.execute("SELECT * FROM telegram_contacts ORDER BY id").fetchall()
        return [TelegramContact(id=r["id"], name=r["name"], chat_id=r["chat_id"]) for r in rows]
    finally:
        db.close()


def create_telegram_contact(data: TelegramContactCreate) -> TelegramContact:
    db = get_db()
    try:
        cur = db.execute(
            "INSERT INTO telegram_contacts (name, chat_id) VALUES (?, ?)",
            (data.name.strip(), data.chat_id.strip()),
        )
        db.commit()
        row = db.execute("SELECT * FROM telegram_contacts WHERE id=?", (cur.lastrowid,)).fetchone()
        return TelegramContact(id=row["id"], name=row["name"], chat_id=row["chat_id"])
    finally:
        db.close()


def delete_telegram_contact(contact_id: int) -> bool:
    db = get_db()
    try:
        cur = db.execute("DELETE FROM telegram_contacts WHERE id=?", (contact_id,))
        db.commit()
        return cur.rowcount > 0
    finally:
        db.close()
