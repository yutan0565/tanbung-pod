"""TanbungpodDaemon service skeleton with loopback-only secret-token IPC."""

from __future__ import annotations

import hmac
import json
import threading
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from tanbungpod import __version__
from tanbungpod.audit import AuditLogger, hmac_args_hash, verify_jsonl_chain
from tanbungpod.daemon.config import DaemonConfig
from tanbungpod.devicemgr import AdbRunner, DeviceManager
from tanbungpod.jobs import JobStore

IPC_TOKEN_HEADER = "X-Tanbungpod-Token"


class TanbungpodDaemon:
    """PC daemon orchestrator (v0 skeleton): jobs, audit, devicemgr, kill-switch, loopback IPC."""

    def __init__(
        self,
        config: DaemonConfig | None = None,
        *,
        adb_runner: AdbRunner | None = None,
    ) -> None:
        self.config = config or DaemonConfig()
        self.config.data_dir.mkdir(parents=True, exist_ok=True)
        self._salt = self.config.ensure_secret_salt()
        self.jobs = JobStore(self.config.jobs_db_path)
        self.audit = AuditLogger(
            self.config.audit_jsonl_path,
            secret_salt=self._salt,
            index_db_path=self.config.audit_index_db_path,
            anchor_path=self.config.audit_anchor_path,
        )
        self.devicemgr = DeviceManager(
            adb_binary=self.config.adb_binary,
            preferred_serial=self.config.preferred_serial,
            adb_runner=adb_runner,
        )
        self._launch_token = self.config.generate_launch_token()
        self._server: ThreadingHTTPServer | None = None
        self._server_thread: threading.Thread | None = None
        self._started_at: datetime | None = None

    def hash_args(self, args: Any) -> str:
        """Return HMAC-SHA256 hex digest of canonical args using daemon secret salt."""
        return hmac_args_hash(self._salt, args)

    @property
    def launch_token(self) -> str:
        """Per-launch ephemeral secret token required for loopback IPC calls."""
        return self._launch_token

    @property
    def ipc_address(self) -> tuple[str, int] | None:
        if self._server is None:
            return None
        host, port = self._server.server_address[:2]
        return str(host), int(port)

    def pause_state(self) -> dict[str, Any]:
        """Read persistent kill-switch pause state (survives reboot)."""
        path = self.config.pause_flag_path
        if not path.exists():
            return {"paused": False, "reason": None, "updated_at": None}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return {
                "paused": bool(data.get("paused", False)),
                "reason": data.get("reason"),
                "updated_at": data.get("updated_at"),
            }
        except (OSError, ValueError):
            # Fail-closed: unreadable pause flag is treated as paused
            return {"paused": True, "reason": "unreadable pause flag (fail-closed)", "updated_at": None}

    def set_paused(self, paused: bool, *, reason: str | None = None) -> dict[str, Any]:
        """Persist local kill-switch state (local daemon/tray only; never exposed via MCP)."""
        state = {
            "paused": paused,
            "reason": reason,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        self.config.pause_flag_path.parent.mkdir(parents=True, exist_ok=True)
        self.config.pause_flag_path.write_text(
            json.dumps(state, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return state

    def status(self, *, poll_device: bool = False) -> dict[str, Any]:
        """Return non-sensitive hub status snapshot."""
        dev_status = (
            self.devicemgr.poll_once() if poll_device else self.devicemgr.status()
        )
        pause = self.pause_state()
        audit_check = verify_jsonl_chain(self.config.audit_jsonl_path)
        return {
            "service": "tanbungpod",
            "version": __version__,
            "paused": pause["paused"],
            "pause_reason": pause["reason"],
            "started_at": self._started_at.isoformat() if self._started_at else None,
            "device": dev_status.model_dump(mode="json"),
            "jobs": {
                "counts_by_state": self.jobs.count_by_state(),
            },
            "audit": {
                "ok": audit_check.ok,
                "total_records": audit_check.total_records,
                "last_seq": audit_check.last_seq,
            },
            "ipc": {
                "running": self._server is not None,
                "host": self.ipc_address[0] if self.ipc_address else None,
                "port": self.ipc_address[1] if self.ipc_address else None,
            },
        }

    def start(self, *, start_ipc: bool = True) -> list[str]:
        """Start daemon: mark stale RUNNING jobs INTERRUPTED and optionally bind loopback IPC."""
        self._started_at = datetime.now(timezone.utc)
        interrupted = self.jobs.mark_interrupted_on_startup()
        if start_ipc and self._server is None:
            self._start_ipc_server()
        return [j.id for j in interrupted]

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._server_thread is not None:
            self._server_thread.join(timeout=2.0)
            self._server_thread = None

    def _start_ipc_server(self) -> None:
        daemon = self

        class _LoopbackHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _authorized(self) -> bool:
                supplied = self.headers.get(IPC_TOKEN_HEADER, "")
                return bool(supplied) and hmac.compare_digest(
                    supplied, daemon._launch_token
                )

            def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status_code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:  # noqa: N802
                if not self._authorized():
                    self._send_json(
                        HTTPStatus.UNAUTHORIZED,
                        {"ok": False, "code": "AUTH_FAILED"},
                    )
                    return
                if self.path == "/status":
                    self._send_json(HTTPStatus.OK, daemon.status(poll_device=False))
                    return
                if self.path == "/jobs":
                    jobs = [j.model_dump(mode="json") for j in daemon.jobs.list_jobs()]
                    self._send_json(HTTPStatus.OK, {"jobs": jobs})
                    return
                self._send_json(
                    HTTPStatus.NOT_FOUND, {"ok": False, "code": "NOT_FOUND"}
                )

        server = ThreadingHTTPServer(
            (self.config.ipc_host, self.config.ipc_port), _LoopbackHandler
        )
        self._server = server
        thread = threading.Thread(
            target=server.serve_forever,
            name="tanbungpod-loopback-ipc",
            daemon=True,
        )
        thread.start()
        self._server_thread = thread
