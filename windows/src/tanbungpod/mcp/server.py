"""v0 stdio MCP server wired to PolicyEngine, ApprovalStore, JobStore, and AuditLogger."""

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
from tanbungpod.approvals import ApprovalNotFoundError
from tanbungpod.audit import AuditWriteError, verify_jsonl_chain
from tanbungpod.contracts import (
    McpResultEnvelope,
    McpToolSpec,
    load_mcp_tools,
)
from tanbungpod.daemon import DaemonConfig, TanbungpodDaemon
from tanbungpod.jobs import IdempotencyConflictError, JobNotFoundError, JobStateError
from tanbungpod.policy import PolicyContext

EXPOSED_READ_TOOLS: tuple[str, ...] = (
    "tanbungpod.status",
    "tanbungpod.pause_status",
    "tanbungpod.job_list",
    "tanbungpod.job_status",
    "tanbungpod.job_result",
    "tanbungpod.job_cancel",
    "policy.status",
    "approval.status",
    "approval.list",
    "worker.status",
    "lease.status",
    "audit.query",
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

_SENSITIVE_WRITE_TOOLS: frozenset[str] = frozenset(
    {"device.reply_notification", "web.act"}
)


class TanbungpodMcpGateway:
    """Thin v0 MCP gateway delegating policy, approval, job, and audit logic to TanbungpodDaemon."""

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

    def list_tools(self) -> list[types.Tool]:
        visible = self.daemon.policy.visible_tools(
            self.tenant_id, list(self._tool_specs.values())
        )
        return [
            types.Tool(
                name=spec.name,
                title=spec.title,
                description=spec.description,
                input_schema=spec.inputSchema,
            )
            for spec in visible
        ]

    def get_input_schema(self, name: str) -> dict[str, Any] | None:
        spec = self._tool_specs.get(name)
        return spec.inputSchema if spec is not None else None

    def _build_policy_context(
        self, spec: McpToolSpec, args: dict[str, Any]
    ) -> PolicyContext:
        is_write = spec.kind == "write"
        service: str | None = None
        action: str | None = None
        package: str | None = None
        if is_write:
            service = "v0-web-write" if spec.name == "web.act" else "v0-device-write"
            action = "act"
            if spec.name == "device.open_app" and isinstance(args.get("package"), str):
                package = args["package"]

        static_scopes = [s for s in spec.scopes if "<" not in s]
        return PolicyContext(
            tenant_id=self.tenant_id,
            tool_name=spec.name,
            required_scopes=static_scopes,
            category=spec.kind,
            service=service,
            action=action,
            package=package,
            is_device_action=is_write and spec.name.startswith("device."),
        )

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

        # Evaluate PolicyEngine (Pause -> tenant/revoked -> rate limit -> scopes -> denied -> protectedApps -> action)
        pause = self.daemon.pause_state()
        ctx = self._build_policy_context(spec, args)
        eval_res = self.daemon.policy.evaluate(ctx, paused=pause["paused"])
        if eval_res.code is not None and eval_res.code != "PENDING_APPROVAL":
            self._safe_audit_read_or_denied(
                tool=name, args=args, outcome="denied", started=started
            )
            return McpResultEnvelope(
                request_status="rejected",
                ok=False,
                outcome=default_outcome,
                code=eval_res.code,
                hint=eval_res.reason,
                request_retryable=False,
                job_retryable=False,
                retry_policy="none",
                data={"tool": name, "policy_version": eval_res.policy_version},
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
            return self._handle_write_approval_gate(
                name, args, started, policy_version=eval_res.policy_version
            )
        return self._handle_read_or_job_tool(name, args, started)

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
            pass

    def _handle_read_or_job_tool(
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

        if name == "policy.status":
            data = self.daemon.policy.summary_for_tenant(self.tenant_id)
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

        if name == "worker.status":
            dev = self.daemon.devicemgr.status()
            data = {
                "device_bridge": dev.model_dump(mode="json"),
                "browser_worker": {"connected": False, "implemented": False},
            }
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

        if name in ("tanbungpod.job_status", "tanbungpod.job_result"):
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
                outcome=job.outcome if name == "tanbungpod.job_result" else None,
                code=None,
                job_id=job.id,
                job_state=job.state,
                approval_id=job.pendingApprovalId,
                request_retryable=True,
                job_retryable=False,
                retry_policy="safe",
                data=job.model_dump(mode="json"),
            )

        if name == "tanbungpod.job_cancel":
            try:
                cancelled = self.daemon.jobs.cancel(
                    args["job_id"],
                    tenant_id=self.tenant_id,
                    reason=args.get("reason"),
                )
            except JobNotFoundError:
                return McpResultEnvelope(
                    request_status="rejected",
                    ok=False,
                    outcome="not_sent",
                    code="NOT_FOUND",
                    hint="job_id not found for this tenant",
                    request_retryable=False,
                    job_retryable=False,
                    retry_policy="none",
                    data={},
                )
            except JobStateError:
                return McpResultEnvelope(
                    request_status="rejected",
                    ok=False,
                    outcome="not_sent",
                    code="JOB_STATE_CONFLICT",
                    hint="job is already in a terminal state",
                    request_retryable=False,
                    job_retryable=False,
                    retry_policy="none",
                    data={},
                )
            self._safe_audit_read_or_denied(
                tool=name,
                args={"job_id": cancelled.id},
                outcome="not_sent",
                started=started,
                job_id=cancelled.id,
                approval_id=cancelled.pendingApprovalId,
            )
            return McpResultEnvelope(
                request_status="accepted",
                ok=True,
                outcome="not_sent",
                code=None,
                job_id=cancelled.id,
                job_state=cancelled.state,
                approval_id=cancelled.pendingApprovalId,
                request_retryable=False,
                job_retryable=False,
                retry_policy="none",
                data=cancelled.model_dump(mode="json"),
            )

        if name == "approval.status":
            self.daemon.approvals.expire_pending()
            try:
                if args.get("approval_id"):
                    apr = self.daemon.approvals.get(
                        args["approval_id"], tenant_id=self.tenant_id
                    )
                else:
                    apr = self.daemon.approvals.get_by_job(
                        args["job_id"], tenant_id=self.tenant_id
                    )
            except ApprovalNotFoundError:
                return McpResultEnvelope(
                    request_status="rejected",
                    ok=False,
                    outcome=None,
                    code="NOT_FOUND",
                    hint="approval not found for this tenant",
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
                job_id=apr.jobId,
                approval_id=apr.id,
            )
            return McpResultEnvelope(
                request_status="accepted",
                ok=True,
                outcome=None,
                code=None,
                job_id=apr.jobId,
                approval_id=apr.id,
                request_retryable=True,
                job_retryable=False,
                retry_policy="safe",
                data=apr.model_dump(mode="json"),
            )

        if name == "approval.list":
            self.daemon.approvals.expire_pending()
            items = self.daemon.approvals.list_approvals(
                tenant_id=self.tenant_id,
                status=args.get("status"),
                limit=int(args.get("limit", 10)),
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
                    "count": len(items),
                    "approvals": [item.model_dump(mode="json") for item in items],
                },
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

        if name == "audit.query":
            since_dt = (
                datetime.fromisoformat(args["since"]) if args.get("since") else None
            )
            until_dt = (
                datetime.fromisoformat(args["until"]) if args.get("until") else None
            )
            records = self.daemon.audit.query(
                tenant_id=self.tenant_id,
                job_id=args.get("job_id"),
                tool=args.get("tool"),
                since=since_dt,
                until=until_dt,
                limit=int(args.get("limit", 50)),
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
                    "count": len(records),
                    "records": [r.model_dump(mode="json") for r in records],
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
        self,
        name: str,
        args: dict[str, Any],
        started: float,
        *,
        policy_version: int,
    ) -> McpResultEnvelope:
        """Fail-closed audit + persist ApprovalRecord + pause at WAITING_APPROVAL."""
        idem_key = str(args["idempotency_key"])
        params_for_hash = {k: v for k, v in args.items() if k != "idempotency_key"}
        args_hash = self.daemon.hash_args(params_for_hash)
        now = datetime.now(timezone.utc)
        ttl_seconds = self.daemon.policy.policy.defaults.approvalTtlSeconds
        expires_at = now + timedelta(seconds=ttl_seconds)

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
            self.daemon.approvals.expire_pending(now=now)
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
            target_ref = (
                str(args["package"])
                if name == "device.open_app" and isinstance(args.get("package"), str)
                else name
            )
            screen_hash = (
                str(args["expected_screen_hash"])
                if isinstance(args.get("expected_screen_hash"), str)
                else None
            )
            self.daemon.approvals.create_pending(
                approval_id=approval_id,
                job_id=job.id,
                tenant_id=self.tenant_id,
                session_id=self.session_id,
                step_index=0,
                action=name,
                target=f"write action '{name}'",
                args_hash=args_hash,
                policy_version=policy_version,
                target_ref=target_ref,
                screen_hash=screen_hash,
                summary=f"Owner approval required before executing {name}",
                risk="sensitive" if name in _SENSITIVE_WRITE_TOOLS else "normal",
                ttl_seconds=ttl_seconds,
                now=now,
            )
            self.daemon.jobs.transition(job.id, "RUNNING", now=now)
            job = self.daemon.jobs.transition(
                job.id,
                "WAITING_APPROVAL",
                state_reason=f"policy gate: '{name}' requires owner approval in PC local UI",
                pending_approval_id=approval_id,
                outcome="not_sent",
                expires_at=expires_at,
                now=now,
            )

        remaining = (
            max(0, int((job.expiresAt.astimezone(timezone.utc) - now).total_seconds()))
            if job.expiresAt is not None
            else ttl_seconds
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
