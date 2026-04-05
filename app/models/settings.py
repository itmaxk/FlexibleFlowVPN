"""Application settings models exposed via API."""

from pydantic import BaseModel


class TelegramSettings(BaseModel):
    bot_token: str = ""
    chat_id: str = ""


class TelegramContact(BaseModel):
    id: int
    name: str
    chat_id: str


class TelegramContactCreate(BaseModel):
    name: str
    chat_id: str
