"""Tests for xray config generation."""

from app.models.client import StealthSettings
from app.models.server import Server, ServerTier
from app.services.deployer import _derive_public_key_from_private, _parse_x25519_output
from app.services.xray_config import (
    generate_client_config,
    generate_s1_config,
    generate_s2_config,
    generate_s3_config,
    generate_single_server_config,
)


def _make_server(tier: str, **kwargs) -> Server:
    defaults = {
        "id": 1,
        "profile_id": 1,
        "name": f"Test {tier}",
        "tier": tier,
        "host": f"{tier}.example.com",
        "xray_port": 443,
        "xray_chain_port": 8443,
        "reality_pubkey": "test_pubkey",
        "reality_privkey_enc": "test_privkey",
        "reality_short_id": "abcd1234",
        "reality_sni": "google.com",
        "reality_fp": "chrome",
    }
    defaults.update(kwargs)
    return Server(**defaults)


def test_s3_config_basic():
    s3 = _make_server("us", id=3)
    config = generate_s3_config(s3, inter_uuid="inter-uuid-123")

    assert "inbounds" in config
    assert "outbounds" in config
    assert config["inbounds"][0]["tag"] == "us-in"
    assert config["inbounds"][0]["port"] == 443

    # Should have direct outbound
    tags = [o["tag"] for o in config["outbounds"]]
    assert "direct" in tags


def test_s2_config_with_s3():
    s2 = _make_server("eu", id=2)
    s3 = _make_server("us", id=3)
    config = generate_s2_config(s2, s3, inter_uuid="inter-uuid-123")

    assert len(config["inbounds"]) >= 2  # eu-in + us-chain-in + api
    tags = [ib["tag"] for ib in config["inbounds"]]
    assert "eu-in" in tags
    assert "us-chain-in" in tags

    out_tags = [o["tag"] for o in config["outbounds"]]
    assert "us-chain" in out_tags
    assert "direct" in out_tags


def test_s2_config_without_s3():
    s2 = _make_server("eu", id=2)
    config = generate_s2_config(s2, None, inter_uuid="inter-uuid-123")

    # Only eu-in + api-in
    tags = [ib["tag"] for ib in config["inbounds"]]
    assert "eu-in" in tags
    assert "us-chain-in" not in tags


def test_s1_config():
    s1 = _make_server("ru", id=1)
    s2 = _make_server("eu", id=2)
    config = generate_s1_config(
        s1, s2, [s2],
        client_uuids=["client-uuid-1", "client-uuid-2"],
        rules=[],
        has_us=True,
    )

    assert config["inbounds"][0]["tag"] == "vless-in"
    assert len(config["inbounds"][0]["settings"]["clients"]) == 2

    out_tags = [o["tag"] for o in config["outbounds"]]
    assert "eu-proxy" in out_tags
    assert "us-proxy" in out_tags
    assert "direct" in out_tags

    assert "routing" in config
    assert "stats" in config


def test_client_config_with_stealth():
    s1 = _make_server("ru", id=1)
    stealth = StealthSettings(
        profile_id=1,
        fragment_enabled=True,
        fragment_length="100-200",
        fragment_interval="10-20",
        mux_enabled=True,
        mux_concurrency=8,
        doh_enabled=True,
    )
    config = generate_client_config(s1, "client-uuid", stealth)

    out_tags = [o["tag"] for o in config["outbounds"]]
    assert "fragment" in out_tags
    assert "proxy" in out_tags

    proxy = next(o for o in config["outbounds"] if o["tag"] == "proxy")
    assert proxy["mux"]["enabled"] is True
    assert proxy["streamSettings"]["sockopt"]["dialerProxy"] == "fragment"
    assert "dns" in config


def test_client_config_no_stealth():
    s1 = _make_server("ru", id=1)
    config = generate_client_config(s1, "client-uuid", None)

    out_tags = [o["tag"] for o in config["outbounds"]]
    assert "fragment" not in out_tags
    assert "proxy" in out_tags


def test_single_server_config():
    server = _make_server("ru", id=1, warp_enabled=False)
    config = generate_single_server_config(server, ["client-1", "client-2"])

    assert config["inbounds"][0]["tag"] == "single-in"
    assert len(config["inbounds"][0]["settings"]["clients"]) == 2

    out_tags = [o["tag"] for o in config["outbounds"]]
    assert "direct" in out_tags
    assert "block" in out_tags

    rule = next(r for r in config["routing"]["rules"] if r.get("inboundTag") == ["single-in"])
    assert rule["outboundTag"] == "direct"


def test_parse_x25519_output_standard_labels():
    output = """
    Private key: private_key_value_123456
    Public key: public_key_value_654321
    """
    privkey, pubkey = _parse_x25519_output(output)
    assert privkey == "private_key_value_123456"
    assert pubkey == "public_key_value_654321"


def test_parse_x25519_output_without_colons():
    output = """
    Private key private_key_value_123456
    Public key public_key_value_654321
    """
    privkey, pubkey = _parse_x25519_output(output)
    assert privkey == "private_key_value_123456"
    assert pubkey == "public_key_value_654321"


def test_parse_x25519_output_bare_lines():
    output = """
    private_key_value_123456
    public_key_value_654321
    """
    privkey, pubkey = _parse_x25519_output(output)
    assert privkey == "private_key_value_123456"
    assert pubkey == "public_key_value_654321"


def test_parse_x25519_output_compact_labels_same_line():
    output = "PrivateKey: private_key_value_123456 PublicKey: public_key_value_654321"
    privkey, pubkey = _parse_x25519_output(output)
    assert privkey == "private_key_value_123456"
    assert pubkey == "public_key_value_654321"


def test_derive_public_key_from_private():
    privkey = "IOQW-Kf3fXSexEcLQQwLYC-k28a0hKAsVwRoyaZFRlk"
    pubkey = _derive_public_key_from_private(privkey)
    assert pubkey
    assert len(pubkey) >= 40
