"""End-to-end stdio MCP handshake and tool contract tests."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from tanbungpod.audit import verify_jsonl_chain
from tanbungpod.contracts import McpResultEnvelope
from tanbungpod.daemon import DaemonConfig, TanbungpodDaemon
from tanbungpod.mcp import TanbungpodMcpGateway


@pytest.mark.asyncio
async def test_mcp_stdio_handshake_status_and_write_approval_block(
    tmp_path: Path,
) -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "tanbungpod.mcp", "--data-dir", str(tmp_path)],
    )
    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            init = await session.initialize()
            assert init.server_info.name == "tanbungpod"

            listed = await session.list_tools()
            names = {tool.name for tool in listed.tools}
            assert "tanbungpod.status" in names
            assert "device.tap" in names
            assert "approval.decide" not in names
            assert "approval.approve" not in names

            # 1. Read tool: tanbungpod.status
            status_res = await session.call_tool("tanbungpod.status", {})
            assert status_res.is_error is False
            status_env = McpResultEnvelope.model_validate_json(
                status_res.content[0].text
            )
            assert status_env.request_status == "accepted"
            assert status_env.ok is True
            assert status_env.outcome is None
            assert status_env.data["service"] == "tanbungpod"
            assert status_env.data["paused"] is False

            # 2. Write tool: device.tap must block with PENDING_APPROVAL (not_sent)
            tap_res = await session.call_tool(
                "device.tap",
                {"x": 120, "y": 340, "idempotency_key": "tap_stdio_test_01"},
            )
            assert tap_res.is_error is False
            tap_env = McpResultEnvelope.model_validate_json(tap_res.content[0].text)
            assert tap_env.request_status == "accepted"
            assert tap_env.ok is True
            assert tap_env.outcome == "not_sent"
            assert tap_env.code == "PENDING_APPROVAL"
            assert tap_env.job_state == "WAITING_APPROVAL"
            assert tap_env.approval_id is not None and tap_env.approval_id.startswith("apr_")
            assert tap_env.request_retryable is False
            assert tap_env.retry_policy == "none"

            # 3. Same idempotency_key + same args returns existing job/approval
            dup_res = await session.call_tool(
                "device.tap",
                {"x": 120, "y": 340, "idempotency_key": "tap_stdio_test_01"},
            )
            dup_env = McpResultEnvelope.model_validate_json(dup_res.content[0].text)
            assert dup_env.job_id == tap_env.job_id
            assert dup_env.approval_id == tap_env.approval_id

            # 4. Same idempotency_key + different args returns IDEMPOTENCY_CONFLICT
            conflict_res = await session.call_tool(
                "device.tap",
                {"x": 999, "y": 111, "idempotency_key": "tap_stdio_test_01"},
            )
            assert conflict_res.is_error is True
            conflict_env = McpResultEnvelope.model_validate_json(
                conflict_res.content[0].text
            )
            assert conflict_env.request_status == "rejected"
            assert conflict_env.outcome == "not_sent"
            assert conflict_env.code == "IDEMPOTENCY_CONFLICT"

            # 5. Job status query shows WAITING_APPROVAL
            assert tap_env.job_id is not None
            job_res = await session.call_tool(
                "tanbungpod.job_status", {"job_id": tap_env.job_id}
            )
            job_env = McpResultEnvelope.model_validate_json(job_res.content[0].text)
            assert job_env.ok is True
            assert job_env.job_state == "WAITING_APPROVAL"

            # 6. Write call with distinctive target label must not leak raw args to audit
            label_res = await session.call_tool(
                "device.tap",
                {
                    "target": {"text": "never-log-target-label"},
                    "idempotency_key": "tap_stdio_label_01",
                },
            )
            assert label_res.is_error is False
            label_env = McpResultEnvelope.model_validate_json(
                label_res.content[0].text
            )
            assert label_env.code == "PENDING_APPROVAL"

            # 7. Unknown / forbidden tool returns UNKNOWN_TOOL
            unknown_res = await session.call_tool("approval.decide", {})
            assert unknown_res.is_error is True
            unknown_env = McpResultEnvelope.model_validate_json(
                unknown_res.content[0].text
            )
            assert unknown_env.code == "UNKNOWN_TOOL"

    # Verify persisted audit chain integrity and zero raw args leaked
    audit_path = tmp_path / "audit" / "audit.jsonl"
    check = verify_jsonl_chain(audit_path)
    assert check.ok is True
    assert check.total_records >= 4
    raw_audit = audit_path.read_text(encoding="utf-8")
    assert "tap_stdio_test_01" not in raw_audit
    assert "tap_stdio_label_01" not in raw_audit
    assert "never-log-target-label" not in raw_audit


def test_mcp_gateway_pause_kill_switch_and_fail_closed_audit(tmp_path: Path) -> None:
    daemon = TanbungpodDaemon(DaemonConfig(data_dir=tmp_path))
    gw = TanbungpodMcpGateway(daemon)

    # Pause kill-switch rejects all tools with SERVER_PAUSED
    daemon.set_paused(True, reason="owner pause test")
    paused_env = gw.call_tool("tanbungpod.status", {})
    assert paused_env.request_status == "rejected"
    assert paused_env.ok is False
    assert paused_env.code == "SERVER_PAUSED"

    # Unpause and simulate broken audit path -> write fails closed with AUDIT_WRITE_FAILED
    daemon.set_paused(False, reason="resumed")
    broken = tmp_path / "audit-broken-dir"
    broken.mkdir()
    daemon.audit._jsonl_path = broken  # type: ignore[attr-defined]

    failed_write = gw.call_tool(
        "device.type",
        {"text": "secret-should-not-log", "idempotency_key": "type_failclosed_01"},
    )
    assert failed_write.request_status == "rejected"
    assert failed_write.ok is False
    assert failed_write.outcome == "not_sent"
    assert failed_write.code == "AUDIT_WRITE_FAILED"
    assert "secret-should-not-log" not in json.dumps(failed_write.model_dump(mode="json"))


def test_mcp_gateway_terminal_idempotency_returns_rejected(tmp_path: Path) -> None:
    daemon = TanbungpodDaemon(DaemonConfig(data_dir=tmp_path))
    gw = TanbungpodMcpGateway(daemon)

    first = gw.call_tool(
        "device.tap",
        {"x": 10, "y": 20, "idempotency_key": "tap_terminal_0001"},
    )
    assert first.code == "PENDING_APPROVAL"
    assert first.job_id is not None

    # Cancel the pending job, then resubmit with same idempotency_key
    daemon.jobs.cancel(first.job_id, tenant_id=gw.tenant_id, reason="cancelled by owner")
    after_cancel = gw.call_tool(
        "device.tap",
        {"x": 10, "y": 20, "idempotency_key": "tap_terminal_0001"},
    )
    assert after_cancel.request_status == "rejected"
    assert after_cancel.ok is False
    assert after_cancel.code == "JOB_STATE_CONFLICT"
    assert after_cancel.job_state == "CANCELLED"


def test_mcp_gateway_corp_tenant_scopes_hide_and_block_restricted_tools(
    tmp_path: Path,
) -> None:
    daemon = TanbungpodDaemon(DaemonConfig(data_dir=tmp_path))
    corp_gw = TanbungpodMcpGateway(daemon, tenant_id="antigravity-cli-corp")

    tool_names = {tool.name for tool in corp_gw.list_tools()}
    assert "tanbungpod.status" in tool_names
    assert "device.tap" not in tool_names
    assert "audit.verify" not in tool_names

    for restricted, args in (
        ("device.tap", {"x": 1, "y": 2, "idempotency_key": "corp_tap_block_01"}),
        ("audit.verify", {}),
        ("audit.query", {}),
    ):
        res = corp_gw.call_tool(restricted, args)
        assert res.request_status == "rejected"
        assert res.ok is False
        assert res.code == "SCOPE_REQUIRED"


def test_mcp_gateway_protected_app_blocked_without_creating_approval(
    tmp_path: Path,
) -> None:
    daemon = TanbungpodDaemon(DaemonConfig(data_dir=tmp_path))
    gw = TanbungpodMcpGateway(daemon)

    res = gw.call_tool(
        "device.open_app",
        {"package": "com.example.bank", "idempotency_key": "open_bank_blocked_01"},
    )
    assert res.request_status == "rejected"
    assert res.ok is False
    assert res.outcome == "not_sent"
    assert res.code == "APP_GUARDED"
    assert daemon.approvals.pending_count() == 0


def test_mcp_gateway_approval_flow_local_ui_deny_and_revoke_all(
    tmp_path: Path,
) -> None:
    from tanbungpod.contracts import ApprovalDecisionRequest

    daemon = TanbungpodDaemon(DaemonConfig(data_dir=tmp_path))
    gw = TanbungpodMcpGateway(daemon)

    # 1. Policy status and worker status read tools
    pol = gw.call_tool("policy.status", {})
    assert pol.ok is True
    assert pol.data["revision"] == 1
    assert pol.data["protected_apps_count"] >= 3

    wk = gw.call_tool("worker.status", {})
    assert wk.ok is True
    assert "device_bridge" in wk.data

    # 2. Write tool creates pending approval visible via approval.status / approval.list
    tap = gw.call_tool(
        "device.tap",
        {"x": 42, "y": 84, "idempotency_key": "tap_local_ui_flow_01"},
    )
    assert tap.code == "PENDING_APPROVAL"
    assert tap.approval_id is not None and tap.job_id is not None

    apr_status = gw.call_tool("approval.status", {"approval_id": tap.approval_id})
    assert apr_status.ok is True
    assert apr_status.data["status"] == "PENDING"

    apr_list = gw.call_tool("approval.list", {"status": "PENDING"})
    assert apr_list.ok is True
    assert apr_list.data["count"] == 1

    # 3. Owner denies in PC local UI -> linked job fails with APPROVAL_DENIED
    decided, raw_tok = daemon.decide_approval(
        ApprovalDecisionRequest(
            approvalId=tap.approval_id, decision="deny", reason="not needed"
        )
    )
    assert decided.status == "DENIED" and raw_tok is None

    apr_after = gw.call_tool("approval.status", {"job_id": tap.job_id})
    assert apr_after.ok is True
    assert apr_after.data["status"] == "DENIED"

    job_res = gw.call_tool("tanbungpod.job_result", {"job_id": tap.job_id})
    assert job_res.ok is True
    assert job_res.job_state == "FAILED"
    assert job_res.data["error"]["code"] == "APPROVAL_DENIED"

    # 4. Re-submitting same idempotency_key after denial returns APPROVAL_DENIED
    retry_after_deny = gw.call_tool(
        "device.tap",
        {"x": 42, "y": 84, "idempotency_key": "tap_local_ui_flow_01"},
    )
    assert retry_after_deny.request_status == "rejected"
    assert retry_after_deny.code == "APPROVAL_DENIED"

    # 5. audit.query returns tenant-scoped records
    audit_q = gw.call_tool("audit.query", {"limit": 20})
    assert audit_q.ok is True
    assert audit_q.data["count"] >= 3

    # 6. Revoke All immediately blocks subsequent calls with TENANT_REVOKED
    daemon.revoke_all(reason="emergency test")
    revoked = gw.call_tool("tanbungpod.status", {})
    assert revoked.request_status == "rejected"
    assert revoked.code == "TENANT_REVOKED"


