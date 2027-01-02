"""Daemon runtime configuration — keeps all private state outside the repository."""

from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

_ALLOWED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


def default_data_dir() -> Path:
    """Return platform-appropriate runtime data directory outside the repository."""
    env_dir = os.environ.get("TANBUNGPOD_DATA_DIR")
    if env_dir:
        return Path(env_dir).expanduser().resolve()

    if sys.platform.startswith("win"):
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return (Path(local_app_data) / "tanbungpod").resolve()
        return (Path.home() / "AppData" / "Local" / "tanbungpod").resolve()

    xdg_data = os.environ.get("XDG_DATA_HOME")
    if xdg_data:
        return (Path(xdg_data) / "tanbungpod").resolve()
    return (Path.home() / ".local" / "share" / "tanbungpod").resolve()


class DaemonConfig(BaseModel):
    """Runtime settings for TanbungpodDaemon (strictly loopback-only IPC)."""

    data_dir: Path = Field(default_factory=default_data_dir)
    ipc_host: str = "127.0.0.1"
    ipc_port: int = Field(default=0, ge=0, le=65535)
    adb_binary: str = "adb"
    preferred_serial: str | None = None
    approval_ui_port: int = Field(default=0, ge=0, le=65535)

    @field_validator("ipc_host")
    @classmethod
    def _validate_loopback_only(cls, value: str) -> str:
        if value not in _ALLOWED_LOOPBACK_HOSTS:
            raise ValueError(
                f"IPC host must be loopback-only ({sorted(_ALLOWED_LOOPBACK_HOSTS)}), got '{value}'"
            )
        return value

    @property
    def jobs_db_path(self) -> Path:
        return self.data_dir / "state" / "jobs.db"

    @property
    def approvals_db_path(self) -> Path:
        return self.data_dir / "state" / "approvals.db"

    @property
    def policy_yaml_path(self) -> Path:
        return self.data_dir / "policy" / "policy.yaml"

    @property
    def audit_jsonl_path(self) -> Path:
        return self.data_dir / "audit" / "audit.jsonl"

    @property
    def audit_index_db_path(self) -> Path:
        return self.data_dir / "audit" / "audit.index.db"

    @property
    def audit_anchor_path(self) -> Path:
        return self.data_dir / "audit" / "audit.anchor.json"

    @property
    def salt_path(self) -> Path:
        return self.data_dir / "state" / "audit_hmac.salt"

    @property
    def pause_flag_path(self) -> Path:
        return self.data_dir / "state" / "paused.json"

    @property
    def revoked_flag_path(self) -> Path:
        return self.data_dir / "state" / "revoked.json"

    def ensure_secret_salt(self) -> bytes:
        """Load or generate a 32-byte per-host HMAC salt stored outside the repo."""
        self.salt_path.parent.mkdir(parents=True, exist_ok=True)
        if self.salt_path.exists():
            raw = self.salt_path.read_bytes()
            if len(raw) >= 16:
                return raw
        salt = secrets.token_bytes(32)
        self.salt_path.write_bytes(salt)
        if not sys.platform.startswith("win"):
            os.chmod(self.salt_path, 0o600)
        return salt

    @staticmethod
    def generate_launch_token() -> str:
        """Generate an ephemeral per-launch secret token for loopback IPC."""
        return secrets.token_hex(32)
