"""Deployment orchestrator — installs xray cascade on all servers via SSH."""

from __future__ import annotations

import json
import logging
import secrets
import uuid
from datetime import datetime, timezone

from app.database import get_db
from app.models.server import Server, ServerTier
from app.services import server_manager as mgr
from app.services.cert_manager import issue_cert
from app.services.crypto import decrypt, encrypt
from app.services.domain_checker import check_domain_dns_via_ssh
from app.services.nginx_config import deploy_camouflage
from app.services.ssh_executor import SSHExecutor
from app.services.warp_manager import install_warp, setup_warp_socks
from app.services.xray_config import (
    generate_s1_config,
    generate_s2_config,
    generate_s3_config,
)

logger = logging.getLogger(__name__)

XRAY_CONFIG_PATH = "/usr/local/etc/xray/config.json"
XRAY_BINARY = "/usr/local/bin/xray"
XRAY_INSTALL_SCRIPT = (
    'bash -c "$(curl -fsSL https://github.com/XTLS/Xray-install/raw/main/install-release.sh)" '
    '@ install'
)
SYSTEMD_UNIT = """[Unit]
Description=Xray Service
After=network.target

[Service]
Type=simple
ExecStart=/usr/local/bin/xray run -config /usr/local/etc/xray/config.json
Restart=on-failure
RestartSec=5
LimitNOFILE=65535

[Install]
WantedBy=multi-user.target
"""


class DeployError(Exception):
    pass


# ── Step logging ─────────────────────────────────────────────────────────

def _log_step(deploy_id: int, server_id: int | None, step: str, status: str, msg: str = ""):
    db = get_db()
    try:
        now = datetime.now(timezone.utc).isoformat()
        db.execute(
            """INSERT INTO deploy_steps
               (deploy_log_id, server_id, step_name, status, message, started_at, finished_at)
               VALUES (?,?,?,?,?,?,?)""",
            (deploy_id, server_id, step, status, msg, now, now),
        )
        db.commit()
    finally:
        db.close()


def _start_deploy(profile_id: int) -> int:
    db = get_db()
    try:
        cur = db.execute(
            "INSERT INTO deploy_log (profile_id, status) VALUES (?, 'running')",
            (profile_id,),
        )
        db.commit()
        return cur.lastrowid
    finally:
        db.close()


def _finish_deploy(deploy_id: int, status: str, details: str = ""):
    db = get_db()
    try:
        db.execute(
            "UPDATE deploy_log SET finished_at=datetime('now'), status=?, details=? WHERE id=?",
            (status, details, deploy_id),
        )
        db.commit()
    finally:
        db.close()


# ── SSH helpers ──────────────────────────────────────────────────────────

def _make_ssh(server: Server, jump: SSHExecutor | None = None) -> SSHExecutor:
    password = decrypt(server.ssh_password_enc) if server.ssh_password_enc else ""
    return SSHExecutor(
        host=server.host,
        port=server.ssh_port,
        user=server.ssh_user,
        key_path=server.ssh_key_path,
        password=password,
        jump=jump,
    )


def _install_xray(ssh: SSHExecutor, deploy_id: int, server: Server) -> None:
    """Install xray-core if not present."""
    if ssh.file_exists(XRAY_BINARY):
        _log_step(deploy_id, server.id, "install_xray", "success", "Already installed")
        return

    _log_step(deploy_id, server.id, "install_xray", "running")
    result = ssh.run(XRAY_INSTALL_SCRIPT, timeout=300)
    if not result.ok:
        _log_step(deploy_id, server.id, "install_xray", "error", result.stderr)
        raise DeployError(f"xray install failed on {server.host}: {result.stderr}")

    # Ensure systemd unit
    ssh.upload_text(SYSTEMD_UNIT, "/etc/systemd/system/xray.service")
    ssh.run("systemctl daemon-reload && systemctl enable xray")
    _log_step(deploy_id, server.id, "install_xray", "success")


def _generate_keys(ssh: SSHExecutor, deploy_id: int, server: Server) -> tuple[str, str, str]:
    """Generate x25519 keypair and short_id on the server."""
    _log_step(deploy_id, server.id, "generate_keys", "running")

    result = ssh.run_checked(f"{XRAY_BINARY} x25519")
    lines = result.strip().split("\n")

    privkey = ""
    pubkey = ""
    for line in lines:
        if "Private" in line:
            privkey = line.split(":")[-1].strip()
        elif "Public" in line:
            pubkey = line.split(":")[-1].strip()

    if not privkey or not pubkey:
        _log_step(deploy_id, server.id, "generate_keys", "error", "Failed to parse keys")
        raise DeployError(f"Key generation failed on {server.host}")

    short_id = secrets.token_hex(4)
    privkey_enc = encrypt(privkey)
    mgr.update_server_keys(server.id, pubkey, privkey_enc, short_id)

    # Update local server object
    server.reality_pubkey = pubkey
    server.reality_privkey_enc = privkey_enc
    server.reality_short_id = short_id

    _log_step(deploy_id, server.id, "generate_keys", "success")
    return pubkey, privkey, short_id


def _deploy_config(
    ssh: SSHExecutor,
    deploy_id: int,
    server: Server,
    config: dict,
) -> None:
    """Upload xray config and restart service."""
    _log_step(deploy_id, server.id, "deploy_config", "running")

    ssh.mkdir("/usr/local/etc/xray")
    config_json = json.dumps(config, indent=2, ensure_ascii=False)
    ssh.upload_text(config_json, XRAY_CONFIG_PATH)

    result = ssh.run("systemctl restart xray")
    if not result.ok:
        _log_step(deploy_id, server.id, "deploy_config", "error", result.stderr)
        raise DeployError(f"xray restart failed on {server.host}: {result.stderr}")

    # Verify running
    check = ssh.run("systemctl is-active xray")
    if check.stdout.strip() != "active":
        _log_step(deploy_id, server.id, "deploy_config", "error", "xray not active after restart")
        raise DeployError(f"xray not active on {server.host}")

    mgr.mark_deployed(server.id)
    _log_step(deploy_id, server.id, "deploy_config", "success")


def _deploy_domain_and_certs(
    ssh: SSHExecutor,
    deploy_id: int,
    server: Server,
    stealth,
) -> None:
    """Check DNS, issue cert, deploy camouflage if domain is set."""
    if not server.domain:
        return

    # DNS check
    _log_step(deploy_id, server.id, "check_dns", "running")
    ok, msg = check_domain_dns_via_ssh(ssh, server.domain, server.host)
    if not ok:
        _log_step(deploy_id, server.id, "check_dns", "error", msg)
        raise DeployError(msg)
    _log_step(deploy_id, server.id, "check_dns", "success", msg)

    # Certificate
    _log_step(deploy_id, server.id, "issue_cert", "running")
    ok, msg = issue_cert(ssh, server.domain)
    if not ok:
        _log_step(deploy_id, server.id, "issue_cert", "error", msg)
        raise DeployError(msg)
    _log_step(deploy_id, server.id, "issue_cert", "success", msg)

    # Camouflage
    _log_step(deploy_id, server.id, "deploy_camouflage", "running")
    template = stealth.camouflage_template if stealth else "blog"
    ok, msg = deploy_camouflage(ssh, template, server.domain, server.xray_port)
    if not ok:
        _log_step(deploy_id, server.id, "deploy_camouflage", "error", msg)
        raise DeployError(msg)
    _log_step(deploy_id, server.id, "deploy_camouflage", "success", msg)


def _deploy_warp(ssh: SSHExecutor, deploy_id: int, server: Server) -> None:
    """Install and configure WARP if enabled."""
    if not server.warp_enabled:
        return

    _log_step(deploy_id, server.id, "install_warp", "running")
    ok, msg = install_warp(ssh)
    if not ok:
        _log_step(deploy_id, server.id, "install_warp", "error", msg)
        raise DeployError(msg)

    ok, msg = setup_warp_socks(ssh)
    if not ok:
        _log_step(deploy_id, server.id, "install_warp", "error", msg)
        raise DeployError(msg)
    _log_step(deploy_id, server.id, "install_warp", "success", msg)


# ── Main deploy ──────────────────────────────────────────────────────────

def deploy_cascade(profile_id: int) -> int:
    """Deploy the full cascade for a profile. Returns deploy_log id.

    Order:
    1. S1 (RU) — direct SSH
    2. S3 (US) — via SSH tunnel through S1
    3. S2 (EU) — via SSH tunnel through S1 (needs S3 keys)
    4. Update S1 config — now has S2 keys in outbounds
    """
    deploy_id = _start_deploy(profile_id)

    try:
        servers = mgr.list_servers(profile_id)
        clients = mgr.list_clients(profile_id)
        rules = mgr.list_rules(profile_id)
        stealth = mgr.get_stealth(profile_id)

        s1_list = [s for s in servers if s.tier == ServerTier.RU]
        s2_list = [s for s in servers if s.tier == ServerTier.EU]
        s3_list = [s for s in servers if s.tier == ServerTier.US]

        if not s1_list:
            raise DeployError("No RU server configured")
        if not s2_list:
            raise DeployError("No EU server configured")

        s1 = s1_list[0]
        s2_primary = next((s for s in s2_list if s.is_primary), s2_list[0])
        s3_primary = next((s for s in s3_list if s.is_primary), s3_list[0]) if s3_list else None

        # Inter-server UUID (shared between servers)
        inter_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"cascade-{profile_id}"))
        client_uuids = [c.vless_uuid for c in clients if c.enabled]
        if not client_uuids:
            raise DeployError("No enabled clients in profile")

        # ── Step 1: Deploy S1 (direct SSH) ───────────────────────────
        ssh_s1 = _make_ssh(s1)
        with ssh_s1:
            _install_xray(ssh_s1, deploy_id, s1)
            _generate_keys(ssh_s1, deploy_id, s1)
            _deploy_domain_and_certs(ssh_s1, deploy_id, s1, stealth)
            _deploy_warp(ssh_s1, deploy_id, s1)

        # ── Step 2: Deploy S3 (US) via S1 ────────────────────────────
        if s3_primary:
            ssh_s1_jump = _make_ssh(s1)
            ssh_s1_jump.connect()
            try:
                ssh_s3 = _make_ssh(s3_primary, jump=ssh_s1_jump)
                with ssh_s3:
                    _install_xray(ssh_s3, deploy_id, s3_primary)
                    _generate_keys(ssh_s3, deploy_id, s3_primary)
                    _deploy_domain_and_certs(ssh_s3, deploy_id, s3_primary, stealth)
                    _deploy_warp(ssh_s3, deploy_id, s3_primary)

                    # Reload server with updated keys
                    s3_primary = mgr.get_server(s3_primary.id)
                    s3_config = generate_s3_config(
                        s3_primary,
                        inter_uuid,
                        stealth,
                    )
                    # Decrypt private key for config
                    s3_config_decrypted = _inject_privkey(s3_config, s3_primary)
                    _deploy_config(ssh_s3, deploy_id, s3_primary, s3_config_decrypted)
            finally:
                ssh_s1_jump.close()

        # ── Step 3: Deploy S2 (EU) via S1 ────────────────────────────
        ssh_s1_jump = _make_ssh(s1)
        ssh_s1_jump.connect()
        try:
            for s2 in s2_list:
                ssh_s2 = _make_ssh(s2, jump=ssh_s1_jump)
                with ssh_s2:
                    _install_xray(ssh_s2, deploy_id, s2)
                    _generate_keys(ssh_s2, deploy_id, s2)
                    _deploy_domain_and_certs(ssh_s2, deploy_id, s2, stealth)
                    _deploy_warp(ssh_s2, deploy_id, s2)

                    # Reload with updated keys
                    s2 = mgr.get_server(s2.id)
                    s3_fresh = mgr.get_server(s3_primary.id) if s3_primary else None
                    s2_config = generate_s2_config(s2, s3_fresh, inter_uuid, stealth)
                    s2_config_decrypted = _inject_privkey(s2_config, s2)
                    _deploy_config(ssh_s2, deploy_id, s2, s2_config_decrypted)
        finally:
            ssh_s1_jump.close()

        # ── Step 4: Update S1 config with S2/S3 keys ────────────────
        # Reload all servers from DB (keys updated)
        s1 = mgr.get_server(s1.id)
        s2_list_fresh = [mgr.get_server(s.id) for s in s2_list]
        s2_primary_fresh = next(
            (s for s in s2_list_fresh if s.is_primary), s2_list_fresh[0]
        )

        s1_config = generate_s1_config(
            s1, s2_primary_fresh, s2_list_fresh, client_uuids,
            rules, stealth, has_us=bool(s3_primary),
        )
        s1_config_decrypted = _inject_privkey(s1_config, s1)

        ssh_s1 = _make_ssh(s1)
        with ssh_s1:
            _deploy_config(ssh_s1, deploy_id, s1, s1_config_decrypted)

        _finish_deploy(deploy_id, "success")
        return deploy_id

    except Exception as exc:
        logger.exception("Deploy failed")
        _finish_deploy(deploy_id, "error", str(exc))
        raise


def _inject_privkey(config: dict, server: Server) -> dict:
    """Replace encrypted private key in config with decrypted value."""
    privkey = decrypt(server.reality_privkey_enc)
    for inbound in config.get("inbounds", []):
        rs = inbound.get("streamSettings", {}).get("realitySettings", {})
        if "privateKey" in rs:
            rs["privateKey"] = privkey
    return config
