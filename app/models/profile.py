"""Profile models — a named set of servers + rules + clients."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel


class InstallMode(str, Enum):
    CASCADE = "cascade"
    SINGLE = "single"


class ProfileCreate(BaseModel):
    name: str
    description: str = ""
    install_mode: InstallMode = InstallMode.CASCADE


class ProfileUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    is_active: bool | None = None
    install_mode: InstallMode | None = None


class Profile(BaseModel):
    id: int
    name: str
    description: str = ""
    install_mode: InstallMode = InstallMode.CASCADE
    is_active: bool = False
    created_at: str | None = None
    updated_at: str | None = None
