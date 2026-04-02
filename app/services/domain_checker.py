"""DNS A-record verification for server domains."""

from __future__ import annotations

import socket

from app.services.ssh_executor import SSHExecutor


def check_domain_dns(domain: str, expected_ip: str) -> tuple[bool, str]:
    """Check if domain resolves to the expected IP.

    Returns (match, resolved_ip_or_error).
    """
    if not domain:
        return True, ""
    try:
        resolved = socket.gethostbyname(domain)
    except socket.gaierror as exc:
        return False, f"DNS resolution failed: {exc}"

    if resolved == expected_ip:
        return True, resolved
    return False, f"Domain {domain} resolves to {resolved}, expected {expected_ip}"


def check_domain_dns_via_ssh(
    ssh: SSHExecutor,
    domain: str,
    expected_ip: str,
) -> tuple[bool, str]:
    """Check DNS from a remote server (useful when local DNS is filtered)."""
    if not domain:
        return True, ""
    result = ssh.run(f'dig +short A {domain} @8.8.8.8 | head -1')
    if not result.ok:
        return False, f"dig failed: {result.stderr}"
    resolved = result.stdout.strip()
    if not resolved:
        return False, f"Domain {domain} has no A record"
    if resolved == expected_ip:
        return True, resolved
    return False, f"Domain {domain} resolves to {resolved}, expected {expected_ip}"
