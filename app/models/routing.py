"""Routing rule models."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel


class RuleTarget(str, Enum):
    DIRECT = "direct"
    EU = "eu"
    US = "us"
    BLOCK = "block"


class RuleType(str, Enum):
    GEOIP = "geoip"
    GEOSITE = "geosite"
    DOMAIN = "domain"
    IP_CIDR = "ip_cidr"


class RuleCreate(BaseModel):
    profile_id: int
    name: str
    rule_type: RuleType
    value: str
    target: RuleTarget
    enabled: bool = True
    priority: int = 100
    preset_source: str = ""


class RuleUpdate(BaseModel):
    name: str | None = None
    rule_type: RuleType | None = None
    value: str | None = None
    target: RuleTarget | None = None
    enabled: bool | None = None
    priority: int | None = None


class RoutingRule(BaseModel):
    id: int
    profile_id: int
    name: str
    rule_type: RuleType
    value: str
    target: RuleTarget
    enabled: bool = True
    priority: int = 100
    preset_source: str = ""
