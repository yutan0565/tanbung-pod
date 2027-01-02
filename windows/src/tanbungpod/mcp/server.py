"""v0 stdio MCP server exposing read tools and approval-gated write stubs."""

from __future__ import annotations

import json
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from tanbungpod import __version__
from tanbungpod.audit import AuditWriteError, verify_jsonl_chain
from tanbungpod.contracts import (
    McpResultEnvelope,
    McpToolSpec,
    load_mcp_tools,
)
from tanbungpod.daemon import DaemonConfig, TanbungpodDaemon
from tanbungpod.jobs import IdempotencyConflictError, JobNotFoundError

EXPOSED_READ_TOOLS: tuple[str, ...] = (
    "tanbungpod.status",
    "tanbungpod.pause_status",
    "tanbungpod.job_list",
    "tanbungpod.job_status",
    "lease.status",
    "audit.verify",
)

EXPOSED_WRITE_STUB_TOOLS: tuple[str, ...] = (
    "device.tap",
    "device.type",
    "device.key",
    "device.back",
    "device.open_app",
    "device.reply_notification",
    "device.swipe",
    "web.act",
)

DEFAULT_APPROVAL_TTL_SECONDS = 300
_CORP_TENANT_SCOPES: frozenset[str] = frozenset({"read", "web:read"})


class TanbungpodMcpGateway:
    """Thin v0 MCP gateway adapter delegating state and safety checks to TanbungpodDaemon."""

    def __init__(
        self,
        daemon: TanbungpodDaemon,
        *,
        tenant_id: str | None = None,
        session_id: str | None = None,
    ) -> None:
        self.daemon = daemon
        # Server determines tenant_id from authenticated/process context, never from args
        self.tenant_id = tenant_id or os.environ.get(
            "TANBUNGPOD_TENANT_ID", "antigravity-cli"
        )
        self.session_id = session_id or f"ses_{secrets.token_hex(8)}"

        catalog = load_mcp_tools()
        all_specs = {tool.name: tool for tool in catalog.tools}
        exposed_names = EXPOSED_READ_TOOLS + EXPOSED_WRITE_STUB_TOOLS
        self._tool_specs: dict[str, McpToolSpec] = {
            name: all_specs[name] for name in exposed_names if name in all_specs
        }
        self._validators: dict[str, Draft202012Validator] = {
            name: Draft202012Validator(spec.inputSchema, format_checker=FormatChecker())
            for name, spec in self._tool_specs.items()
        }

    def _allowed_for_tenant(self, spec: McpToolSpec) -> bool:
        if self.tenant_id == "antigravity-cli-corp":
            return set(spec.scopes).issubset(_CORP_TENANT_SCOPES)
        return True

    def list_tools(self) -> list[types.Tool]:
        return [
            types.Tool(
                name=spec.name,
                title=spec.title,
                description=spec.description,
                input_schema=spec.inputSchema,
            )
            for spec in self._tool_specs.values()
            if self._allowed_for_tenant(spec)
        ]

    def get_input_schema(self, name: str) -> dict[str, Any] | None:
        spec = self._tool_specs.get(name)
        return spec.inputSchema if spec is not None else None

    def call_tool(self, name: str, arguments: dict[str, Any] | None) -> McpResultEnvelope:
        started = time.monotonic()
        args = dict(arguments or {})

        spec = self._tool_specs.get(name)
        if spec is None:
            return McpResultEnvelope(
                request_status="rejected",
                ok=False,
                outcome=None,
                code="UNKNOWN_TOOL",
                hint="use only tools declared in protocol/mcp/tools.v1.json",
                request_retryable=False,
                job_retryable=False,
                retry_policy="none",
                data={"tool": name},
            )

        is_write = spec.kind == "write"
        default_outcome = "not_sent" if is_write else None

        # Step 1 of policy evaluation order: persistent Pause kill-switch
        pause = self.daemon.pause_state()
        if pause["paused"]:
            self._safe_audit_read_or_denied(
                tool=name, args=args, outcome="denied", started=started
            )
            return McpResultEnvelope(
                request_status="rejected",
                ok=False,
                outcome=default_outcome,
                code="SERVER_PAUSED",
                hint="hub is paused by owner (kill switch); do not retry",
                request_retryable=False,
                job_retryable=False,
                retry_policy="none",
                data={"paused": True, "reason": pause["reason"]},
            )

        # Tenant scope enforcement (hidden tools are still enforced on direct calls)
        if not self._allowed_for_tenant(spec):
            self._safe_audit_read_or_denied(
                tool=name, args=args, outcome="denied", started=started
            )
            return McpResultEnvelope(
                request_status="rejected",
                ok=False,
                outcome=default_outcome,
                code="SCOPE_REQUIRED",
                hint="tenant lacks required scope for this tool",
                request_retryable=False,
                job_retryable=False,
                retry_policy="none",
                data={"tool": name, "required_scopes": spec.scopes},
            )

        # Validate input arguments against protocol/mcp/tools.v1.json inputSchema
        validator = self._validators[name]
        schema_errors = sorted(validator.iter_errors(args), key=lambda e: list(e.path))
        if schema_errors:
            return McpResultEnvelope(
                request_status="rejected",
                ok=False,
                outcome=default_outcome,
                code="INVALID_ARGS",
                hint="arguments failed inputSchema validation",
                request_retryable=False,
                job_retryable=False,
                retry_policy="none",
                data={"tool": name, "error_count": len(schema_errors)},
            )

        if is_write:
            return self._handle_write_approval_gate(name, args, started)
        return self._handle_read_tool(name, args, started)

    def _safe_audit_read_or_denied(
        self,
        *,
        tool: str,
        args: dict[str, Any],
        outcome: str,
        started: float,
        job_id: str | None = None,
        approval_id: str | None = None,
    ) -> None:
        duration_ms = max(0, int((time.monotonic() - started) * 1000))
        try:
            self.daemon.audit.append(
                tenant_id=self.tenant_id,
                session_id=self.session_id,
                job_id=job_id,
                tool=tool,
                args=args,
                approval_id=approval_id,
                outcome=outcome,  # type: ignore[arg-type]
                duration_ms=duration_ms,
            )
        except AuditWriteError:
            # Read-only / denial audit errors are handled separately from fail-closed write path
            pass

    def _handle_read_tool(
        self, name: str, args: dict[str, Any], started: float
    ) -> McpResultEnvelope:
        if name == "tanbungpod.status":
            data = self.daemon.status(poll_device=False)
            self._safe_audit_read_or_denied(
                tool=name, args=args, outcome="read", started=started
            )
            return McpResultEnvelope(
                request_status="accepted",
                ok=True,
                outcome=None,
                code=None,
                request_retryable=True,
                job_retryable=False,
                retry_policy="safe",
                data=data,
            )

        if name == "tanbungpod.pause_status":
            data = self.daemon.pause_state()
            self._safe_audit_read_or_denied(
                tool=name, args=args, outcome="read", started=started
            )
            return McpResultEnvelope(
                request_status="accepted",
                ok=True,
                outcome=None,
                code=None,
                request_retryable=True,
                job_retryable=False,
                retry_policy="safe",
                data=data,
            )

        if name == "tanbungpod.job_list":
            jobs = self.daemon.jobs.list_jobs(
                tenant_id=self.tenant_id,
                state=args.get("state"),
                limit=int(args.get("limit", 20)),
            )
            self._safe_audit_read_or_denied(
                tool=name, args=args, outcome="read", started=started
            )
            return McpResultEnvelope(
                request_status="accepted",
                ok=True,
                outcome=None,
                code=None,
                request_retryable=True,
                job_retryable=False,
                retry_policy="safe",
                data={
                    "count": len(jobs),
                    "jobs": [j.model_dump(mode="json") for j in jobs],
                },
            )

        if name == "tanbungpod.job_status":
            try:
                job = self.daemon.jobs.get(
                    args["job_id"], tenant_id=self.tenant_id
                )
            except JobNotFoundError:
                return McpResultEnvelope(
                    request_status="rejected",
                    ok=False,
                    outcome=None,
                    code="NOT_FOUND",
                    hint="job_id not found for this tenant",
                    request_retryable=False,
                    job_retryable=False,
                    retry_policy="none",
                    data={},
                )
            self._safe_audit_read_or_denied(
                tool=name,
                args=args,
                outcome="read",
                started=started,
                job_id=job.id,
                approval_id=job.pendingApprovalId,
            )
            return McpResultEnvelope(
                request_status="accepted",
                ok=True,
                outcome=None,
                code=None,
                job_id=job.id,
                job_state=job.state,
                approval_id=job.pendingApprovalId,
                request_retryable=True,
                job_retryable=False,
                retry_policy="safe",
                data=job.model_dump(mode="json"),
            )

        if name == "lease.status":
            dev = self.daemon.devicemgr.status()
            self._safe_audit_read_or_denied(
                tool=name, args=args, outcome="read", started=started
            )
            return McpResultEnvelope(
                request_status="accepted",
                ok=True,
                outcome=None,
                code=None,
                request_retryable=True,
                job_retryable=False,
                retry_policy="safe",
                data={
                    "current_epoch": dev.current_lease_epoch,
                    "active_lease": (
                        dev.active_lease.model_dump(mode="json")
                        if dev.active_lease is not None
                        else None
                    ),
                },
            )

        if name == "audit.verify":
            res = verify_jsonl_chain(
                self.daemon.config.audit_jsonl_path,
                since_seq=args.get("since_seq"),
                until_seq=args.get("until_seq"),
            )
            self._safe_audit_read_or_denied(
                tool=name, args=args, outcome="read", started=started
            )
            return McpResultEnvelope(
                request_status="accepted",
                ok=True,
                outcome=None,
                code=None,
                request_retryable=True,
                job_retryable=False,
                retry_policy="safe",
                data=res.model_dump(mode="json"),
            )

        return McpResultEnvelope(
            request_status="rejected",
            ok=False,
            outcome=None,
            code="UNKNOWN_TOOL",
            request_retryable=False,
            job_retryable=False,
            retry_policy="none",
            data={"tool": name},
        )

    def _handle_write_approval_gate(
        self, name: str, args: dict[str, Any], started: float
    ) -> McpResultEnvelope:
        """v0 write stub: fail-closed audit + block with PENDING_APPROVAL (never executes)."""
        idem_key = str(args["idempotency_key"])
        # Hash arguments with daemon secret salt (raw args are never stored)
        params_for_hash = {k: v for k, v in args.items() if k != "idempotency_key"}
        args_hash = self.daemon.hash_args(params_for_hash)
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(seconds=DEFAULT_APPROVAL_TTL_SECONDS)

        try:
            job, created = self.daemon.jobs.submit(
                tenant_id=self.tenant_id,
                session_id=self.session_id,
                recipe=f"adhoc:{name}",
                idempotency_key=idem_key,
                params_hash=args_hash,
                expires_at=expires_at,
                now=now,
            )
        except IdempotencyConflictError:
            return McpResultEnvelope(
                request_status="rejected",
                ok=False,
                outcome="not_sent",
                code="IDEMPOTENCY_CONFLICT",
                hint="same idempotency_key reused with different arguments",
                request_retryable=False,
                job_retryable=False,
                retry_policy="none",
                data={"tool": name},
            )

        if not created:
            self.daemon.jobs.expire_waiting_jobs(now=now)
            job = self.daemon.jobs.get(job.id, tenant_id=self.tenant_id)
            if job.state in ("FAILED", "CANCELLED"):
                return McpResultEnvelope(
                    request_status="rejected",
                    ok=False,
                    outcome=job.outcome or "not_sent",
                    code=job.error.code if job.error else "JOB_STATE_CONFLICT",
                    job_id=job.id,
                    job_state=job.state,
                    approval_id=job.pendingApprovalId,
                    hint=(
                        "existing job for this idempotency_key is already terminal; "
                        "use a new idempotency_key if a fresh request is intended"
                    ),
                    request_retryable=False,
                    job_retryable=False,
                    retry_policy="none",
                    data={"tool": name},
                )
            if job.state == "COMPLETED":
                return McpResultEnvelope(
                    request_status="accepted",
                    ok=True,
                    outcome=job.outcome or "sent",
                    code=None,
                    job_id=job.id,
                    job_state=job.state,
                    approval_id=job.pendingApprovalId,
                    request_retryable=False,
                    job_retryable=False,
                    retry_policy="none",
                    data={"tool": name},
                )

        approval_id = job.pendingApprovalId or f"apr_{secrets.token_hex(8)}"

        # Fail-closed: audit record MUST succeed before accepting write gate state
        duration_ms = max(0, int((time.monotonic() - started) * 1000))
        try:
            self.daemon.audit.append(
                tenant_id=self.tenant_id,
                session_id=self.session_id,
                job_id=job.id,
                tool=name,
                args=params_for_hash,
                approval_id=approval_id,
                outcome="not_sent",
                duration_ms=duration_ms,
                ts=now,
            )
        except AuditWriteError:
            if created and job.state == "QUEUED":
                self.daemon.jobs.cancel(
                    job.id,
                    tenant_id=self.tenant_id,
                    reason="fail-closed: audit persistence unavailable",
                )
            return McpResultEnvelope(
                request_status="rejected",
                ok=False,
                outcome="not_sent",
                code="AUDIT_WRITE_FAILED",
                hint="audit storage unavailable; write action blocked (fail-closed)",
                request_retryable=False,
                job_retryable=False,
                retry_policy="none",
                data={"tool": name},
            )

        if created:
            self.daemon.jobs.transition(job.id, "RUNNING", now=now)
            job = self.daemon.jobs.transition(
                job.id,
                "WAITING_APPROVAL",
                state_reason=f"v0 write gate: '{name}' requires owner approval in PC local UI",
                pending_approval_id=approval_id,
                outcome="not_sent",
                expires_at=expires_at,
                now=now,
            )

        remaining = (
            max(0, int((job.expiresAt.astimezone(timezone.utc) - now).total_seconds()))
            if job.expiresAt is not None
            else DEFAULT_APPROVAL_TTL_SECONDS
        )
        return McpResultEnvelope(
            request_status="accepted",
            ok=True,
            outcome="not_sent",
            code="PENDING_APPROVAL",
            job_id=job.id,
            job_state=job.state,
            approval_id=job.pendingApprovalId or approval_id,
            hint="owner approval required in the PC local approval UI; poll approval.status",
            request_retryable=False,
            job_retryable=False,
            retry_policy="none",
            data={
                "tool": name,
                "expires_in_seconds": remaining,
            },
        )


def create_mcp_server(
    daemon: TanbungpodDaemon | None = None,
    *,
    tenant_id: str | None = None,
) -> tuple[Server, TanbungpodMcpGateway]:
    """Create the official MCP SDK Server wired to TanbungpodMcpGateway."""
    resolved_daemon = daemon or TanbungpodDaemon(DaemonConfig())
    gateway = TanbungpodMcpGateway(resolved_daemon, tenant_id=tenant_id)

    async def _on_list_tools(
        _ctx: Any, _params: types.PaginatedRequestParams | None
    ) -> types.ListToolsResult:
        return types.ListToolsResult(tools=gateway.list_tools())

    async def _on_call_tool(
        _ctx: Any, params: types.CallToolRequestParams
    ) -> types.CallToolResult:
        envelope = gateway.call_tool(params.name, params.arguments)
        payload = envelope.model_dump(mode="json")
        return types.CallToolResult(
            content=[
                types.TextContent(
                    type="text",
                    text=json.dumps(payload, ensure_ascii=False),
                )
            ],
            structured_content=payload,
            is_error=not envelope.ok,
        )

    server = Server(
        name="tanbungpod",
        version=__version__,
        title="tanbungpod PC Daemon MCP Gateway (v0)",
        description=(
            "Local stdio MCP gateway for tanbungpod. Read tools return hub state; "
            "write tools require owner approval in the PC local UI (PENDING_APPROVAL)."
        ),
        get_tool_input_schema=gateway.get_input_schema,
        on_list_tools=_on_list_tools,
        on_call_tool=_on_call_tool,
    )
    return server, gateway


async def run_stdio_server(
    daemon: TanbungpodDaemon | None = None,
    *,
    tenant_id: str | None = None,
) -> None:
    """Run the MCP server over stdio until EOF."""
    server, _gateway = create_mcp_server(daemon=daemon, tenant_id=tenant_id)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )
