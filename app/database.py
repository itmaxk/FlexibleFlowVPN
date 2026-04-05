"""SQLite database: connection and schema initialization."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    install_mode TEXT NOT NULL DEFAULT 'cascade' CHECK(install_mode IN ('cascade','single')),
    is_active INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS servers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    tier TEXT NOT NULL CHECK(tier IN ('ru','eu','us')),
    host TEXT NOT NULL,
    domain TEXT DEFAULT '',
    payment_url TEXT DEFAULT '',
    ssh_port INTEGER DEFAULT 22,
    ssh_user TEXT DEFAULT 'root',
    ssh_key_path TEXT DEFAULT '',
    ssh_password_enc TEXT DEFAULT '',
    xray_port INTEGER DEFAULT 443,
    xray_chain_port INTEGER DEFAULT 8443,
    reality_pubkey TEXT DEFAULT '',
    reality_privkey_enc TEXT DEFAULT '',
    reality_short_id TEXT DEFAULT '',
    reality_sni TEXT DEFAULT 'google.com',
    reality_fp TEXT DEFAULT 'chrome',
    is_primary INTEGER DEFAULT 1,
    fallback_order INTEGER DEFAULT 0,
    warp_enabled INTEGER DEFAULT 0,
    deployed INTEGER DEFAULT 0,
    last_deploy_at TEXT,
    is_healthy INTEGER
);

CREATE TABLE IF NOT EXISTS clients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    vless_uuid TEXT NOT NULL,
    sub_token TEXT DEFAULT '',
    enabled INTEGER DEFAULT 1,
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS routing_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    rule_type TEXT NOT NULL CHECK(rule_type IN ('geoip','geosite','domain','ip_cidr')),
    value TEXT NOT NULL,
    target TEXT NOT NULL CHECK(target IN ('direct','eu','us','block')),
    enabled INTEGER DEFAULT 1,
    priority INTEGER DEFAULT 100,
    preset_source TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS deploy_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id INTEGER REFERENCES profiles(id),
    started_at TEXT DEFAULT (datetime('now')),
    finished_at TEXT,
    status TEXT DEFAULT 'running',
    details TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS deploy_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deploy_log_id INTEGER NOT NULL REFERENCES deploy_log(id) ON DELETE CASCADE,
    server_id INTEGER REFERENCES servers(id),
    step_name TEXT NOT NULL,
    status TEXT DEFAULT 'pending',
    message TEXT DEFAULT '',
    started_at TEXT,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS stealth_settings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id INTEGER NOT NULL UNIQUE REFERENCES profiles(id) ON DELETE CASCADE,
    fragment_enabled INTEGER DEFAULT 1,
    fragment_length TEXT DEFAULT '100-200',
    fragment_interval TEXT DEFAULT '10-20',
    mux_enabled INTEGER DEFAULT 1,
    mux_concurrency INTEGER DEFAULT 8,
    doh_enabled INTEGER DEFAULT 1,
    doh_provider TEXT DEFAULT 'https://dns.google/dns-query',
    padding_enabled INTEGER DEFAULT 1,
    camouflage_template TEXT DEFAULT 'blog',
    sni_list TEXT DEFAULT 'google.com,microsoft.com,apple.com'
);

CREATE TABLE IF NOT EXISTS health_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    server_id INTEGER REFERENCES servers(id),
    checked_at TEXT DEFAULT (datetime('now')),
    status TEXT NOT NULL,
    action_taken TEXT DEFAULT 'none',
    details TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS telegram_contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    chat_id TEXT NOT NULL
);
"""


def get_db() -> sqlite3.Connection:
    """Open a database connection with WAL mode and FK enforcement."""
    Path(settings.db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    _ensure_schema_updates(conn)
    return conn


def init_db() -> None:
    """Create all tables if they don't exist."""
    conn = get_db()
    try:
        conn.executescript(SCHEMA)
        _ensure_schema_updates(conn)
        conn.commit()
    finally:
        conn.close()


def _ensure_schema_updates(conn: sqlite3.Connection) -> None:
    """Apply lightweight additive schema updates for existing databases."""
    profile_columns = {
        row["name"] for row in conn.execute("PRAGMA table_info(profiles)").fetchall()
    }
    if "install_mode" not in profile_columns:
        conn.execute(
            "ALTER TABLE profiles ADD COLUMN install_mode TEXT NOT NULL DEFAULT 'cascade'"
        )

    server_columns = {
        row["name"] for row in conn.execute("PRAGMA table_info(servers)").fetchall()
    }
    if "payment_url" not in server_columns:
        conn.execute("ALTER TABLE servers ADD COLUMN payment_url TEXT DEFAULT ''")

    client_columns = {
        row["name"] for row in conn.execute("PRAGMA table_info(clients)").fetchall()
    }
    if "telegram_chat_id" not in client_columns:
        conn.execute("ALTER TABLE clients ADD COLUMN telegram_chat_id TEXT DEFAULT ''")
