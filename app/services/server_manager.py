"""CRUD operations for servers, profiles, clients, routing rules."""

from __future__ import annotations

import json
import secrets
import uuid
from pathlib import Path

from app.database import get_db
from app.models.client import Client, ClientCreate, ClientUpdate, StealthSettings
from app.models.profile import InstallMode, Profile, ProfileCreate, ProfileUpdate
from app.models.routing import RoutingRule, RuleCreate, RuleUpdate
from app.models.server import Server, ServerCreate, ServerTier, ServerUpdate
from app.services.crypto import encrypt


# ── helpers ──────────────────────────────────────────────────────────────

def _row_to_dict(row) -> dict:
    return dict(row) if row else {}


# ── Profiles ─────────────────────────────────────────────────────────────

def list_profiles() -> list[Profile]:
    db = get_db()
    try:
        rows = db.execute("SELECT * FROM profiles ORDER BY id").fetchall()
        return [Profile(**_row_to_dict(r)) for r in rows]
    finally:
        db.close()


def get_profile(profile_id: int) -> Profile | None:
    db = get_db()
    try:
        row = db.execute("SELECT * FROM profiles WHERE id=?", (profile_id,)).fetchone()
        return Profile(**_row_to_dict(row)) if row else None
    finally:
        db.close()


def create_profile(data: ProfileCreate) -> Profile:
    db = get_db()
    try:
        cur = db.execute(
            "INSERT INTO profiles (name, description, install_mode) VALUES (?, ?, ?)",
            (data.name, data.description, data.install_mode.value),
        )
        db.commit()
        # Create default stealth settings
        db.execute(
            "INSERT INTO stealth_settings (profile_id) VALUES (?)",
            (cur.lastrowid,),
        )
        db.commit()
        return get_profile(cur.lastrowid)
    finally:
        db.close()


def update_profile(profile_id: int, data: ProfileUpdate) -> Profile | None:
    db = get_db()
    try:
        fields = {k: v for k, v in data.model_dump(exclude_unset=True).items()}
        if "install_mode" in fields and fields["install_mode"] is not None:
            fields["install_mode"] = fields["install_mode"].value
        if not fields:
            return get_profile(profile_id)
        if "is_active" in fields and fields["is_active"]:
            db.execute("UPDATE profiles SET is_active=0")
        sets = ", ".join(f"{k}=?" for k in fields)
        vals = list(fields.values()) + [profile_id]
        db.execute(f"UPDATE profiles SET {sets}, updated_at=datetime('now') WHERE id=?", vals)
        db.commit()
        return get_profile(profile_id)
    finally:
        db.close()


def get_install_mode(profile_id: int) -> InstallMode:
    profile = get_profile(profile_id)
    if not profile:
        raise ValueError(f"Profile {profile_id} not found")
    return profile.install_mode


def get_entry_server(profile_id: int, servers: list[Server] | None = None) -> Server | None:
    profile = get_profile(profile_id)
    if not profile:
        return None

    servers = servers if servers is not None else list_servers(profile_id)
    if not servers:
        return None

    if profile.install_mode == InstallMode.SINGLE:
        return next((s for s in servers if s.is_primary), servers[0])

    ru_servers = [s for s in servers if s.tier == ServerTier.RU]
    if not ru_servers:
        return None
    return next((s for s in ru_servers if s.is_primary), ru_servers[0])


def delete_profile(profile_id: int) -> bool:
    db = get_db()
    try:
        cur = db.execute("DELETE FROM profiles WHERE id=?", (profile_id,))
        db.commit()
        return cur.rowcount > 0
    finally:
        db.close()


# ── Servers ──────────────────────────────────────────────────────────────

def list_servers(profile_id: int) -> list[Server]:
    db = get_db()
    try:
        rows = db.execute(
            "SELECT * FROM servers WHERE profile_id=? ORDER BY tier, fallback_order",
            (profile_id,),
        ).fetchall()
        return [Server(**_row_to_dict(r)) for r in rows]
    finally:
        db.close()


def get_server(server_id: int) -> Server | None:
    db = get_db()
    try:
        row = db.execute("SELECT * FROM servers WHERE id=?", (server_id,)).fetchone()
        return Server(**_row_to_dict(row)) if row else None
    finally:
        db.close()


def create_server(data: ServerCreate) -> Server:
    db = get_db()
    try:
        ssh_pass_enc = encrypt(data.ssh_password) if data.ssh_password else ""
        cur = db.execute(
            """INSERT INTO servers
               (profile_id, name, tier, host, domain, payment_url, ssh_port, ssh_user,
                ssh_key_path, ssh_password_enc, xray_port, xray_chain_port,
                reality_sni, reality_fp, is_primary, fallback_order, warp_enabled)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (data.profile_id, data.name, data.tier.value, data.host, data.domain,
             data.payment_url, data.ssh_port, data.ssh_user, data.ssh_key_path, ssh_pass_enc,
             data.xray_port, data.xray_chain_port, data.reality_sni, data.reality_fp,
             int(data.is_primary), data.fallback_order, int(data.warp_enabled)),
        )
        db.commit()
        return get_server(cur.lastrowid)
    finally:
        db.close()


def update_server(server_id: int, data: ServerUpdate) -> Server | None:
    db = get_db()
    try:
        fields = {k: v for k, v in data.model_dump(exclude_unset=True).items()}
        if "ssh_password" in fields:
            fields["ssh_password_enc"] = encrypt(fields.pop("ssh_password"))
        if not fields:
            return get_server(server_id)
        sets = ", ".join(f"{k}=?" for k in fields)
        vals = list(fields.values()) + [server_id]
        db.execute(f"UPDATE servers SET {sets} WHERE id=?", vals)
        db.commit()
        return get_server(server_id)
    finally:
        db.close()


def delete_server(server_id: int) -> bool:
    db = get_db()
    try:
        cur = db.execute("DELETE FROM servers WHERE id=?", (server_id,))
        db.commit()
        return cur.rowcount > 0
    finally:
        db.close()


def update_server_keys(
    server_id: int,
    pubkey: str,
    privkey_enc: str,
    short_id: str,
) -> None:
    db = get_db()
    try:
        db.execute(
            """UPDATE servers
               SET reality_pubkey=?, reality_privkey_enc=?, reality_short_id=?
               WHERE id=?""",
            (pubkey, privkey_enc, short_id, server_id),
        )
        db.commit()
    finally:
        db.close()


def mark_deployed(server_id: int) -> None:
    db = get_db()
    try:
        db.execute(
            "UPDATE servers SET deployed=1, last_deploy_at=datetime('now') WHERE id=?",
            (server_id,),
        )
        db.commit()
    finally:
        db.close()


# ── Clients ──────────────────────────────────────────────────────────────

def list_clients(profile_id: int) -> list[Client]:
    db = get_db()
    try:
        rows = db.execute(
            "SELECT * FROM clients WHERE profile_id=? ORDER BY id",
            (profile_id,),
        ).fetchall()
        return [Client(**_row_to_dict(r)) for r in rows]
    finally:
        db.close()


def create_client(data: ClientCreate) -> Client:
    db = get_db()
    try:
        client_uuid = str(uuid.uuid4())
        sub_token = secrets.token_urlsafe(24)
        cur = db.execute(
            "INSERT INTO clients (profile_id, name, vless_uuid, sub_token) VALUES (?,?,?,?)",
            (data.profile_id, data.name, client_uuid, sub_token),
        )
        db.commit()
        row = db.execute("SELECT * FROM clients WHERE id=?", (cur.lastrowid,)).fetchone()
        return Client(**_row_to_dict(row))
    finally:
        db.close()


def get_client(client_id: int) -> Client | None:
    db = get_db()
    try:
        row = db.execute("SELECT * FROM clients WHERE id=?", (client_id,)).fetchone()
        return Client(**_row_to_dict(row)) if row else None
    finally:
        db.close()


def delete_client(client_id: int) -> bool:
    db = get_db()
    try:
        cur = db.execute("DELETE FROM clients WHERE id=?", (client_id,))
        db.commit()
        return cur.rowcount > 0
    finally:
        db.close()


def toggle_client(client_id: int, enabled: bool) -> None:
    db = get_db()
    try:
        db.execute("UPDATE clients SET enabled=? WHERE id=?", (int(enabled), client_id))
        db.commit()
    finally:
        db.close()


def update_client(client_id: int, data: ClientUpdate) -> Client | None:
    db = get_db()
    try:
        fields = {k: v for k, v in data.model_dump().items() if v is not None}
        if not fields:
            row = db.execute("SELECT * FROM clients WHERE id=?", (client_id,)).fetchone()
            return Client(**_row_to_dict(row)) if row else None
        sets = ", ".join(f"{k}=?" for k in fields)
        vals = list(fields.values()) + [client_id]
        db.execute(f"UPDATE clients SET {sets} WHERE id=?", vals)
        db.commit()
        row = db.execute("SELECT * FROM clients WHERE id=?", (client_id,)).fetchone()
        return Client(**_row_to_dict(row)) if row else None
    finally:
        db.close()


# ── Routing Rules ────────────────────────────────────────────────────────

def list_rules(profile_id: int) -> list[RoutingRule]:
    db = get_db()
    try:
        rows = db.execute(
            "SELECT * FROM routing_rules WHERE profile_id=? ORDER BY priority, id",
            (profile_id,),
        ).fetchall()
        return [RoutingRule(**_row_to_dict(r)) for r in rows]
    finally:
        db.close()


def create_rule(data: RuleCreate) -> RoutingRule:
    db = get_db()
    try:
        cur = db.execute(
            """INSERT INTO routing_rules
               (profile_id, name, rule_type, value, target, enabled, priority, preset_source)
               VALUES (?,?,?,?,?,?,?,?)""",
            (data.profile_id, data.name, data.rule_type.value, data.value,
             data.target.value, int(data.enabled), data.priority, data.preset_source),
        )
        db.commit()
        row = db.execute("SELECT * FROM routing_rules WHERE id=?", (cur.lastrowid,)).fetchone()
        return RoutingRule(**_row_to_dict(row))
    finally:
        db.close()


def update_rule(rule_id: int, data: RuleUpdate) -> RoutingRule | None:
    db = get_db()
    try:
        fields = {k: v for k, v in data.model_dump(exclude_unset=True).items()}
        if not fields:
            return None
        # Convert enums to values
        for k in ("rule_type", "target"):
            if k in fields and fields[k] is not None:
                fields[k] = fields[k].value
        sets = ", ".join(f"{k}=?" for k in fields)
        vals = list(fields.values()) + [rule_id]
        db.execute(f"UPDATE routing_rules SET {sets} WHERE id=?", vals)
        db.commit()
        row = db.execute("SELECT * FROM routing_rules WHERE id=?", (rule_id,)).fetchone()
        return RoutingRule(**_row_to_dict(row)) if row else None
    finally:
        db.close()


def delete_rule(rule_id: int) -> bool:
    db = get_db()
    try:
        cur = db.execute("DELETE FROM routing_rules WHERE id=?", (rule_id,))
        db.commit()
        return cur.rowcount > 0
    finally:
        db.close()


def activate_preset(profile_id: int, preset_name: str) -> int:
    """Load a preset JSON file and create rules from it. Returns count of created rules."""
    preset_path = Path(__file__).parent.parent / "presets" / f"{preset_name}.json"
    if not preset_path.exists():
        raise FileNotFoundError(f"Preset not found: {preset_name}")

    if has_active_preset(profile_id, preset_name):
        return 0

    preset = json.loads(preset_path.read_text(encoding="utf-8"))
    target = preset.get("default_target", "eu")
    count = 0

    for entry in preset.get("rules", []):
        create_rule(RuleCreate(
            profile_id=profile_id,
            name=f"{preset['name']}: {entry['value']}",
            rule_type=entry["type"],
            value=entry["value"],
            target=target,
            preset_source=preset_name,
        ))
        count += 1

    return count


def deactivate_preset(profile_id: int, preset_name: str) -> int:
    """Remove all rules from a given preset."""
    db = get_db()
    try:
        cur = db.execute(
            "DELETE FROM routing_rules WHERE profile_id=? AND preset_source=?",
            (profile_id, preset_name),
        )
        db.commit()
        return cur.rowcount
    finally:
        db.close()


def delete_all_rules(profile_id: int) -> int:
    """Delete only preset-sourced rules; manual rules are preserved."""
    db = get_db()
    try:
        cur = db.execute(
            "DELETE FROM routing_rules WHERE profile_id=? AND preset_source != ''",
            (profile_id,),
        )
        db.commit()
        return cur.rowcount
    finally:
        db.close()


def activate_all_presets(profile_id: int) -> dict[str, int]:
    """Activate every preset found in the presets directory.

    Returns {preset_name: rules_created}.
    """
    presets_dir = Path(__file__).parent.parent / "presets"
    results: dict[str, int] = {}
    for f in sorted(presets_dir.glob("*.json")):
        try:
            count = activate_preset(profile_id, f.stem)
            results[f.stem] = count
        except Exception:
            results[f.stem] = 0
    return results


def has_active_preset(profile_id: int, preset_name: str) -> bool:
    db = get_db()
    try:
        row = db.execute(
            "SELECT 1 FROM routing_rules WHERE profile_id=? AND preset_source=? LIMIT 1",
            (profile_id, preset_name),
        ).fetchone()
        return row is not None
    finally:
        db.close()


# ── Stealth Settings ─────────────────────────────────────────────────────

def get_stealth(profile_id: int) -> StealthSettings:
    db = get_db()
    try:
        row = db.execute(
            "SELECT * FROM stealth_settings WHERE profile_id=?", (profile_id,)
        ).fetchone()
        if row:
            return StealthSettings(**_row_to_dict(row))
        return StealthSettings(profile_id=profile_id)
    finally:
        db.close()


def update_stealth(profile_id: int, data: dict) -> StealthSettings:
    db = get_db()
    try:
        existing = db.execute(
            "SELECT id FROM stealth_settings WHERE profile_id=?", (profile_id,)
        ).fetchone()
        if existing:
            sets = ", ".join(f"{k}=?" for k in data)
            vals = list(data.values()) + [profile_id]
            db.execute(f"UPDATE stealth_settings SET {sets} WHERE profile_id=?", vals)
        else:
            data["profile_id"] = profile_id
            cols = ", ".join(data.keys())
            placeholders = ", ".join("?" for _ in data)
            db.execute(
                f"INSERT INTO stealth_settings ({cols}) VALUES ({placeholders})",
                list(data.values()),
            )
        db.commit()
        return get_stealth(profile_id)
    finally:
        db.close()
