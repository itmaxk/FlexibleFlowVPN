"""API: Server CRUD and SSH test."""

from fastapi import APIRouter, HTTPException

from app.models.server import Server, ServerCreate, ServerUpdate
from app.services import server_manager as mgr
from app.services.crypto import decrypt
from app.services.ssh_executor import SSHExecutor

router = APIRouter(prefix="/api/servers", tags=["servers"])


@router.get("", response_model=list[Server])
def list_servers(profile_id: int):
    return mgr.list_servers(profile_id)


@router.post("", response_model=Server, status_code=201)
def create_server(data: ServerCreate):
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

    password = decrypt(server.ssh_password_enc) if server.ssh_password_enc else ""
    ssh = SSHExecutor(
        host=server.host,
        port=server.ssh_port,
        user=server.ssh_user,
        key_path=server.ssh_key_path,
        password=password,
    )
    try:
        with ssh:
            result = ssh.run("echo ok && uname -a")
            return {"ok": True, "output": result.stdout}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
