"""API: Profile CRUD."""

from fastapi import APIRouter, HTTPException

from app.models.profile import Profile, ProfileCreate, ProfileUpdate
from app.services import server_manager as mgr

router = APIRouter(prefix="/api/profiles", tags=["profiles"])


@router.get("", response_model=list[Profile])
def list_profiles():
    return mgr.list_profiles()


@router.post("", response_model=Profile, status_code=201)
def create_profile(data: ProfileCreate):
    return mgr.create_profile(data)


@router.get("/{profile_id}", response_model=Profile)
def get_profile(profile_id: int):
    p = mgr.get_profile(profile_id)
    if not p:
        raise HTTPException(404, "Profile not found")
    return p


@router.put("/{profile_id}", response_model=Profile)
def update_profile(profile_id: int, data: ProfileUpdate):
    p = mgr.update_profile(profile_id, data)
    if not p:
        raise HTTPException(404, "Profile not found")
    return p


@router.delete("/{profile_id}")
def delete_profile(profile_id: int):
    if not mgr.delete_profile(profile_id):
        raise HTTPException(404, "Profile not found")
    return {"ok": True}
