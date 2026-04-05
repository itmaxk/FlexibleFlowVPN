"""Auto-install acme.sh and obtain Let's Encrypt certificates via SSH."""

from __future__ import annotations

import logging

from app.services.ssh_executor import SSHExecutor

logger = logging.getLogger(__name__)

ACME_INSTALL = (
    "export HOME=/root; "
    "mkdir -p /root/.acme.sh; "
    "curl -fsSL https://get.acme.sh | sh -s -- --install-online --home /root/.acme.sh"
)
ACME_DIRECT_DOWNLOAD = (
    "export HOME=/root; "
    "mkdir -p /root/.acme.sh; "
    "curl -fsSL https://raw.githubusercontent.com/acmesh-official/acme.sh/master/acme.sh "
    "-o /root/.acme.sh/acme.sh && chmod +x /root/.acme.sh/acme.sh"
)
ACME_CANDIDATE_PATHS = (
    "/root/.acme.sh/acme.sh",
    "~/.acme.sh/acme.sh",
    "/usr/local/bin/acme.sh",
)


def _find_acme_path(ssh: SSHExecutor) -> str:
    """Return the resolved acme.sh path on the remote host, if available."""
    primary_path = "/root/.acme.sh/acme.sh"
    if ssh.file_exists(primary_path):
        ssh.run(f'chmod +x "{primary_path}" 2>/dev/null || true')
        return primary_path

    secondary_path = "/usr/local/bin/acme.sh"
    if ssh.file_exists(secondary_path):
        ssh.run(f'chmod +x "{secondary_path}" 2>/dev/null || true')
        return secondary_path

    which = ssh.run('sh -lc "command -v acme.sh || true"')
    resolved = (which.stdout or "").strip()
    return resolved


def ensure_acme(ssh: SSHExecutor) -> bool:
    """Install acme.sh if not present. Returns True if available."""
    if _find_acme_path(ssh):
        return True

    logger.info("Installing acme.sh on %s", ssh.host)
    ssh.run("systemctl stop nginx 2>/dev/null || true")
    try:
        result = ssh.run(f"sh -lc {ACME_INSTALL!r}", timeout=180)
        if not result.ok:
            logger.error("acme.sh install failed: %s", result.stderr or result.stdout)
        acme_path = _find_acme_path(ssh)
        if not acme_path:
            fallback = ssh.run(f"sh -lc {ACME_DIRECT_DOWNLOAD!r}", timeout=120)
            if not fallback.ok:
                logger.error(
                    "acme.sh direct download failed: %s",
                    fallback.stderr or fallback.stdout,
                )

        acme_path = _find_acme_path(ssh)
        if not acme_path:
            debug = ssh.run(
                r"""sh -lc 'export HOME=/root; ls -la /root; ls -la /root/.acme.sh 2>/dev/null || true; find /root -maxdepth 3 -name acme.sh 2>/dev/null || true'""",
                timeout=60,
            )
            logger.error(
                "acme.sh install completed but binary was not found: %s",
                debug.stdout or debug.stderr,
            )
            return False
        return True
    finally:
        ssh.run("systemctl start nginx 2>/dev/null || true")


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
    acme_path = _find_acme_path(ssh)
    if not acme_path:
        return False, "acme.sh is not available after installation"

    # Stop nginx temporarily if running (to free port 80)
    ssh.run("systemctl stop nginx 2>/dev/null || true")

    result = ssh.run(
        f'{acme_path} --issue -d {domain} --standalone '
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
