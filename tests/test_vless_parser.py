"""Tests for VLESS link parser and generator."""

import pytest

from app.services.vless_parser import (
    VlessParseError,
    build_vless_link,
    parse_vless_link,
    validate_vless_link,
)


def test_parse_basic_link():
    link = "vless://uuid-123@1.2.3.4:443?security=reality&sni=google.com&pbk=pubkey1&sid=abcd&fp=chrome&flow=xtls-rprx-vision#MyServer"
    params = parse_vless_link(link)
    assert params.uuid == "uuid-123"
    assert params.address == "1.2.3.4"
    assert params.port == 443
    assert params.sni == "google.com"
    assert params.pbk == "pubkey1"
    assert params.sid == "abcd"
    assert params.fp == "chrome"
    assert params.flow == "xtls-rprx-vision"
    assert params.server_name == "MyServer"


def test_parse_default_values():
    link = "vless://test-uuid@example.com:8443?security=reality"
    params = parse_vless_link(link)
    assert params.port == 8443
    assert params.fp == "chrome"
    assert params.flow == "xtls-rprx-vision"
    assert params.sni == "example.com"


def test_parse_invalid_prefix():
    with pytest.raises(VlessParseError):
        parse_vless_link("https://example.com")


def test_parse_no_uuid():
    with pytest.raises(VlessParseError):
        parse_vless_link("vless://@host:443")


def test_validate_valid_link():
    link = "vless://uuid@1.2.3.4:443?security=reality&pbk=key&sid=ab"
    ok, err = validate_vless_link(link)
    assert ok
    assert err == ""


def test_validate_invalid_link():
    ok, err = validate_vless_link("not-a-vless-link")
    assert not ok
    assert "vless://" in err.lower()


def test_build_link():
    link = build_vless_link(
        uuid="my-uuid",
        address="1.2.3.4",
        port=443,
        sni="google.com",
        pbk="pubkey",
        sid="abcd",
        fragment="TestServer",
    )
    assert link.startswith("vless://my-uuid@1.2.3.4:443?")
    assert "sni=google.com" in link
    assert "pbk=pubkey" in link
    assert "#TestServer" in link


def test_roundtrip():
    link = build_vless_link(
        uuid="roundtrip-uuid",
        address="5.6.7.8",
        port=8443,
        sni="microsoft.com",
        pbk="pk123",
        sid="ef01",
        fp="firefox",
        fragment="Test",
    )
    params = parse_vless_link(link)
    assert params.uuid == "roundtrip-uuid"
    assert params.address == "5.6.7.8"
    assert params.port == 8443
    assert params.sni == "microsoft.com"
    assert params.pbk == "pk123"
    assert params.sid == "ef01"
    assert params.fp == "firefox"
