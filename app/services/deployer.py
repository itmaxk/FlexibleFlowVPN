"""Deployment orchestrator — installs xray cascade on all servers via SSH."""

from __future__ import annotations

import json
import logging
import re
import secrets
import shlex
import uuid
from base64 import urlsafe_b64decode, urlsafe_b64encode
from datetime import datetime, timezone

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import x25519

from app.config import settings
from app.database import get_db
from app.models.profile import InstallMode
from app.models.server import Server, ServerTier
from app.services import server_manager as mgr
from app.services.cert_manager import issue_cert
from app.services.client_config import build_client_config
from app.services.crypto import decrypt, encrypt
from app.services.domain_checker import check_domain_dns_via_ssh
from app.services.nginx_config import deploy_camouflage
from app.services.ssh_executor import SSHExecutor
from app.services.telegram_bot import send_client_config
from app.services.warp_manager import install_warp, setup_warp_socks
from app.services.xray_config import (
    generate_single_server_config,
    generate_s1_config,
    generate_s2_config,
    generate_s3_config,
)

logger = logging.getLogger(__name__)

KEY_VALUE_RE = re.compile(
    r"(?i)\b(private|public)(?:\s*key)?\b\s*[:=]?\s*([A-Za-z0-9+/=_-]{16,})"
)
BARE_KEY_RE = re.compile(r"^[A-Za-z0-9+/=_-]{16,}$")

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


def _port_occupants(ssh: SSHExecutor, port: int) -> str:
    result = ssh.run(f"ss -ltnp '( sport = :{port} )' 2>/dev/null || true", timeout=15)
    raw = (result.stdout or result.stderr or "").strip()
    if not raw:
        return ""

    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    if not lines:
        return ""

    # `ss` may return only the table header even when the port is already free.
    if len(lines) == 1 and "local address:port" in lines[0].lower():
        return ""

    if len(lines) == 2 and "local address:port" in lines[0].lower() and "users:(" not in lines[1].lower():
        return ""

    return "\n".join(lines)


def _wait_for_port_release(ssh: SSHExecutor, port: int, attempts: int = 10, delay_seconds: int = 1) -> str:
    last = ""
    for _ in range(attempts):
        last = _port_occupants(ssh, port)
        if not last:
            return ""
        ssh.run(f"sleep {delay_seconds}", timeout=delay_seconds + 2)
    return last


def _cleanup_existing_xray(
    ssh: SSHExecutor,
    deploy_id: int,
    server: Server,
) -> None:
    _log_step(
        deploy_id,
        server.id,
        "cleanup_old_xray",
        "running",
        "Stopping previous xray service and removing stale overrides",
    )
    ssh.run("systemctl disable --now xray 2>/dev/null || true", timeout=30)
    ssh.run("pkill -9 -x xray 2>/dev/null || true", timeout=10)
    ssh.run("rm -f /etc/systemd/system/xray.service.d/10-donot_touch_single_conf.conf", timeout=10)
    ssh.run("systemctl daemon-reload", timeout=20)
    _log_step(
        deploy_id,
        server.id,
        "cleanup_old_xray",
        "success",
        "Previous xray runtime cleaned",
    )


def _stop_conflicting_services(
    ssh: SSHExecutor,
    deploy_id: int,
    server: Server,
    port: int,
) -> bool:
    occupants = _port_occupants(ssh, port)
    if not occupants:
        return True

    lowered = occupants.lower()
    if '"xray"' in lowered or "(\"xray\"" in lowered:
        _log_step(
            deploy_id,
            server.id,
            "free_xray_port",
            "success",
            f"Port {port} is currently occupied by xray itself; continuing with controlled restart.",
        )
        return True

    service_candidates = []
    if "nginx" in lowered:
        service_candidates.append("nginx")
    if "apache2" in lowered:
        service_candidates.append("apache2")
    if "httpd" in lowered:
        service_candidates.append("httpd")
    if "caddy" in lowered:
        service_candidates.append("caddy")
    if "haproxy" in lowered:
        service_candidates.append("haproxy")

    if not service_candidates:
        _log_step(
            deploy_id,
            server.id,
            "free_xray_port",
            "error",
            f"Port {port} is occupied by an unknown process:\n{occupants}"[:4000],
        )
        return False

    summary = ", ".join(service_candidates)
    _log_step(
        deploy_id,
        server.id,
        "free_xray_port",
        "running",
        f"Port {port} occupied, stopping: {summary}",
    )
    for service in service_candidates:
        ssh.run(f"systemctl stop {service} 2>/dev/null || true", timeout=20)
        if service == "nginx":
            ssh.run("pkill -x nginx 2>/dev/null || true", timeout=10)

    remaining = _wait_for_port_release(ssh, port)
    if remaining:
        _log_step(
            deploy_id,
            server.id,
            "free_xray_port",
            "error",
            f"Port {port} is still occupied:\n{remaining}"[:4000],
        )
        return False

    _log_step(
        deploy_id,
        server.id,
        "free_xray_port",
        "success",
        f"Port {port} released from: {summary}",
    )
    return True


def _restart_support_services_after_xray(ssh: SSHExecutor) -> None:
    # nginx is used for camouflage and can safely run alongside xray on 8080.
    ssh.run("systemctl is-enabled nginx >/dev/null 2>&1 && systemctl start nginx 2>/dev/null || true", timeout=20)


def _send_clients_to_telegram_after_deploy(
    profile_id: int,
    deploy_id: int,
    clients,
    stealth,
) -> None:
    enabled_clients = [client for client in clients if client.enabled]
    if not enabled_clients:
        return

    servers = mgr.list_servers(profile_id)
    entry_server = mgr.get_entry_server(profile_id, servers)
    if not entry_server:
        _log_step(deploy_id, None, "send_clients_to_telegram", "error", "No entry server configured")
        return
    if not entry_server.reality_pubkey:
        _log_step(
            deploy_id,
            entry_server.id,
            "send_clients_to_telegram",
            "error",
            "Entry server keys are missing after deploy",
        )
        return

    if entry_server.domain:
        base_url = f"https://{entry_server.domain}".rstrip("/")
    else:
        base_url = settings.public_base_url.rstrip("/")

    _log_step(
        deploy_id,
        entry_server.id,
        "send_clients_to_telegram",
        "running",
        f"Sending {len(enabled_clients)} client configs to Telegram",
    )

    sent = 0
    failed: list[str] = []
    for client in enabled_clients:
        client_config = build_client_config(
            client=client,
            s1=entry_server,
            stealth=stealth,
            base_url=base_url,
        )
        if send_client_config(profile_id, client_config):
            sent += 1
        else:
            failed.append(client.name)

    if failed:
        _log_step(
            deploy_id,
            entry_server.id,
            "send_clients_to_telegram",
            "error",
            f"Sent {sent}/{len(enabled_clients)}. Failed: {', '.join(failed)}",
        )
        return

    _log_step(
        deploy_id,
        entry_server.id,
        "send_clients_to_telegram",
        "success",
        f"Sent {sent} client configs to Telegram",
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
    privkey, pubkey = _parse_x25519_output(result)
    if privkey and not pubkey:
        derived = ssh.run(f"{XRAY_BINARY} x25519 -i {shlex.quote(privkey)}")
        if derived.ok:
            _, pubkey = _parse_x25519_output(derived.stdout or derived.stderr)
    if privkey and not pubkey:
        pubkey = _derive_public_key_from_private(privkey)

    if not privkey or not pubkey:
        raw_output = " ".join(result.strip().split())
        preview = raw_output[:300] if raw_output else "<empty output>"
        _log_step(
            deploy_id,
            server.id,
            "generate_keys",
            "error",
            f"Failed to parse keys. Output: {preview}",
        )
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


def _parse_x25519_output(output: str) -> tuple[str, str]:
    """Parse xray x25519 output across multiple xray versions/formats."""
    privkey = ""
    pubkey = ""

    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        for match in KEY_VALUE_RE.finditer(line):
            label = match.group(1).lower()
            value = match.group(2).strip()
            if label == "private":
                privkey = value
            elif label == "public":
                pubkey = value

    if privkey and pubkey:
        return privkey, pubkey

    bare_keys: list[str] = []
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if BARE_KEY_RE.fullmatch(line):
            bare_keys.append(line)

    unique_keys: list[str] = []
    for key in bare_keys:
        if key not in unique_keys:
            unique_keys.append(key)

    if not privkey and unique_keys:
        privkey = unique_keys[0]
    if not pubkey and len(unique_keys) > 1:
        pubkey = unique_keys[1]

    return privkey, pubkey


def _derive_public_key_from_private(privkey: str) -> str:
    """Derive X25519 public key from a urlsafe-base64 private key."""
    try:
        padded = privkey + "=" * (-len(privkey) % 4)
        private_bytes = urlsafe_b64decode(padded.encode())
        private_key = x25519.X25519PrivateKey.from_private_bytes(private_bytes)
        public_bytes = private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        return urlsafe_b64encode(public_bytes).decode().rstrip("=")
    except Exception:
        return ""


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

    test_result = ssh.run(f"{XRAY_BINARY} run -test -config {XRAY_CONFIG_PATH}")
    if not test_result.ok:
        details = test_result.stderr or test_result.stdout or "xray config test failed"
        _log_step(deploy_id, server.id, "deploy_config", "error", details)
        raise DeployError(f"xray config test failed on {server.host}: {details}")

    ssh.run("systemctl stop xray 2>/dev/null || true", timeout=20)
    ssh.run("pkill -x xray 2>/dev/null || true", timeout=10)
    if not _stop_conflicting_services(ssh, deploy_id, server, server.xray_port):
        occupants = _port_occupants(ssh, server.xray_port)
        if "xray" in occupants.lower():
            _cleanup_existing_xray(ssh, deploy_id, server)
            occupants = _wait_for_port_release(ssh, server.xray_port, attempts=5)
        if occupants:
            raise DeployError(
                f"Unable to free port {server.xray_port} on {server.host}: {occupants}"
            )

    ssh.run("systemctl enable xray", timeout=20)
    ssh.run("systemctl reset-failed xray 2>/dev/null || true", timeout=20)
    result = ssh.run("systemctl start xray", timeout=30)
    if not result.ok:
        details = result.stderr or result.stdout or "xray start failed"
        _log_step(deploy_id, server.id, "deploy_config", "error", details)
        raise DeployError(f"xray start failed on {server.host}: {details}")

    # Verify running
    check = ssh.run("systemctl is-active xray")
    if check.stdout.strip() != "active":
        status = ssh.run("systemctl status xray --no-pager -l 2>/dev/null || true")
        journal = ssh.run("journalctl -u xray -n 50 --no-pager 2>/dev/null || true")
        occupants = _port_occupants(ssh, server.xray_port)
        details = "\n".join(
            part for part in [
                "xray not active after restart",
                f"Port {server.xray_port} occupants:\n{occupants}" if occupants else "",
                status.stdout or status.stderr,
                journal.stdout or journal.stderr,
            ] if part
        )[:4000]
        _log_step(deploy_id, server.id, "deploy_config", "error", details)
        raise DeployError(f"xray not active on {server.host}: {details}")

    _restart_support_services_after_xray(ssh)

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
        profile = mgr.get_profile(profile_id)
        if not profile:
            raise DeployError(f"Profile {profile_id} not found")

        servers = mgr.list_servers(profile_id)
        clients = mgr.list_clients(profile_id)
        stealth = mgr.get_stealth(profile_id)
        if profile.install_mode == InstallMode.SINGLE:
            _deploy_single_mode(
                deploy_id=deploy_id,
                servers=servers,
                clients=clients,
                stealth=stealth,
            )
            _send_clients_to_telegram_after_deploy(profile_id, deploy_id, clients, stealth)
            _finish_deploy(deploy_id, "success")
            return deploy_id

        rules = mgr.list_rules(profile_id)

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

        _send_clients_to_telegram_after_deploy(profile_id, deploy_id, clients, stealth)
        _finish_deploy(deploy_id, "success")
        return deploy_id

    except Exception as exc:
        logger.exception("Deploy failed")
        _finish_deploy(deploy_id, "error", str(exc))
        raise


def _deploy_single_mode(
    deploy_id: int,
    servers: list[Server],
    clients,
    stealth,
) -> None:
    if len(servers) != 1:
        raise DeployError("Single mode requires exactly one server")

    server = servers[0]
    client_uuids = [c.vless_uuid for c in clients if c.enabled]
    if not client_uuids:
        raise DeployError("No enabled clients in profile")

    ssh = _make_ssh(server)
    with ssh:
        _install_xray(ssh, deploy_id, server)
        _generate_keys(ssh, deploy_id, server)
        _deploy_domain_and_certs(ssh, deploy_id, server, stealth)
        _deploy_warp(ssh, deploy_id, server)

        server = mgr.get_server(server.id)
        config = generate_single_server_config(server, client_uuids, stealth)
        config_decrypted = _inject_privkey(config, server)
        _deploy_config(ssh, deploy_id, server, config_decrypted)


def _inject_privkey(config: dict, server: Server) -> dict:
    """Replace encrypted private key in config with decrypted value."""
    privkey = decrypt(server.reality_privkey_enc)
    for inbound in config.get("inbounds", []):
        rs = inbound.get("streamSettings", {}).get("realitySettings", {})
        if "privateKey" in rs:
            rs["privateKey"] = privkey
    return config


_GEO_DIR = "/usr/local/share/xray"
_GEO_BASE_URL = "https://github.com/Loyalsoldier/v2ray-rules-dat/releases/latest/download"

_UPDATE_GEO_CMD = (
    f"mkdir -p {_GEO_DIR} && "
    f"wget -q --timeout=30 -O {_GEO_DIR}/geosite.dat.tmp {_GEO_BASE_URL}/geosite.dat && "
    f"mv {_GEO_DIR}/geosite.dat.tmp {_GEO_DIR}/geosite.dat && "
    f"wget -q --timeout=30 -O {_GEO_DIR}/geoip.dat.tmp {_GEO_BASE_URL}/geoip.dat && "
    f"mv {_GEO_DIR}/geoip.dat.tmp {_GEO_DIR}/geoip.dat && "
    "systemctl restart xray"
)


def update_geo_files(profile_id: int) -> dict[str, str]:
    """Download latest geosite.dat + geoip.dat on every server and restart xray.

    Returns {server_name: "ok" | "error: ..."}.
    """
    profile = mgr.get_profile(profile_id)
    if not profile:
        raise ValueError("Profile not found")

    servers = mgr.list_servers(profile_id)
    entry_server = mgr.get_entry_server(profile_id, servers)
    if not entry_server:
        raise ValueError("No entry server found")

    results: dict[str, str] = {}

    # Update entry server (direct SSH)
    try:
        with _make_ssh(entry_server) as ssh:
            r = ssh.run(_UPDATE_GEO_CMD, timeout=120)
            results[entry_server.name] = "ok" if r.ok else f"error: {r.stderr or r.stdout}"
    except Exception as exc:
        results[entry_server.name] = f"error: {exc}"

    if profile.install_mode == InstallMode.SINGLE:
        return results

    # Update EU/US servers via jump
    jump = _make_ssh(entry_server)
    try:
        jump.connect()
        for s in servers:
            if s.id == entry_server.id:
                continue
            try:
                with _make_ssh(s, jump=jump) as ssh:
                    r = ssh.run(_UPDATE_GEO_CMD, timeout=120)
                    results[s.name] = "ok" if r.ok else f"error: {r.stderr or r.stdout}"
            except Exception as exc:
                results[s.name] = f"error: {exc}"
    finally:
        jump.close()

    return results


def _quick_push_config(ssh: SSHExecutor, server: Server, config: dict) -> None:
    """Upload xray config and restart service (no port conflict checks)."""
    ssh.mkdir("/usr/local/etc/xray")
    ssh.upload_text(json.dumps(config, indent=2, ensure_ascii=False), XRAY_CONFIG_PATH)
    test = ssh.run(f"{XRAY_BINARY} run -test -config {XRAY_CONFIG_PATH}", timeout=15)
    if not test.ok:
        raise DeployError(f"Config test failed on {server.host}: {test.stderr or test.stdout}")
    result = ssh.run("systemctl restart xray", timeout=30)
    if not result.ok:
        raise DeployError(f"xray restart failed on {server.host}: {result.stderr or result.stdout}")


# In-memory store for the latest routing-push result per profile.
# Survives the request lifecycle but is reset on server restart (acceptable).
_routing_push_state: dict[int, dict] = {}


def get_routing_push_state(profile_id: int) -> dict:
    return _routing_push_state.get(profile_id, {"status": "idle"})


def push_routing(profile_id: int) -> dict[str, str]:
    """Regenerate xray configs from current routing rules and push to all servers.

    Lightweight alternative to full deploy — skips installation, key generation,
    certificates and WARP. Returns {server_name: "ok"|"error: ..."}.
    """
    _routing_push_state[profile_id] = {"status": "running", "started_at": datetime.now(timezone.utc).isoformat()}

    def _fail(msg: str) -> dict[str, str]:
        _routing_push_state[profile_id] = {
            "status": "error",
            "finished_at": datetime.now(timezone.utc).isoformat(),
            "results": {},
            "error": msg,
        }
        raise ValueError(msg)

    profile = mgr.get_profile(profile_id)
    if not profile:
        return _fail("Profile not found")

    servers = mgr.list_servers(profile_id)
    clients = mgr.list_clients(profile_id)
    stealth = mgr.get_stealth(profile_id)
    client_uuids = [c.vless_uuid for c in clients if c.enabled]
    if not client_uuids:
        return _fail("No enabled clients in profile")

    results: dict[str, str] = {}

    if profile.install_mode == InstallMode.SINGLE:
        s1 = next((s for s in servers if s.tier == ServerTier.RU), None)
        if not s1:
            return _fail("No server configured")
        config = _inject_privkey(generate_single_server_config(s1, client_uuids, stealth), s1)
        ssh = _make_ssh(s1)
        with ssh:
            _quick_push_config(ssh, s1, config)
        results[s1.name] = "ok"
        _routing_push_state[profile_id] = {
            "status": "ok",
            "finished_at": datetime.now(timezone.utc).isoformat(),
            "results": results,
        }
        return results

    rules = mgr.list_rules(profile_id)
    s1_list = [s for s in servers if s.tier == ServerTier.RU]
    s2_list = [s for s in servers if s.tier == ServerTier.EU]
    s3_list = [s for s in servers if s.tier == ServerTier.US]

    if not s1_list:
        raise ValueError("No RU server configured")
    if not s2_list:
        raise ValueError("No EU server configured")

    s1 = s1_list[0]
    s2_primary = next((s for s in s2_list if s.is_primary), s2_list[0])
    s3_primary = next((s for s in s3_list if s.is_primary), s3_list[0]) if s3_list else None
    inter_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"cascade-{profile_id}"))

    # Push S1
    try:
        s1_config = _inject_privkey(
            generate_s1_config(s1, s2_primary, s2_list, client_uuids, rules, stealth, has_us=bool(s3_primary)),
            s1,
        )
        ssh_s1 = _make_ssh(s1)
        with ssh_s1:
            _quick_push_config(ssh_s1, s1, s1_config)
        results[s1.name] = "ok"
    except Exception as exc:
        results[s1.name] = f"error: {exc}"

    # Push S2 and S3 via jump through S1
    ssh_jump = _make_ssh(s1)
    try:
        ssh_jump.connect()

        if s3_primary:
            try:
                s3_config = _inject_privkey(generate_s3_config(s3_primary, inter_uuid, stealth), s3_primary)
                with _make_ssh(s3_primary, jump=ssh_jump) as ssh_s3:
                    _quick_push_config(ssh_s3, s3_primary, s3_config)
                results[s3_primary.name] = "ok"
            except Exception as exc:
                results[s3_primary.name] = f"error: {exc}"

        for s2 in s2_list:
            try:
                s3_fresh = mgr.get_server(s3_primary.id) if s3_primary else None
                s2_config = _inject_privkey(generate_s2_config(s2, s3_fresh, inter_uuid, stealth), s2)
                with _make_ssh(s2, jump=ssh_jump) as ssh_s2:
                    _quick_push_config(ssh_s2, s2, s2_config)
                results[s2.name] = "ok"
            except Exception as exc:
                results[s2.name] = f"error: {exc}"
    finally:
        ssh_jump.close()

    has_errors = any(v.startswith("error:") for v in results.values())
    _routing_push_state[profile_id] = {
        "status": "error" if has_errors else "ok",
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "results": results,
    }
    return results
