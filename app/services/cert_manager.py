"""Auto-install acme.sh and obtain Let's Encrypt certificates via SSH."""

from __future__ import annotations

import logging

from app.services.ssh_executor import SSHExecutor

logger = logging.getLogger(__name__)

ACME_INSTALL = (
    'curl -fsSL https://get.acme.sh | sh -s -- '
    '--install-online --home /root/.acme.sh'
)


def ensure_acme(ssh: SSHExecutor) -> bool:
    """Install acme.sh if not present. Returns True if available."""
    if ssh.file_exists("/root/.acme.sh/acme.sh"):
        return True

    logger.info("Installing acme.sh on %s", ssh.host)
    result = ssh.run(ACME_INSTALL, timeout=120)
    if not result.ok:
        logger.error("acme.sh install failed: %s", result.stderr)
        return False
    return True


def issue_cert(ssh: SSHExecutor, domain: str) -> tuple[bool, str]:
    """Issue a Let's Encrypt certificate for the domain.

    Uses standalone mode (temporarily binds port 80).
    Returns (success, message).
    """
    if not domain:
        return False, "No domain specified"

    # Check if cert already exists
    cert_path = f"/root/.acme.sh/{domain}_ecc/fullchain.cer"
    if ssh.file_exists(cert_path):
        return True, f"Certificate already exists: {cert_path}"

    if not ensure_acme(ssh):
        return False, "Failed to install acme.sh"

    # Stop nginx temporarily if running (to free port 80)
    ssh.run("systemctl stop nginx 2>/dev/null || true")

    result = ssh.run(
        f'/root/.acme.sh/acme.sh --issue -d {domain} --standalone '
        f'--keylength ec-256 --server letsencrypt',
        timeout=180,
    )

    # Restart nginx
    ssh.run("systemctl start nginx 2>/dev/null || true")

    if not result.ok:
        return False, f"Certificate issue failed: {result.stderr or result.stdout}"

    return True, f"Certificate issued: {cert_path}"


def get_cert_paths(domain: str) -> dict:
    """Return expected certificate file paths on the server."""
    base = f"/root/.acme.sh/{domain}_ecc"
    return {
        "cert": f"{base}/{domain}.cer",
        "key": f"{base}/{domain}.key",
        "fullchain": f"{base}/fullchain.cer",
    }
