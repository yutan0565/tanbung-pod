"""PC-local 127.0.0.1 Approval UI server (strictly loopback-only, never exposed via MCP)."""

from __future__ import annotations

import hmac
import html
import json
import threading
from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from tanbungpod.approvals.store import ApprovalError, ApprovalStore
from tanbungpod.contracts import ApprovalDecisionRequest, ApprovalRecord

TOKEN_HEADER = "X-Tanbungpod-Token"
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})

DecisionCallback = Callable[[ApprovalDecisionRequest], tuple[ApprovalRecord, str | None]]


def _render_html(approvals: list[ApprovalRecord], token: str) -> str:
    rows: list[str] = []
    esc_token = html.escape(token, quote=True)
    for apr in approvals:
        badge = "SENSITIVE" if apr.risk == "sensitive" else "normal"
        rows.append(
            "<div class='card'>"
            f"<h3>{html.escape(apr.action)} <span class='badge {html.escape(apr.risk)}'>{badge}</span></h3>"
            f"<p><strong>ID:</strong> {html.escape(apr.id)} · <strong>Job:</strong> {html.escape(apr.jobId)}</p>"
            f"<p><strong>Tenant:</strong> {html.escape(apr.tenantId)} · <strong>Target:</strong> {html.escape(apr.target)}</p>"
            f"<p><strong>Summary:</strong> {html.escape(apr.summary)}</p>"
            f"<p><strong>argsHash:</strong> <code>{html.escape(apr.argsHash[:16])}...</code> · "
            f"<strong>Expires:</strong> {html.escape(apr.expiresAt.isoformat())}</p>"
            "<form method='post' action='/api/approvals/decide' class='actions'>"
            f"<input type='hidden' name='token' value='{esc_token}'/>"
            f"<input type='hidden' name='approvalId' value='{html.escape(apr.id, quote=True)}'/>"
            "<button type='submit' name='decision' value='approve' class='approve'>Approve (1-use)</button>"
            "<button type='submit' name='decision' value='deny' class='deny'>Deny</button>"
            "</form>"
            "</div>"
        )
    body = "".join(rows) if rows else "<p class='empty'>No pending approvals.</p>"
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'/>"
        "<title>tanbungpod Local Approval UI</title>"
        "<style>"
        "body{font-family:system-ui,sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem;background:#0f172a;color:#e2e8f0;}"
        ".card{background:#1e293b;border:1px solid #334155;border-radius:10px;padding:1rem 1.25rem;margin-bottom:1rem;}"
        ".badge{font-size:0.75rem;padding:2px 8px;border-radius:999px;background:#334155;margin-left:0.5rem;}"
        ".badge.sensitive{background:#991b1b;color:#fecaca;}"
        ".actions{display:flex;gap:0.75rem;margin-top:0.75rem;}"
        "button{padding:0.5rem 1rem;border:none;border-radius:6px;cursor:pointer;font-weight:600;}"
        ".approve{background:#16a34a;color:#fff;} .deny{background:#dc2626;color:#fff;}"
        ".empty{color:#94a3b8;}"
        "</style></head><body>"
        "<h1>tanbungpod Local Approval UI (127.0.0.1)</h1>"
        "<p>Owner decisions happen strictly on this local UI and are never exposed via MCP.</p>"
        f"{body}</body></html>"
    )


class LocalApprovalServer:
    """Loopback-only HTTP server for owner approval decisions."""

    def __init__(
        self,
        store: ApprovalStore,
        *,
        launch_token: str,
        on_decision: DecisionCallback | None = None,
        host: str = "127.0.0.1",
        port: int = 0,
    ) -> None:
        if host not in _LOOPBACK_HOSTS:
            raise ValueError(f"Approval UI must bind loopback only, got '{host}'")
        if not launch_token:
            raise ValueError("launch_token must be non-empty")
        self._store = store
        self._launch_token = launch_token
        self._on_decision: DecisionCallback = on_decision or store.decide
        self._host = host
        self._port = port
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def address(self) -> tuple[str, int] | None:
        if self._server is None:
            return None
        host, port = self._server.server_address[:2]
        return str(host), int(port)

    def start(self) -> tuple[str, int]:
        if self._server is not None:
            assert self.address is not None
            return self.address
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _send_security_headers(self) -> None:
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'",
                )
                self.send_header("Cache-Control", "no-store")

            def _send_json(self, status: int, payload: dict[str, Any]) -> None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self._send_security_headers()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _send_html(self, status: int, body: str) -> None:
                raw = body.encode("utf-8")
                self.send_response(status)
                self._send_security_headers()
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _check_token(self, supplied: str | None) -> bool:
                return bool(supplied) and hmac.compare_digest(
                    supplied, parent._launch_token
                )

            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                query = parse_qs(parsed.query)
                header_token = self.headers.get(TOKEN_HEADER)
                query_token = query.get("token", [None])[0]

                if parsed.path == "/":
                    if not (
                        self._check_token(header_token)
                        or self._check_token(query_token)
                    ):
                        self._send_json(
                            HTTPStatus.UNAUTHORIZED,
                            {"ok": False, "code": "AUTH_FAILED"},
                        )
                        return
                    parent._store.expire_pending()
                    pending = parent._store.list_approvals(status="PENDING", limit=50)
                    self._send_html(
                        HTTPStatus.OK, _render_html(pending, parent._launch_token)
                    )
                    return

                if parsed.path == "/api/approvals":
                    if not self._check_token(header_token):
                        self._send_json(
                            HTTPStatus.UNAUTHORIZED,
                            {"ok": False, "code": "AUTH_FAILED"},
                        )
                        return
                    parent._store.expire_pending()
                    status_filter = query.get("status", [None])[0]
                    items = parent._store.list_approvals(
                        status=status_filter,  # type: ignore[arg-type]
                        limit=50,
                    )
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "approvals": [
                                item.model_dump(mode="json") for item in items
                            ],
                        },
                    )
                    return

                self._send_json(
                    HTTPStatus.NOT_FOUND, {"ok": False, "code": "NOT_FOUND"}
                )

            def do_POST(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                if parsed.path != "/api/approvals/decide":
                    self._send_json(
                        HTTPStatus.NOT_FOUND, {"ok": False, "code": "NOT_FOUND"}
                    )
                    return

                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 16384:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST, {"ok": False, "code": "INVALID_ARGS"}
                    )
                    return

                raw_body = self.rfile.read(length).decode("utf-8", errors="replace")
                content_type = (self.headers.get("Content-Type") or "").lower()
                header_token = self.headers.get(TOKEN_HEADER)
                form_token: str | None = None

                try:
                    if "application/json" in content_type:
                        data = json.loads(raw_body)
                    else:
                        form = parse_qs(raw_body)
                        form_token = form.get("token", [None])[0]
                        data = {
                            "approvalId": form.get("approvalId", [""])[0],
                            "decision": form.get("decision", [""])[0],
                        }
                        if form.get("reason"):
                            data["reason"] = form["reason"][0]
                except ValueError:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST, {"ok": False, "code": "INVALID_ARGS"}
                    )
                    return

                if not (
                    self._check_token(header_token) or self._check_token(form_token)
                ):
                    self._send_json(
                        HTTPStatus.UNAUTHORIZED,
                        {"ok": False, "code": "AUTH_FAILED"},
                    )
                    return

                try:
                    req = ApprovalDecisionRequest.model_validate(data)
                except Exception:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST, {"ok": False, "code": "INVALID_ARGS"}
                    )
                    return

                try:
                    record, _raw_token = parent._on_decision(req)
                except ApprovalError as exc:
                    status_code = (
                        HTTPStatus.NOT_FOUND
                        if exc.code == "NOT_FOUND"
                        else HTTPStatus.GONE
                        if exc.code == "APPROVAL_EXPIRED"
                        else HTTPStatus.CONFLICT
                    )
                    self._send_json(
                        status_code,
                        {"ok": False, "code": exc.code, "message": str(exc)},
                    )
                    return

                # Never expose raw one-time token in HTTP response body
                self._send_json(
                    HTTPStatus.OK,
                    {"ok": True, "approval": record.model_dump(mode="json")},
                )

        server = ThreadingHTTPServer((self._host, self._port), _Handler)
        self._server = server
        thread = threading.Thread(
            target=server.serve_forever,
            name="tanbungpod-local-approval-ui",
            daemon=True,
        )
        thread.start()
        self._thread = thread
        assert self.address is not None
        return self.address

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
