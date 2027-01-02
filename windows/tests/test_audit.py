"""Unit tests for fail-closed append-only audit logger and hash-chain verifier."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tanbungpod.audit import (
    AuditLogger,
    AuditWriteError,
    hmac_args_hash,
    verify_jsonl_chain,
)
from tanbungpod.contracts import GENESIS_PREV_HASH, validate_against_schema


def test_audit_append_chains_hashes_and_omits_raw_args(tmp_path: Path) -> None:
    jsonl = tmp_path / "audit.jsonl"
    anchor = tmp_path / "audit.anchor.json"
    salt = b"unit-test-daemon-salt-01"
    logger = AuditLogger(jsonl, secret_salt=salt, anchor_path=anchor)

    secret_input = {"recipient": "user@example.com", "body": "sensitive-text-never-logged"}
    rec1 = logger.append(
        tenant_id="antigravity-cli",
        session_id="ses_a1b2c3d4",
        job_id="job_7d1c0f2a",
        tool="device.notifications",
        args={"limit": 10},
        outcome="read",
        duration_ms=42,
    )
    rec2 = logger.append(
        tenant_id="antigravity-cli",
        session_id="ses_a1b2c3d4",
        job_id="job_7d1c0f2a",
        tool="device.reply_notification",
        args=secret_input,
        approval_id="apr_7c2e91a0",
        outcome="not_sent",
        duration_ms=8,
    )

    assert rec1.seq == 1
    assert rec1.prevHash == GENESIS_PREV_HASH
    assert rec2.seq == 2
    assert rec2.prevHash == rec1.hash
    assert rec2.argsHash == hmac_args_hash(salt, secret_input)

    raw_text = jsonl.read_text(encoding="utf-8")
    assert "sensitive-text-never-logged" not in raw_text
    assert "user@example.com" not in raw_text

    # Every JSONL line conforms to protocol/jobs/audit.schema.json
    for line in raw_text.splitlines():
        validate_against_schema(
            json.loads(line), "jobs/audit.schema.json", def_name="AuditRecord"
        )

    res = verify_jsonl_chain(jsonl)
    assert res.ok is True
    assert res.total_records == 2
    assert res.mismatched_seqs == []
    assert res.last_seq == 2
    assert res.last_hash == rec2.hash

    anchor_data = json.loads(anchor.read_text(encoding="utf-8"))
    assert anchor_data["seq"] == 2
    assert anchor_data["hash"] == rec2.hash


def test_audit_detects_tampering_and_fail_closed_blocks_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    jsonl = tmp_path / "audit.jsonl"
    logger = AuditLogger(jsonl, secret_salt=b"salt-fail-closed")
    logger.append(tenant_id="t1", tool="tanbungpod.status", args={}, outcome="read")

    called = False

    def write_action() -> str:
        nonlocal called
        called = True
        return "executed"

    # Simulate broken audit storage (directory where file should be)
    broken_dir = tmp_path / "cannot-open-dir"
    broken_dir.mkdir()
    logger._jsonl_path = broken_dir  # type: ignore[attr-defined]

    with pytest.raises(AuditWriteError) as exc_info:
        logger.execute_write_guarded(
            tenant_id="t1",
            tool="device.tap",
            args={"x": 10, "y": 20},
            action=write_action,
        )
    assert exc_info.value.code == "AUDIT_WRITE_FAILED"
    assert called is False

    # Tamper original JSONL and verify detection
    lines = jsonl.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(lines[0])
    tampered["outcome"] = "sent"
    jsonl.write_text(json.dumps(tampered) + "\n", encoding="utf-8")

    check = verify_jsonl_chain(jsonl)
    assert check.ok is False
    assert check.mismatched_seqs == [1]

    # Reloading tampered log fails closed on startup
    with pytest.raises(AuditWriteError):
        AuditLogger(jsonl, secret_salt=b"salt-fail-closed")


def test_audit_query_is_strictly_tenant_scoped_and_rotation_keeps_chain(
    tmp_path: Path,
) -> None:
    file1 = tmp_path / "audit-001.jsonl"
    file2 = tmp_path / "audit-002.jsonl"
    logger = AuditLogger(file1, secret_salt=b"salt-rotation")

    r1 = logger.append(tenant_id="antigravity-cli", tool="tanbungpod.status", args={}, outcome="read")
    logger.append(tenant_id="antigravity-cli-corp", tool="web.open", args={"url": "https://example.com"}, outcome="read")

    home_records = logger.query(tenant_id="antigravity-cli")
    corp_records = logger.query(tenant_id="antigravity-cli-corp")
    assert [r.tenantId for r in home_records] == ["antigravity-cli"]
    assert [r.tenantId for r in corp_records] == ["antigravity-cli-corp"]

    logger.rotate(file2)
    r3 = logger.append(tenant_id="antigravity-cli", tool="tanbungpod.status", args={}, outcome="read")
    assert r3.seq == 3
    assert r3.prevHash == logger.query(tenant_id="antigravity-cli-corp")[0].hash
    assert r1.seq == 1

    res2 = verify_jsonl_chain(
        file2,
        expected_prev_hash=r3.prevHash,
        expected_start_seq=3,
    )
    assert res2.ok is True
    assert res2.last_seq == 3


def test_audit_rejects_forged_genesis_prev_hash(tmp_path: Path) -> None:
    from tanbungpod.contracts import canonical_json, compute_audit_hash

    jsonl = tmp_path / "forged.jsonl"
    forged_prev = "f" * 64
    body = {
        "seq": 1,
        "ts": "2027-01-02T00:00:00+00:00",
        "tenantId": "antigravity-cli",
        "sessionId": None,
        "jobId": None,
        "tool": "tanbungpod.status",
        "argsHash": "a" * 64,
        "approvalId": None,
        "outcome": "read",
        "durationMs": 1,
        "screenRef": None,
        "prevHash": forged_prev,
    }
    rec = {**body, "hash": compute_audit_hash(body, forged_prev)}
    jsonl.write_text("\n" + canonical_json(rec) + "\n", encoding="utf-8")

    with pytest.raises(AuditWriteError):
        AuditLogger(jsonl, secret_salt=b"salt-forged")


def test_audit_rebuilds_deleted_sqlite_index_from_jsonl(tmp_path: Path) -> None:
    jsonl = tmp_path / "audit.jsonl"
    index_db = tmp_path / "audit.index.db"
    salt = b"salt-rebuild"

    logger = AuditLogger(jsonl, secret_salt=salt, index_db_path=index_db)
    r1 = logger.append(tenant_id="antigravity-cli", tool="tanbungpod.status", args={}, outcome="read")
    r2 = logger.append(tenant_id="antigravity-cli", tool="lease.status", args={}, outcome="read")

    # Remove SQLite index completely and re-initialize
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(f"{index_db}{suffix}")
        if candidate.exists():
            candidate.unlink()

    reloaded = AuditLogger(jsonl, secret_salt=salt, index_db_path=index_db)
    assert reloaded.last_seq == 2
    assert reloaded.last_hash == r2.hash
    rows = reloaded.query(tenant_id="antigravity-cli")
    assert [r.seq for r in rows] == [r2.seq, r1.seq]

