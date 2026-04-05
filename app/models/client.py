"""Client models — VPN users and their configs."""

from __future__ import annotations

from pydantic import BaseModel


class ClientCreate(BaseModel):
    profile_id: int
    name: str


class ClientUpdate(BaseModel):
    name: str | None = None
    enabled: bool | None = None
    telegram_chat_id: str | None = None


class Client(BaseModel):
    id: int
    profile_id: int
    name: str
    vless_uuid: str
    sub_token: str = ""
    enabled: bool = True
    telegram_chat_id: str = ""
    created_at: str | None = None


class ClientConfig(BaseModel):
    client_id: int
    client_name: str
    vless_link: str
    subscription_url: str = ""
    qr_code_base64: str = ""
    xray_client_json: dict = {}


class StealthSettings(BaseModel):
    profile_id: int
    fragment_enabled: bool = True
    fragment_length: str = "100-200"
    fragment_interval: str = "10-20"
    mux_enabled: bool = True
    mux_concurrency: int = 8
    doh_enabled: bool = True
    doh_provider: str = "https://dns.google/dns-query"
    padding_enabled: bool = True
    camouflage_template: str = "blog"
    sni_list: str = "google.com,microsoft.com,apple.com"
