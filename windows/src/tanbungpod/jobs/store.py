"""SQLite WAL-backed job store with atomic idempotency, checkpoints, and recovery."""

from __future__ import annotations

import json
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from tanbungpod.contracts import Checkpoint, JobError, JobRecord, JobState, Outcome
from tanbungpod.jobs.state_machine import (
    TERMINAL_STATES,
    WAITING_STATES,
    JobStateError,
    assert_valid_transition,
    compute_backoff_seconds,
)

SideEffectBoundary = Literal["pre_effect", "post_dispatch", "unknown"]

_UNSET: Any = object()

_WAITING_TIMEOUT_CODES: dict[str, str] = {
    "WAITING_APPROVAL": "APPROVAL_EXPIRED",
    "WAITING_HANDOFF": "HANDOFF_TIMEOUT",
    "WAITING_HUMAN_CONFIRM": "HUMAN_CONFIRM_TIMEOUT",
}


class IdempotencyConflictError(Exception):
    """Same (tenantId, idempotencyKey) submitted with different paramsHash."""

    code = "IDEMPOTENCY_CONFLICT"


class JobNotFoundError(Exception):
    """Job does not exist or belongs to another tenant."""

    code = "NOT_FOUND"


class JobExpiredError(Exception):
    """Job TTL (expiresAt) elapsed; cannot resume."""

    code = "JOB_EXPIRED"


class ConcurrentJobLimitError(Exception):
    """Tenant exceeded active concurrent job limit."""

    code = "CONCURRENT_JOB_LIMIT"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _new_job_id() -> str:
    return f"job_{secrets.token_hex(8)}"


class JobStore:
    """SQLite WAL job queue, state machine, checkpoints, and idempotency registry."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @property
    def db_path(self) -> Path:
        return self._db_path

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def _init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    recipe TEXT NOT NULL,
                    recipe_version TEXT,
                    params_hash TEXT,
                    state TEXT NOT NULL,
                    state_reason TEXT,
                    idempotency_key TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 3,
                    checkpoint_json TEXT,
                    pending_approval_id TEXT,
                    related_job_id TEXT,
                    lease_epoch INTEGER,
                    ok INTEGER,
                    outcome TEXT,
                    result_json TEXT,
                    error_json TEXT,
                    next_attempt_at TEXT,
                    expires_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    side_effect_boundary TEXT NOT NULL DEFAULT 'pre_effect',
                    UNIQUE(tenant_id, idempotency_key)
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_jobs_tenant_state "
                "ON jobs (tenant_id, state, updated_at DESC)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_jobs_state_expires "
                "ON jobs (state, expires_at)"
            )
        finally:
            conn.close()

    def _row_to_record(self, row: sqlite3.Row) -> JobRecord:
        payload: dict[str, Any] = {
            "id": row["id"],
            "tenantId": row["tenant_id"],
            "sessionId": row["session_id"],
            "recipe": row["recipe"],
            "recipeVersion": row["recipe_version"],
            "paramsHash": row["params_hash"],
            "state": row["state"],
            "stateReason": row["state_reason"],
            "idempotencyKey": row["idempotency_key"],
            "attempts": row["attempts"],
            "maxAttempts": row["max_attempts"],
            "checkpoint": (
                json.loads(row["checkpoint_json"])
                if row["checkpoint_json"] is not None
                else None
            ),
            "pendingApprovalId": row["pending_approval_id"],
            "relatedJobId": row["related_job_id"],
            "leaseEpoch": row["lease_epoch"],
            "ok": None if row["ok"] is None else bool(row["ok"]),
            "outcome": row["outcome"],
            "result": (
                json.loads(row["result_json"])
                if row["result_json"] is not None
                else None
            ),
            "error": (
                json.loads(row["error_json"])
                if row["error_json"] is not None
                else None
            ),
            "nextAttemptAt": row["next_attempt_at"],
            "expiresAt": row["expires_at"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }
        return JobRecord.model_validate(payload)

    def submit(
        self,
        *,
        tenant_id: str,
        session_id: str,
        recipe: str,
        idempotency_key: str,
        params_hash: str | None = None,
        recipe_version: str | None = None,
        max_attempts: int = 3,
        expires_at: datetime | None = None,
        related_job_id: str | None = None,
        max_concurrent_per_tenant: int | None = None,
        now: datetime | None = None,
    ) -> tuple[JobRecord, bool]:
        """Atomically register a new job or return existing job for idempotencyKey.

        Returns (job_record, created). Raises IdempotencyConflictError if the same
        (tenant_id, idempotency_key) was submitted with a different params_hash or recipe.
        """
        ts = (now or _utc_now()).isoformat()
        expires_str = expires_at.isoformat() if expires_at is not None else None
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            existing = conn.execute(
                "SELECT * FROM jobs WHERE tenant_id = ? AND idempotency_key = ?",
                (tenant_id, idempotency_key),
            ).fetchone()
            if existing is not None:
                if (
                    existing["params_hash"] != params_hash
                    or existing["recipe"] != recipe
                ):
                    conn.execute("ROLLBACK;")
                    raise IdempotencyConflictError(
                        "IDEMPOTENCY_CONFLICT: idempotency_key already bound to different args"
                    )
                conn.execute("COMMIT;")
                return self._row_to_record(existing), False

            if max_concurrent_per_tenant is not None:
                placeholders = ",".join("?" for _ in TERMINAL_STATES)
                active_count = conn.execute(
                    f"SELECT COUNT(*) AS cnt FROM jobs "
                    f"WHERE tenant_id = ? AND state NOT IN ({placeholders})",
                    (tenant_id, *TERMINAL_STATES),
                ).fetchone()["cnt"]
                if active_count >= max_concurrent_per_tenant:
                    conn.execute("ROLLBACK;")
                    raise ConcurrentJobLimitError(
                        f"CONCURRENT_JOB_LIMIT: tenant '{tenant_id}' has {active_count} active jobs"
                    )

            job_id = _new_job_id()
            checkpoint = Checkpoint(stepIndex=0, stepId=None, stateRef=None, updatedAt=now or _utc_now())
            candidate = JobRecord(
                id=job_id,
                tenantId=tenant_id,
                sessionId=session_id,
                recipe=recipe,
                recipeVersion=recipe_version,
                paramsHash=params_hash,
                state="QUEUED",
                stateReason=None,
                idempotencyKey=idempotency_key,
                attempts=0,
                maxAttempts=max_attempts,
                checkpoint=checkpoint,
                pendingApprovalId=None,
                relatedJobId=related_job_id,
                leaseEpoch=None,
                ok=None,
                outcome=None,
                result=None,
                error=None,
                nextAttemptAt=None,
                expiresAt=expires_at,
                createdAt=now or _utc_now(),
                updatedAt=now or _utc_now(),
            )
            conn.execute(
                """
                INSERT INTO jobs (
                    id, tenant_id, session_id, recipe, recipe_version, params_hash,
                    state, state_reason, idempotency_key, attempts, max_attempts,
                    checkpoint_json, pending_approval_id, related_job_id, lease_epoch,
                    ok, outcome, result_json, error_json, next_attempt_at, expires_at,
                    created_at, updated_at, side_effect_boundary
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    candidate.id,
                    candidate.tenantId,
                    candidate.sessionId,
                    candidate.recipe,
                    candidate.recipeVersion,
                    candidate.paramsHash,
                    candidate.state,
                    candidate.stateReason,
                    candidate.idempotencyKey,
                    candidate.attempts,
                    candidate.maxAttempts,
                    checkpoint.model_dump_json(),
                    None,
                    candidate.relatedJobId,
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    expires_str,
                    ts,
                    ts,
                    "pre_effect",
                ),
            )
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            conn.execute("COMMIT;")
            return self._row_to_record(row), True
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def get(self, job_id: str, *, tenant_id: str | None = None) -> JobRecord:
        conn = self._connect()
        try:
            if tenant_id is not None:
                row = conn.execute(
                    "SELECT * FROM jobs WHERE id = ? AND tenant_id = ?",
                    (job_id, tenant_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM jobs WHERE id = ?", (job_id,)
                ).fetchone()
            if row is None:
                raise JobNotFoundError(f"NOT_FOUND: job '{job_id}'")
            return self._row_to_record(row)
        finally:
            conn.close()

    def list_jobs(
        self,
        *,
        tenant_id: str | None = None,
        state: JobState | None = None,
        limit: int = 20,
    ) -> list[JobRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if tenant_id is not None:
            clauses.append("tenant_id = ?")
            params.append(tenant_id)
        if state is not None:
            clauses.append("state = ?")
            params.append(state)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        capped = max(1, min(limit, 100))
        params.append(capped)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"SELECT * FROM jobs {where} ORDER BY created_at DESC, id DESC LIMIT ?",
                params,
            ).fetchall()
            return [self._row_to_record(r) for r in rows]
        finally:
            conn.close()

    def count_by_state(self) -> dict[str, int]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT state, COUNT(*) AS cnt FROM jobs GROUP BY state"
            ).fetchall()
            return {row["state"]: int(row["cnt"]) for row in rows}
        finally:
            conn.close()

    def mark_side_effect_boundary(
        self, job_id: str, boundary: SideEffectBoundary
    ) -> None:
        """Record whether the current step is still pre-effect or past write dispatch."""
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            cur = conn.execute(
                "UPDATE jobs SET side_effect_boundary = ?, updated_at = ? WHERE id = ?",
                (boundary, _utc_now().isoformat(), job_id),
            )
            if cur.rowcount == 0:
                conn.execute("ROLLBACK;")
                raise JobNotFoundError(f"NOT_FOUND: job '{job_id}'")
            conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def transition(
        self,
        job_id: str,
        target_state: JobState,
        *,
        tenant_id: str | None = None,
        state_reason: str | None = _UNSET,
        checkpoint: Checkpoint | None = _UNSET,
        pending_approval_id: str | None = _UNSET,
        lease_epoch: int | None = _UNSET,
        ok: bool | None = _UNSET,
        outcome: Outcome | None = _UNSET,
        result: dict[str, Any] | None = _UNSET,
        error: JobError | None = _UNSET,
        next_attempt_at: datetime | None = _UNSET,
        expires_at: datetime | None = _UNSET,
        side_effect_boundary: SideEffectBoundary | None = None,
        increment_attempts: bool = False,
        now: datetime | None = None,
    ) -> JobRecord:
        """Atomically validate and apply a job state transition."""
        ts_dt = now or _utc_now()
        ts = ts_dt.isoformat()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            if tenant_id is not None:
                row = conn.execute(
                    "SELECT * FROM jobs WHERE id = ? AND tenant_id = ?",
                    (job_id, tenant_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM jobs WHERE id = ?", (job_id,)
                ).fetchone()
            if row is None:
                conn.execute("ROLLBACK;")
                raise JobNotFoundError(f"NOT_FOUND: job '{job_id}'")

            current_state: JobState = row["state"]
            assert_valid_transition(current_state, target_state)

            # Enforce expiresAt when trying to resume to RUNNING
            if target_state == "RUNNING" and row["expires_at"] is not None:
                exp = _ensure_utc(datetime.fromisoformat(row["expires_at"]))
                if exp <= _ensure_utc(ts_dt):
                    conn.execute("ROLLBACK;")
                    raise JobExpiredError(
                        f"JOB_EXPIRED: job '{job_id}' expired at {row['expires_at']}"
                    )

            new_attempts = int(row["attempts"]) + (1 if increment_attempts else 0)
            max_attempts = int(row["max_attempts"])
            effective_outcome = row["outcome"] if outcome is _UNSET else outcome
            effective_error_dict = (
                json.loads(row["error_json"])
                if error is _UNSET and row["error_json"] is not None
                else (error.model_dump() if isinstance(error, JobError) else None)
            )

            # Enforce contract retry invariant: never auto-retry unknown or non-retryable
            if target_state == "RETRYABLE":
                if effective_outcome == "unknown":
                    conn.execute("ROLLBACK;")
                    raise JobStateError(
                        "JOB_STATE_CONFLICT: outcome='unknown' must never transition to RETRYABLE"
                    )
                if effective_error_dict is not None and not effective_error_dict.get(
                    "retryable", False
                ):
                    conn.execute("ROLLBACK;")
                    raise JobStateError(
                        "JOB_STATE_CONFLICT: non-retryable error cannot transition to RETRYABLE"
                    )
                if new_attempts >= max_attempts:
                    conn.execute("ROLLBACK;")
                    raise JobStateError(
                        "JOB_STATE_CONFLICT: maxAttempts exhausted; transition to FAILED instead"
                    )
                if next_attempt_at is _UNSET:
                    delay = compute_backoff_seconds(max(1, new_attempts))
                    next_attempt_at = ts_dt + timedelta(seconds=delay)

            # Do not hold device lease while waiting for owner approval
            effective_lease = row["lease_epoch"] if lease_epoch is _UNSET else lease_epoch
            if target_state == "WAITING_APPROVAL":
                effective_lease = None

            new_state_reason = (
                row["state_reason"] if state_reason is _UNSET else state_reason
            )
            new_checkpoint_json = (
                row["checkpoint_json"]
                if checkpoint is _UNSET
                else (checkpoint.model_dump_json() if checkpoint is not None else None)
            )
            new_approval_id = (
                row["pending_approval_id"]
                if pending_approval_id is _UNSET
                else pending_approval_id
            )
            new_ok = row["ok"] if ok is _UNSET else (None if ok is None else int(ok))
            new_result_json = (
                row["result_json"]
                if result is _UNSET
                else (json.dumps(result) if result is not None else None)
            )
            new_error_json = (
                row["error_json"]
                if error is _UNSET
                else (error.model_dump_json() if error is not None else None)
            )
            new_next_attempt = (
                row["next_attempt_at"]
                if next_attempt_at is _UNSET
                else (next_attempt_at.isoformat() if next_attempt_at is not None else None)
            )
            new_expires = (
                row["expires_at"]
                if expires_at is _UNSET
                else (expires_at.isoformat() if expires_at is not None else None)
            )
            new_boundary = (
                row["side_effect_boundary"]
                if side_effect_boundary is None
                else side_effect_boundary
            )

            conn.execute(
                """
                UPDATE jobs SET
                    state = ?,
                    state_reason = ?,
                    attempts = ?,
                    checkpoint_json = ?,
                    pending_approval_id = ?,
                    lease_epoch = ?,
                    ok = ?,
                    outcome = ?,
                    result_json = ?,
                    error_json = ?,
                    next_attempt_at = ?,
                    expires_at = ?,
                    updated_at = ?,
                    side_effect_boundary = ?
                WHERE id = ?
                """,
                (
                    target_state,
                    new_state_reason,
                    new_attempts,
                    new_checkpoint_json,
                    new_approval_id,
                    effective_lease,
                    new_ok,
                    effective_outcome,
                    new_result_json,
                    new_error_json,
                    new_next_attempt,
                    new_expires,
                    ts,
                    new_boundary,
                    job_id,
                ),
            )
            updated = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            conn.execute("COMMIT;")
            return self._row_to_record(updated)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def cancel(
        self, job_id: str, *, tenant_id: str | None = None, reason: str | None = None
    ) -> JobRecord:
        return self.transition(
            job_id,
            "CANCELLED",
            tenant_id=tenant_id,
            state_reason=reason or "cancelled by request",
            ok=False,
        )

    def mark_interrupted_on_startup(self, now: datetime | None = None) -> list[JobRecord]:
        """Mark all previously RUNNING jobs as INTERRUPTED on daemon startup."""
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT id FROM jobs WHERE state = 'RUNNING'"
            ).fetchall()
            ids = [r["id"] for r in rows]
        finally:
            conn.close()

        interrupted: list[JobRecord] = []
        for jid in ids:
            interrupted.append(
                self.transition(
                    jid,
                    "INTERRUPTED",
                    state_reason="daemon restarted while job was RUNNING",
                    lease_epoch=None,
                    now=now,
                )
            )
        return interrupted

    def recover_interrupted(
        self, job_id: str, *, now: datetime | None = None
    ) -> JobRecord:
        """Apply contract crash-recovery branching for an INTERRUPTED job.

        - Verified pre-effect failure with remaining attempts -> RETRYABLE
        - Post-dispatch or unclear boundary -> WAITING_HUMAN_CONFIRM (never auto-resume)
        """
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if row is None:
                raise JobNotFoundError(f"NOT_FOUND: job '{job_id}'")
            if row["state"] != "INTERRUPTED":
                raise JobStateError(
                    f"JOB_STATE_CONFLICT: job '{job_id}' is {row['state']}, not INTERRUPTED"
                )
            boundary = row["side_effect_boundary"]
            attempts = int(row["attempts"])
            max_attempts = int(row["max_attempts"])
        finally:
            conn.close()

        if boundary == "pre_effect" and attempts < max_attempts:
            return self.transition(
                job_id,
                "RETRYABLE",
                state_reason="interrupted before side effect; safe to retry",
                error=JobError(
                    code="INTERNAL",
                    message="daemon interrupted prior to side effect",
                    retryable=True,
                ),
                now=now,
            )

        return self.transition(
            job_id,
            "WAITING_HUMAN_CONFIRM",
            state_reason="interrupted after dispatch or unclear boundary; owner confirmation required",
            outcome="unknown",
            error=JobError(
                code="OUTCOME_UNKNOWN",
                message="side effect boundary unclear after restart",
                retryable=False,
            ),
            now=now,
        )

    def expire_waiting_jobs(self, now: datetime | None = None) -> list[JobRecord]:
        """Close expired WAITING_* jobs as FAILED with contract timeout error codes."""
        ts_dt = now or _utc_now()
        conn = self._connect()
        try:
            placeholders = ",".join("?" for _ in WAITING_STATES)
            rows = conn.execute(
                f"SELECT id, state, expires_at FROM jobs "
                f"WHERE state IN ({placeholders}) AND expires_at IS NOT NULL",
                tuple(WAITING_STATES),
            ).fetchall()
        finally:
            conn.close()

        expired: list[JobRecord] = []
        ts_utc = _ensure_utc(ts_dt)
        for row in rows:
            if _ensure_utc(datetime.fromisoformat(row["expires_at"])) <= ts_utc:
                code = _WAITING_TIMEOUT_CODES[row["state"]]
                expired.append(
                    self.transition(
                        row["id"],
                        "FAILED",
                        state_reason=f"waiting horizon expired ({code})",
                        ok=False,
                        error=JobError(
                            code=code,
                            message=f"{row['state']} timed out",
                            retryable=False,
                        ),
                        now=ts_dt,
                    )
                )
        return expired

    def create_followup_after_not_executed(
        self,
        previous_job_id: str,
        *,
        tenant_id: str,
        session_id: str,
        new_idempotency_key: str,
        params_hash: str | None = None,
        now: datetime | None = None,
    ) -> JobRecord:
        """Close WAITING_HUMAN_CONFIRM job as FAILED and create a fresh related job."""
        prev = self.get(previous_job_id, tenant_id=tenant_id)
        if prev.state != "WAITING_HUMAN_CONFIRM":
            raise JobStateError(
                f"JOB_STATE_CONFLICT: expected WAITING_HUMAN_CONFIRM, got {prev.state}"
            )
        self.transition(
            previous_job_id,
            "FAILED",
            tenant_id=tenant_id,
            state_reason="owner confirmed step was not executed; superseded by new job",
            ok=False,
            outcome="not_sent",
            now=now,
        )
        new_job, _ = self.submit(
            tenant_id=tenant_id,
            session_id=session_id,
            recipe=prev.recipe,
            recipe_version=prev.recipeVersion,
            idempotency_key=new_idempotency_key,
            params_hash=params_hash if params_hash is not None else prev.paramsHash,
            max_attempts=prev.maxAttempts,
            related_job_id=previous_job_id,
            now=now,
        )
        return new_job
