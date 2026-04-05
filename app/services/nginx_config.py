"""Generate nginx config for camouflage website on VPN servers."""

from __future__ import annotations

import logging
from pathlib import Path

from app.services.cert_manager import get_cert_paths
from app.services.ssh_executor import SSHExecutor

logger = logging.getLogger(__name__)

TEMPLATES_DIR = Path(__file__).parent.parent / "templates" / "camouflage"

NGINX_CONFIG_TEMPLATE = """
server {{
    listen 80;
    server_name {domain};
    return 301 https://$host$request_uri;
}}

server {{
    listen {listen_port} ssl http2;
    server_name {domain};

    ssl_certificate     {cert_path};
    ssl_certificate_key {key_path};
    ssl_protocols       TLSv1.2 TLSv1.3;
    ssl_ciphers         HIGH:!aNULL:!MD5;

    root /var/www/camouflage;
    index index.html;

    location / {{
        try_files $uri $uri/ =404;
    }}
}}
"""

NGINX_CONFIG_NO_DOMAIN = """
server {{
    listen {dest_port} default_server;
    root /var/www/camouflage;
    index index.html;

    location / {{
        try_files $uri $uri/ =404;
    }}
}}
"""


def generate_nginx_config(
    domain: str,
    xray_port: int = 443,
    dest_port: int = 8080,
) -> str:
    """Generate nginx configuration string."""
    if domain:
        certs = get_cert_paths(domain)
        return NGINX_CONFIG_TEMPLATE.format(
            domain=domain,
            listen_port=dest_port,
            cert_path=certs["fullchain"],
            key_path=certs["key"],
        )
    else:
        return NGINX_CONFIG_NO_DOMAIN.format(dest_port=dest_port)


def deploy_camouflage(
    ssh: SSHExecutor,
    template_name: str = "blog",
    domain: str = "",
    xray_port: int = 443,
) -> tuple[bool, str]:
    """Deploy camouflage website and nginx config to a server."""
    # Install nginx
    result = ssh.run(
        "which nginx > /dev/null 2>&1 || "
        "(apt-get update -qq && apt-get install -y -qq nginx)",
        timeout=120,
    )
    if not result.ok:
        return False, f"nginx install failed: {result.stderr}"

    # Upload camouflage template
    template_dir = TEMPLATES_DIR / template_name
    if not template_dir.exists():
        template_dir = TEMPLATES_DIR / "blog"

    ssh.mkdir("/var/www/camouflage")

    # Upload index.html
    index_path = template_dir / "index.html"
    if index_path.exists():
        ssh.upload_text(index_path.read_text(encoding="utf-8"), "/var/www/camouflage/index.html")
    else:
        ssh.upload_text(_default_page(), "/var/www/camouflage/index.html")

    # Generate and upload nginx config
    nginx_conf = generate_nginx_config(domain, xray_port=xray_port, dest_port=8080)
    ssh.upload_text(nginx_conf, "/etc/nginx/sites-available/camouflage")
    ssh.run("ln -sf /etc/nginx/sites-available/camouflage /etc/nginx/sites-enabled/camouflage")
    ssh.run("rm -f /etc/nginx/sites-enabled/default")

    # Test and reload
    test = ssh.run("nginx -t")
    if not test.ok:
        return False, f"nginx config test failed: {test.stderr}"

    ssh.run("systemctl enable nginx && systemctl restart nginx")
    return True, "Camouflage deployed"


def _default_page() -> str:
    return """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Welcome</title>
<style>body{font-family:system-ui;max-width:800px;margin:80px auto;padding:0 20px;color:#333}
h1{color:#1a1a1a}p{line-height:1.6}</style></head>
<body><h1>Welcome to our website</h1>
<p>We are currently updating our content. Please check back later.</p>
<p>Thank you for your patience.</p></body></html>"""
