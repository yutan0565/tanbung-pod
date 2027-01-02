"""Unit tests for SQLite WAL JobStore state machine, idempotency, and crash recovery."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tanbungpod.contracts import Checkpoint, JobError, validate_against_schema
from tanbungpod.jobs import (
    ConcurrentJobLimitError,
    IdempotencyConflictError,
    JobExpiredError,
    JobNotFoundError,
    JobStateError,
    JobStore,
    compute_backoff_seconds,
)


def test_sqlite_uses_wal_mode_and_idempotent_submission(tmp_path: Path) -> None:
    db = tmp_path / "jobs.db"
    store = JobStore(db)

    with sqlite3.connect(db) as conn:
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
    assert mode.lower() == "wal"

    job1, created1 = store.submit(
        tenant_id="antigravity-cli",
        session_id="ses_a1b2c3d4",
        recipe="example-read-mail-summary",
        idempotency_key="sub_12345678abcd",
        params_hash="a" * 64,
    )
    assert created1 is True
    assert job1.state == "QUEUED"
    validate_against_schema(
        job1.model_dump(mode="json"), "jobs/job.schema.json", def_name="Job"
    )

    # Same key + same params_hash returns existing job
    job2, created2 = store.submit(
        tenant_id="antigravity-cli",
        session_id="ses_a1b2c3d4",
        recipe="example-read-mail-summary",
        idempotency_key="sub_12345678abcd",
        params_hash="a" * 64,
    )
    assert created2 is False
    assert job2.id == job1.id

    # Same key + different params_hash raises IDEMPOTENCY_CONFLICT
    with pytest.raises(IdempotencyConflictError) as exc_info:
        store.submit(
            tenant_id="antigravity-cli",
            session_id="ses_a1b2c3d4",
            recipe="example-read-mail-summary",
            idempotency_key="sub_12345678abcd",
            params_hash="b" * 64,
        )
    assert exc_info.value.code == "IDEMPOTENCY_CONFLICT"


def test_tenant_isolation_and_concurrency_limit(tmp_path: Path) -> None:
    store = JobStore(tmp_path / "jobs.db")
    job, _ = store.submit(
        tenant_id="antigravity-cli",
        session_id="ses_a1b2c3d4",
        recipe="adhoc:tanbungpod.status",
        idempotency_key="sub_tenant_iso_01",
        max_concurrent_per_tenant=1,
    )

    with pytest.raises(JobNotFoundError):
        store.get(job.id, tenant_id="antigravity-cli-corp")

    with pytest.raises(ConcurrentJobLimitError) as exc_info:
        store.submit(
            tenant_id="antigravity-cli",
            session_id="ses_a1b2c3d4",
            recipe="adhoc:tanbungpod.status",
            idempotency_key="sub_tenant_iso_02",
            max_concurrent_per_tenant=1,
        )
    assert exc_info.value.code == "CONCURRENT_JOB_LIMIT"


def test_state_machine_transitions_and_approval_clears_lease(tmp_path: Path) -> None:
    store = JobStore(tmp_path / "jobs.db")
    now = datetime(2027, 1, 2, 0, 0, 0, tzinfo=timezone.utc)
    job, _ = store.submit(
        tenant_id="antigravity-cli",
        session_id="ses_a1b2c3d4",
        recipe="example-send-reply",
        idempotency_key="sub_state_flow_01",
        now=now,
    )

    # QUEUED -> COMPLETED is illegal
    with pytest.raises(JobStateError):
        store.transition(job.id, "COMPLETED")

    running = store.transition(job.id, "RUNNING", lease_epoch=3, now=now)
    assert running.leaseEpoch == 3

    waiting = store.transition(
        job.id,
        "WAITING_APPROVAL",
        pending_approval_id="apr_7c2e91a0",
        checkpoint=Checkpoint(stepIndex=1, stepId="send_reply", updatedAt=now),
        expires_at=now + timedelta(seconds=300),
        now=now,
    )
    # Must NOT retain device lease while waiting for approval
    assert waiting.leaseEpoch is None
    assert waiting.pendingApprovalId == "apr_7c2e91a0"

    # Expired WAITING_APPROVAL cannot resume to RUNNING
    with pytest.raises(JobExpiredError):
        store.transition(job.id, "RUNNING", now=now + timedelta(seconds=301))

    # Resume before expiry succeeds and completes
    resumed = store.transition(
        job.id, "RUNNING", lease_epoch=4, now=now + timedelta(seconds=60)
    )
    assert resumed.leaseEpoch == 4
    done = store.transition(job.id, "COMPLETED", ok=True, outcome="sent", now=now + timedelta(seconds=65))
    assert done.state == "COMPLETED"
    assert done.ok is True

    # Terminal job cannot be cancelled
    with pytest.raises(JobStateError):
        store.cancel(job.id)


def test_unknown_outcome_never_retries_and_followup_uses_related_job_id(
    tmp_path: Path,
) -> None:
    store = JobStore(tmp_path / "jobs.db")
    job, _ = store.submit(
        tenant_id="antigravity-cli",
        session_id="ses_a1b2c3d4",
        recipe="adhoc:device.tap",
        idempotency_key="sub_unknown_flow_01",
    )
    store.transition(job.id, "RUNNING")

    # Attempting RETRYABLE with outcome='unknown' is rejected
    with pytest.raises(JobStateError):
        store.transition(
            job.id,
            "RETRYABLE",
            outcome="unknown",
            error=JobError(code="OUTCOME_UNKNOWN", retryable=True),
        )

    confirm = store.transition(
        job.id,
        "WAITING_HUMAN_CONFIRM",
        outcome="unknown",
        error=JobError(code="OUTCOME_UNKNOWN", retryable=False),
    )
    # WAITING_HUMAN_CONFIRM -> RETRYABLE is forbidden by x-transitions
    with pytest.raises(JobStateError):
        store.transition(confirm.id, "RETRYABLE")

    # Owner confirms 'not executed' -> old job FAILED, new job created with relatedJobId
    followup = store.create_followup_after_not_executed(
        confirm.id,
        tenant_id="antigravity-cli",
        session_id="ses_a1b2c3d4",
        new_idempotency_key="sub_unknown_flow_02",
    )
    assert followup.id != confirm.id
    assert followup.relatedJobId == confirm.id
    assert store.get(confirm.id).state == "FAILED"


def test_crash_recovery_branches_on_side_effect_boundary_and_waiting_expiry(
    tmp_path: Path,
) -> None:
    store = JobStore(tmp_path / "jobs.db")
    now = datetime(2027, 1, 2, 1, 0, 0, tzinfo=timezone.utc)

    j_pre, _ = store.submit(
        tenant_id="antigravity-cli",
        session_id="ses_a1b2c3d4",
        recipe="adhoc:device.read_screen",
        idempotency_key="sub_recover_pre_01",
        now=now,
    )
    store.transition(j_pre.id, "RUNNING", now=now)

    j_post, _ = store.submit(
        tenant_id="antigravity-cli",
        session_id="ses_a1b2c3d4",
        recipe="adhoc:device.tap",
        idempotency_key="sub_recover_post_01",
        now=now,
    )
    store.transition(j_post.id, "RUNNING", now=now)
    store.mark_side_effect_boundary(j_post.id, "post_dispatch")

    interrupted = store.mark_interrupted_on_startup(now=now + timedelta(seconds=5))
    assert {j.id for j in interrupted} == {j_pre.id, j_post.id}

    rec_pre = store.recover_interrupted(j_pre.id, now=now + timedelta(seconds=6))
    assert rec_pre.state == "RETRYABLE"
    assert rec_pre.nextAttemptAt is not None

    rec_post = store.recover_interrupted(j_post.id, now=now + timedelta(seconds=6))
    assert rec_post.state == "WAITING_HUMAN_CONFIRM"
    assert rec_post.outcome == "unknown"

    # Waiting horizon expiry
    j_wait, _ = store.submit(
        tenant_id="antigravity-cli",
        session_id="ses_a1b2c3d4",
        recipe="adhoc:device.tap",
        idempotency_key="sub_expire_wait_01",
        now=now,
    )
    store.transition(j_wait.id, "RUNNING", now=now)
    store.transition(
        j_wait.id,
        "WAITING_APPROVAL",
        pending_approval_id="apr_11223344",
        expires_at=now + timedelta(seconds=300),
        now=now,
    )
    expired = store.expire_waiting_jobs(now=now + timedelta(seconds=301))
    assert len(expired) == 1
    assert expired[0].state == "FAILED"
    assert expired[0].error is not None and expired[0].error.code == "APPROVAL_EXPIRED"


def test_compute_backoff_seconds_within_jitter_bounds() -> None:
    for attempt, base in ((1, 2.0), (2, 8.0), (3, 30.0), (4, 30.0)):
        val = compute_backoff_seconds(attempt)
        assert base * 0.8 <= val <= base * 1.2
