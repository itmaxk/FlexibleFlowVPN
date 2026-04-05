"""Server models — a VPN node in the cascade chain."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel


class ServerTier(str, Enum):
    RU = "ru"
    EU = "eu"
    US = "us"


class ServerCreate(BaseModel):
    profile_id: int
    name: str
    tier: ServerTier
    host: str
    domain: str = ""
    payment_url: str = ""
    ssh_port: int = 22
    ssh_user: str = "root"
    ssh_key_path: str = ""
    ssh_password: str = ""
    xray_port: int = 443
    xray_chain_port: int = 8443
    reality_sni: str = "google.com"
    reality_fp: str = "chrome"
    is_primary: bool = True
    fallback_order: int = 0
    warp_enabled: bool = False


class ServerUpdate(BaseModel):
    name: str | None = None
    host: str | None = None
    domain: str | None = None
    payment_url: str | None = None
    ssh_port: int | None = None
    ssh_user: str | None = None
    ssh_key_path: str | None = None
    ssh_password: str | None = None
    xray_port: int | None = None
    xray_chain_port: int | None = None
    reality_sni: str | None = None
    reality_fp: str | None = None
    is_primary: bool | None = None
    fallback_order: int | None = None
    warp_enabled: bool | None = None


class Server(BaseModel):
    id: int
    profile_id: int
    name: str
    tier: ServerTier
    host: str
    domain: str = ""
    payment_url: str = ""
    ssh_port: int = 22
    ssh_user: str = "root"
    ssh_key_path: str = ""
    ssh_password_enc: str = ""
    xray_port: int = 443
    xray_chain_port: int = 8443
    reality_pubkey: str = ""
    reality_privkey_enc: str = ""
    reality_short_id: str = ""
    reality_sni: str = "google.com"
    reality_fp: str = "chrome"
    is_primary: bool = True
    fallback_order: int = 0
    warp_enabled: bool = False
    deployed: bool = False
    last_deploy_at: str | None = None
    is_healthy: bool | None = None
