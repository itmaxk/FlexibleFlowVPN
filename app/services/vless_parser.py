"""Parser and generator for VLESS share links.

Format: vless://uuid@host:port?params#fragment
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import parse_qs, quote, unquote, urlencode, urlparse


@dataclass
class VlessParams:
    """Parsed VLESS link parameters."""

    uuid: str = ""
    address: str = ""
    port: int = 443
    sni: str = ""
    pbk: str = ""
    sid: str = ""
    flow: str = "xtls-rprx-vision"
    fp: str = "chrome"
    security: str = "reality"
    server_name: str = ""
    raw_link: str = ""


class VlessParseError(ValueError):
    """Raised when a VLESS link cannot be parsed."""


def parse_vless_link(link: str) -> VlessParams:
    """Parse a VLESS share link into structured parameters."""
    link = link.strip()

    if not link.lower().startswith("vless://"):
        raise VlessParseError("Link must start with vless://")

    try:
        parsed = urlparse(link)
    except Exception as exc:
        raise VlessParseError(f"Invalid URL: {exc}") from exc

    uuid = unquote(parsed.username or "")
    if not uuid:
        raise VlessParseError("UUID not found in link")

    address = parsed.hostname or ""
    if not address:
        raise VlessParseError("Address (host) not found in link")

    port = parsed.port or 443

    qs = parse_qs(parsed.query, keep_blank_values=True)

    def _first(key: str, default: str = "") -> str:
        vals = qs.get(key, [])
        return vals[0] if vals else default

    fragment = unquote(parsed.fragment) if parsed.fragment else ""

    return VlessParams(
        uuid=uuid,
        address=address,
        port=port,
        sni=_first("sni", address),
        pbk=_first("pbk"),
        sid=_first("sid"),
        flow=_first("flow", "xtls-rprx-vision"),
        fp=_first("fp", "chrome"),
        security=_first("security", "reality"),
        server_name=fragment or address,
        raw_link=link,
    )


def build_vless_link(
    uuid: str,
    address: str,
    port: int = 443,
    sni: str = "",
    pbk: str = "",
    sid: str = "",
    flow: str = "xtls-rprx-vision",
    fp: str = "chrome",
    security: str = "reality",
    fragment: str = "",
) -> str:
    """Build a VLESS share link from parameters."""
    params = {
        "type": "tcp",
        "security": security,
        "sni": sni or address,
        "fp": fp,
        "pbk": pbk,
        "sid": sid,
        "flow": flow,
    }
    query = urlencode({k: v for k, v in params.items() if v})
    frag = quote(fragment, safe="") if fragment else ""
    link = f"vless://{uuid}@{address}:{port}?{query}"
    if frag:
        link += f"#{frag}"
    return link


def validate_vless_link(link: str) -> tuple[bool, str]:
    """Validate a VLESS link. Returns (is_valid, error_message)."""
    try:
        params = parse_vless_link(link)
    except VlessParseError as exc:
        return False, str(exc)

    if not params.uuid:
        return False, "UUID is empty"
    if not params.address:
        return False, "Address is empty"
    if not (1 <= params.port <= 65535):
        return False, f"Invalid port: {params.port}"

    return True, ""
