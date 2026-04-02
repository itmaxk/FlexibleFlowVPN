"""Profile models — a named set of servers + rules + clients."""

from __future__ import annotations

from pydantic import BaseModel


class ProfileCreate(BaseModel):
    name: str
    description: str = ""


class ProfileUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    is_active: bool | None = None


class Profile(BaseModel):
    id: int
    name: str
    description: str = ""
    is_active: bool = False
    created_at: str | None = None
    updated_at: str | None = None
