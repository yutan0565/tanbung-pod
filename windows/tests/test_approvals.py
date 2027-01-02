"""Unit tests for ApprovalStore single-use tokens, context binding, and LocalApprovalServer."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tanbungpod.approvals import (
    ApprovalAlreadyUsedError,
    ApprovalContextMismatchError,
    ApprovalDeniedError,
    ApprovalExpiredError,
    ApprovalHashMismatchError,
    ApprovalNotFoundError,
    ApprovalStore,
    LocalApprovalServer,
    PolicyVersionChangedError,
)
from tanbungpod.approvals.ui import TOKEN_HEADER
from tanbungpod.contracts import ApprovalDecisionRequest, validate_against_schema


def test_approval_single_use_token_and_schema_compliance(tmp_path: Path) -> None:
    store = ApprovalStore(tmp_path / "approvals.db")
    now = datetime(2027, 1, 2, 4, 0, 0, tzinfo=timezone.utc)
    args_hash = "1" * 64

    apr = store.create_pending(
        job_id="job_7d1c0f2a",
        tenant_id="antigravity-cli",
        session_id="ses_a1b2c3d4",
        action="device.reply_notification",
        target="notification reply",
        args_hash=args_hash,
        policy_version=1,
        recipe_version="0.1.0",
        target_ref="com.example.chat",
        screen_hash="s" * 64,
        summary="Send short reply to example messenger",
        risk="sensitive",
        ttl_seconds=300,
        now=now,
    )
    validate_against_schema(
        apr.model_dump(mode="json"), "jobs/approval.schema.json", def_name="Approval"
    )

    # Tenant isolation
    with pytest.raises(ApprovalNotFoundError):
        store.get(apr.id, tenant_id="antigravity-cli-corp")

    # Approve via local UI -> returns one-time raw token, persists only SHA-256 hash
    approved, raw_token = store.decide(
        ApprovalDecisionRequest(approvalId=apr.id, decision="approve"),
        now=now + timedelta(seconds=10),
    )
    assert approved.status == "APPROVED"
    assert approved.decidedBy == "owner_local_ui"
    assert raw_token is not None
    assert approved.tokenHash is not None and approved.tokenHash != raw_token

    # Consume once succeeds
    consumed = store.consume_and_verify(
        apr.id,
        raw_token=raw_token,
        args_hash=args_hash,
        tenant_id="antigravity-cli",
        policy_version=1,
        recipe_version="0.1.0",
        target_ref="com.example.chat",
        screen_hash="s" * 64,
        now=now + timedelta(seconds=15),
    )
    assert consumed.tokenUsedAt is not None

    # Second use of same token fails with APPROVAL_ALREADY_USED
    with pytest.raises(ApprovalAlreadyUsedError) as used_err:
        store.consume_and_verify(
            apr.id,
            raw_token=raw_token,
            args_hash=args_hash,
            tenant_id="antigravity-cli",
            policy_version=1,
            recipe_version="0.1.0",
            target_ref="com.example.chat",
            screen_hash="s" * 64,
            now=now + timedelta(seconds=16),
        )
    assert used_err.value.code == "APPROVAL_ALREADY_USED"


def test_approval_context_binding_mismatches_invalidate_fail_closed(
    tmp_path: Path,
) -> None:
    store = ApprovalStore(tmp_path / "approvals.db")
    now = datetime(2027, 1, 2, 5, 0, 0, tzinfo=timezone.utc)

    # 1) args_hash mismatch -> APPROVAL_HASH_MISMATCH + invalidates approval
    a1 = store.create_pending(
        job_id="job_11111111",
        tenant_id="antigravity-cli",
        action="device.tap",
        target="button",
        args_hash="a" * 64,
        policy_version=1,
        summary="tap submit",
        now=now,
    )
    _, t1 = store.decide(ApprovalDecisionRequest(approvalId=a1.id, decision="approve"), now=now)
    assert t1 is not None
    with pytest.raises(ApprovalHashMismatchError) as err1:
        store.consume_and_verify(
            a1.id, raw_token=t1, args_hash="b" * 64, tenant_id="antigravity-cli", policy_version=1, now=now
        )
    assert err1.value.code == "APPROVAL_HASH_MISMATCH"
    assert store.get(a1.id).status == "EXPIRED"

    # 2) policy_version changed -> POLICY_VERSION_CHANGED
    a2 = store.create_pending(
        job_id="job_22222222",
        tenant_id="antigravity-cli",
        action="device.tap",
        target="button",
        args_hash="a" * 64,
        policy_version=1,
        summary="tap submit",
        now=now,
    )
    _, t2 = store.decide(ApprovalDecisionRequest(approvalId=a2.id, decision="approve"), now=now)
    assert t2 is not None
    with pytest.raises(PolicyVersionChangedError) as err2:
        store.consume_and_verify(
            a2.id, raw_token=t2, args_hash="a" * 64, tenant_id="antigravity-cli", policy_version=2, now=now
        )
    assert err2.value.code == "POLICY_VERSION_CHANGED"

    # 3) screen_hash changed -> APPROVAL_CONTEXT_MISMATCH
    a3 = store.create_pending(
        job_id="job_33333333",
        tenant_id="antigravity-cli",
        action="device.tap",
        target="button",
        args_hash="a" * 64,
        policy_version=1,
        screen_hash="1" * 64,
        summary="tap submit",
        now=now,
    )
    _, t3 = store.decide(ApprovalDecisionRequest(approvalId=a3.id, decision="approve"), now=now)
    assert t3 is not None
    with pytest.raises(ApprovalContextMismatchError) as err3:
        store.consume_and_verify(
            a3.id,
            raw_token=t3,
            args_hash="a" * 64,
            tenant_id="antigravity-cli",
            policy_version=1,
            screen_hash="2" * 64,
            now=now,
        )
    assert err3.value.code == "APPROVAL_CONTEXT_MISMATCH"

    # 4) Expired pending approval cannot be approved
    a4 = store.create_pending(
        job_id="job_44444444",
        tenant_id="antigravity-cli",
        action="device.tap",
        target="button",
        args_hash="a" * 64,
        summary="tap submit",
        ttl_seconds=60,
        now=now,
    )
    with pytest.raises(ApprovalExpiredError):
        store.decide(
            ApprovalDecisionRequest(approvalId=a4.id, decision="approve"),
            now=now + timedelta(seconds=61),
        )
    assert store.get(a4.id).status == "EXPIRED"

    # 5) Denied approval fails consume with APPROVAL_DENIED
    a5 = store.create_pending(
        job_id="job_55555555",
        tenant_id="antigravity-cli",
        action="device.tap",
        target="button",
        args_hash="a" * 64,
        summary="tap submit",
        now=now,
    )
    denied, tok5 = store.decide(
        ApprovalDecisionRequest(approvalId=a5.id, decision="deny"), now=now
    )
    assert denied.status == "DENIED" and tok5 is None
    with pytest.raises(ApprovalDeniedError):
        store.consume_and_verify(
            a5.id, raw_token="any", args_hash="a" * 64, tenant_id="antigravity-cli", now=now
        )


def test_local_approval_ui_loopback_auth_and_decide(tmp_path: Path) -> None:
    store = ApprovalStore(tmp_path / "approvals.db")
    with pytest.raises(ValueError):
        LocalApprovalServer(store, launch_token="tok", host="0.0.0.0")

    apr = store.create_pending(
        job_id="job_7d1c0f2a",
        tenant_id="antigravity-cli",
        action="device.tap",
        target="<script>alert(1)</script>",
        args_hash="c" * 64,
        summary="Confirm tap action",
    )

    token = "launch-secret-test-token-123"
    ui = LocalApprovalServer(store, launch_token=token, host="127.0.0.1", port=0)
    host, port = ui.start()
    try:
        base = f"http://{host}:{port}"

        # Unauthorized GET / is rejected
        with pytest.raises(urllib.error.HTTPError) as unauth:
            urllib.request.urlopen(f"{base}/", timeout=3)
        assert unauth.value.code == 401

        # Authorized GET / renders escaped HTML with security headers
        req_html = urllib.request.Request(f"{base}/", headers={TOKEN_HEADER: token})
        with urllib.request.urlopen(req_html, timeout=3) as resp:
            assert resp.status == 200
            assert resp.headers.get("X-Frame-Options") == "DENY"
            body = resp.read().decode("utf-8")
            assert apr.id in body
            assert "<script>alert(1)</script>" not in body
            assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body

        # Authorized POST /api/approvals/decide approves and does not leak raw token
        payload = json.dumps({"approvalId": apr.id, "decision": "approve"}).encode("utf-8")
        req_decide = urllib.request.Request(
            f"{base}/api/approvals/decide",
            data=payload,
            headers={
                TOKEN_HEADER: token,
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req_decide, timeout=3) as resp:
            assert resp.status == 200
            result = json.loads(resp.read().decode("utf-8"))
        assert result["ok"] is True
        assert result["approval"]["status"] == "APPROVED"
        assert store.get(apr.id).status == "APPROVED"
    finally:
        ui.stop()
