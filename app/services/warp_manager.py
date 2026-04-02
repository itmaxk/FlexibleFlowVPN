"""Install and manage Cloudflare WARP on remote servers via SSH."""

from __future__ import annotations

import logging

from app.services.ssh_executor import SSHExecutor

logger = logging.getLogger(__name__)

WARP_INSTALL_SCRIPT = """
set -e
if command -v warp-cli &>/dev/null; then
    echo "WARP already installed"
    exit 0
fi
curl -fsSL https://pkg.cloudflareclient.com/pubkey.gpg \
    | gpg --yes --dearmor -o /usr/share/keyrings/cloudflare-warp-archive-keyring.gpg
echo "deb [signed-by=/usr/share/keyrings/cloudflare-warp-archive-keyring.gpg] \
https://pkg.cloudflareclient.com/ $(lsb_release -cs) main" \
    > /etc/apt/sources.list.d/cloudflare-client.list
apt-get update -qq && apt-get install -y -qq cloudflare-warp
"""

WARP_SETUP_SOCKS = """
set -e
warp-cli --accept-tos registration new 2>/dev/null || true
warp-cli --accept-tos mode proxy
warp-cli --accept-tos proxy port 40000
warp-cli --accept-tos connect
sleep 2
warp-cli --accept-tos status
"""


def install_warp(ssh: SSHExecutor) -> tuple[bool, str]:
    """Install Cloudflare WARP client on the server."""
    result = ssh.run(WARP_INSTALL_SCRIPT, timeout=180)
    if not result.ok:
        return False, f"WARP install failed: {result.stderr}"
    return True, result.stdout


def setup_warp_socks(ssh: SSHExecutor) -> tuple[bool, str]:
    """Configure WARP in proxy (SOCKS5) mode on port 40000."""
    result = ssh.run(WARP_SETUP_SOCKS, timeout=60)
    if not result.ok:
        return False, f"WARP setup failed: {result.stderr}"
    return True, result.stdout


def check_warp_status(ssh: SSHExecutor) -> tuple[bool, str]:
    """Check WARP connection status."""
    result = ssh.run("warp-cli --accept-tos status 2>/dev/null || echo 'not installed'")
    connected = "Connected" in result.stdout
    return connected, result.stdout


def disable_warp(ssh: SSHExecutor) -> tuple[bool, str]:
    """Disconnect and disable WARP."""
    result = ssh.run("warp-cli --accept-tos disconnect 2>/dev/null || true")
    return True, result.stdout
