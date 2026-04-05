"""API for persistent application settings."""

from fastapi import APIRouter, HTTPException

from app.models.settings import TelegramContact, TelegramContactCreate, TelegramSettings
from app.services.settings_manager import (
    create_telegram_contact,
    delete_telegram_contact,
    get_telegram_settings,
    list_telegram_contacts,
    update_telegram_settings,
)
from app.services.telegram_bot import send_notification

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("/telegram", response_model=TelegramSettings)
def get_telegram():
    return get_telegram_settings()


@router.put("/telegram", response_model=TelegramSettings)
def update_telegram(data: TelegramSettings):
    return update_telegram_settings(data)


@router.post("/telegram/test")
def test_telegram(profile_id: int):
    settings = get_telegram_settings()
    if not settings.bot_token or not settings.chat_id:
        raise HTTPException(400, "Telegram bot token or chat ID is not configured")

    ok = send_notification(profile_id, "Test notification from Cascade VPN Manager")
    if not ok:
        raise HTTPException(400, "Failed to send Telegram test message")
    return {"ok": True}


@router.get("/telegram-contacts", response_model=list[TelegramContact])
def get_telegram_contacts():
    return list_telegram_contacts()


@router.post("/telegram-contacts", response_model=TelegramContact, status_code=201)
def add_telegram_contact(data: TelegramContactCreate):
    return create_telegram_contact(data)


@router.delete("/telegram-contacts/{contact_id}")
def remove_telegram_contact(contact_id: int):
    if not delete_telegram_contact(contact_id):
        raise HTTPException(404, "Contact not found")
    return {"ok": True}
