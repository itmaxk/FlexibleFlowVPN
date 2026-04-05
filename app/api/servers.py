"""API: Server CRUD and SSH test."""

from fastapi import APIRouter, HTTPException

from app.models.profile import InstallMode
from app.models.server import Server, ServerCreate, ServerTier, ServerUpdate
from app.services import server_manager as mgr
from app.services.crypto import decrypt
from app.services.ssh_executor import SSHExecutor

router = APIRouter(prefix="/api/servers", tags=["servers"])


@router.get("", response_model=list[Server])
def list_servers(profile_id: int):
    return mgr.list_servers(profile_id)


@router.post("", response_model=Server, status_code=201)
def create_server(data: ServerCreate):
    profile = mgr.get_profile(data.profile_id)
    if not profile:
        raise HTTPException(404, "Profile not found")

    if profile.install_mode == InstallMode.SINGLE:
        servers = mgr.list_servers(data.profile_id)
        if servers:
            raise HTTPException(400, "Single mode allows only one server")
        if data.tier != ServerTier.RU:
            data = data.model_copy(update={"tier": ServerTier.RU, "is_primary": True})

    return mgr.create_server(data)


@router.get("/{server_id}", response_model=Server)
def get_server(server_id: int):
    s = mgr.get_server(server_id)
    if not s:
        raise HTTPException(404, "Server not found")
    return s


@router.put("/{server_id}", response_model=Server)
def update_server(server_id: int, data: ServerUpdate):
    s = mgr.update_server(server_id, data)
    if not s:
        raise HTTPException(404, "Server not found")
    return s


@router.delete("/{server_id}")
def delete_server(server_id: int):
    if not mgr.delete_server(server_id):
        raise HTTPException(404, "Server not found")
    return {"ok": True}


@router.post("/{server_id}/test-ssh")
def test_ssh(server_id: int):
    """Test SSH connectivity to a server."""
    server = mgr.get_server(server_id)
    if not server:
        raise HTTPException(404, "Server not found")

    ssh = _make_ssh_for_test(server)
    try:
        with ssh:
            result = ssh.run("echo ok && uname -a")
            return {"ok": True, "output": result.stdout}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _make_ssh_for_test(server: Server) -> SSHExecutor:
    password = decrypt(server.ssh_password_enc) if server.ssh_password_enc else ""
    jump = None

    profile = mgr.get_profile(server.profile_id)
    if profile and profile.install_mode == InstallMode.CASCADE and server.tier != ServerTier.RU:
        servers = mgr.list_servers(server.profile_id)
        s1 = next((s for s in servers if s.tier == ServerTier.RU), None)
        if not s1:
            raise HTTPException(400, "No RU server configured for jump access")

        s1_password = decrypt(s1.ssh_password_enc) if s1.ssh_password_enc else ""
        jump = SSHExecutor(
            host=s1.host,
            port=s1.ssh_port,
            user=s1.ssh_user,
            key_path=s1.ssh_key_path,
            password=s1_password,
        )

    return SSHExecutor(
        host=server.host,
        port=server.ssh_port,
        user=server.ssh_user,
        key_path=server.ssh_key_path,
        password=password,
        jump=jump,
    )
