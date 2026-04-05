"""Paramiko SSH wrapper with jump host support (tunnel through S1)."""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass
from pathlib import Path

import paramiko

logger = logging.getLogger(__name__)


@dataclass
class CommandResult:
    exit_code: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.exit_code == 0


class SSHExecutor:
    """SSH client that can optionally tunnel through a jump host."""

    def __init__(
        self,
        host: str,
        port: int = 22,
        user: str = "root",
        key_path: str = "",
        password: str = "",
        jump: "SSHExecutor | None" = None,
    ):
        self.host = host
        self.port = port
        self.user = user
        self.key_path = key_path
        self.password = password
        self.jump = jump
        self._client: paramiko.SSHClient | None = None

    # ------------------------------------------------------------------
    # Connection
    # ------------------------------------------------------------------

    def connect(self) -> None:
        """Open SSH connection, optionally via jump host."""
        if self._client is not None:
            return

        sock = None
        if self.jump is not None:
            self.jump.connect()
            transport = self.jump._client.get_transport()
            sock = transport.open_channel(
                "direct-tcpip",
                (self.host, self.port),
                ("127.0.0.1", 0),
            )

        self._client = paramiko.SSHClient()
        self._client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

        connect_kwargs: dict = {
            "hostname": self.host,
            "port": self.port,
            "username": self.user,
            "timeout": 30,
            "banner_timeout": 30,
        }
        if sock:
            connect_kwargs["sock"] = sock

        key_path = Path(self.key_path).expanduser() if self.key_path else None
        if key_path and key_path.exists():
            self.key_path = str(key_path)
            connect_kwargs["key_filename"] = self.key_path
        elif self.password:
            connect_kwargs["password"] = self.password
        elif key_path:
            raise ValueError(
                f"SSH key file not found: {key_path}. "
                "Specify an existing local private key path or set an SSH password."
            )
        else:
            raise ValueError(
                "SSH authentication is not configured. "
                "Specify an SSH password or a local private key path."
            )

        self._client.connect(**connect_kwargs)
        logger.info("SSH connected to %s:%s", self.host, self.port)

    def close(self) -> None:
        if self._client:
            self._client.close()
            self._client = None
        if self.jump:
            self.jump.close()

    def __enter__(self) -> "SSHExecutor":
        self.connect()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------

    def run(self, cmd: str, timeout: int = 120) -> CommandResult:
        """Execute a command and return result."""
        self.connect()
        logger.debug("SSH [%s] exec: %s", self.host, cmd)

        _, stdout, stderr = self._client.exec_command(cmd, timeout=timeout)
        exit_code = stdout.channel.recv_exit_status()
        out = stdout.read().decode(errors="replace")
        err = stderr.read().decode(errors="replace")

        return CommandResult(exit_code=exit_code, stdout=out.strip(), stderr=err.strip())

    def run_checked(self, cmd: str, timeout: int = 120) -> str:
        """Execute a command; raise on non-zero exit code."""
        result = self.run(cmd, timeout=timeout)
        if not result.ok:
            raise RuntimeError(
                f"Command failed on {self.host} (exit {result.exit_code}): "
                f"{result.stderr or result.stdout}"
            )
        return result.stdout

    # ------------------------------------------------------------------
    # File operations
    # ------------------------------------------------------------------

    def upload_bytes(self, data: bytes, remote_path: str) -> None:
        """Upload bytes to a remote file."""
        self.connect()
        sftp = self._client.open_sftp()
        try:
            with sftp.file(remote_path, "wb") as f:
                f.write(data)
            logger.info("Uploaded %d bytes to %s:%s", len(data), self.host, remote_path)
        finally:
            sftp.close()

    def upload_text(self, text: str, remote_path: str) -> None:
        """Upload text to a remote file (UTF-8)."""
        self.upload_bytes(text.encode("utf-8"), remote_path)

    def download_text(self, remote_path: str) -> str:
        """Download a remote file as text."""
        self.connect()
        sftp = self._client.open_sftp()
        try:
            with sftp.file(remote_path, "r") as f:
                return f.read().decode("utf-8")
        finally:
            sftp.close()

    def file_exists(self, remote_path: str) -> bool:
        """Check if a remote file exists."""
        result = self.run(f'test -f "{remote_path}" && echo yes || echo no')
        return result.stdout == "yes"

    def mkdir(self, remote_path: str) -> None:
        """Create remote directory recursively."""
        self.run_checked(f'mkdir -p "{remote_path}"')
