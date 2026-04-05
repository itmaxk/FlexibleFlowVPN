"""API: Routing rules and presets."""

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException

from app.models.routing import RoutingRule, RuleCreate, RuleUpdate
from app.services import server_manager as mgr



router = APIRouter(prefix="/api/routing", tags=["routing"])
PRESETS_DIR = Path(__file__).parent.parent / "presets"


@router.get("/rules", response_model=list[RoutingRule])
def list_rules(profile_id: int):
    return mgr.list_rules(profile_id)


@router.post("/rules", response_model=RoutingRule, status_code=201)
def create_rule(data: RuleCreate):
    return mgr.create_rule(data)


@router.put("/rules/{rule_id}", response_model=RoutingRule)
def update_rule(rule_id: int, data: RuleUpdate):
    r = mgr.update_rule(rule_id, data)
    if not r:
        raise HTTPException(404, "Rule not found")
    return r


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int):
    if not mgr.delete_rule(rule_id):
        raise HTTPException(404, "Rule not found")
    return {"ok": True}


@router.delete("/rules")
def delete_all_rules(profile_id: int):
    count = mgr.delete_all_rules(profile_id)
    return {"ok": True, "rules_removed": count}


@router.get("/presets")
def list_presets(profile_id: int | None = None):
    """List available routing presets."""
    presets = []
    for f in sorted(PRESETS_DIR.glob("*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        presets.append({
            "name": f.stem,
            "title": data.get("name", f.stem),
            "description": data.get("description", ""),
            "default_target": data.get("default_target", "eu"),
            "rule_count": len(data.get("rules", [])),
            "is_active": mgr.has_active_preset(profile_id, f.stem) if profile_id else False,
        })
    return presets


@router.post("/presets/activate-all")
def activate_all_presets(profile_id: int):
    """Activate every available preset for a profile."""
    results = mgr.activate_all_presets(profile_id)
    total = sum(results.values())
    return {"ok": True, "rules_created": total, "presets": results}


@router.post("/presets/{preset_name}/activate")
def activate_preset(preset_name: str, profile_id: int):
    try:
        count = mgr.activate_preset(profile_id, preset_name)
    except FileNotFoundError:
        raise HTTPException(404, f"Preset not found: {preset_name}")
    return {"ok": True, "rules_created": count}


@router.delete("/presets/{preset_name}/deactivate")
def deactivate_preset(preset_name: str, profile_id: int):
    count = mgr.deactivate_preset(profile_id, preset_name)
    return {"ok": True, "rules_removed": count}
