"""SQLite WAL approval store with single-use SHA-256 tokens and context binding."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from tanbungpod.contracts import (
    ApprovalDecisionRequest,
    ApprovalRecord,
    ApprovalStatus,
)


class ApprovalError(Exception):
    code = "POLICY_DENIED"


class ApprovalNotFoundError(ApprovalError):
    code = "NOT_FOUND"


class ApprovalStateError(ApprovalError):
    code = "JOB_STATE_CONFLICT"


class ApprovalDeniedError(ApprovalError):
    code = "APPROVAL_DENIED"


class ApprovalExpiredError(ApprovalError):
    code = "APPROVAL_EXPIRED"


class ApprovalAlreadyUsedError(ApprovalError):
    code = "APPROVAL_ALREADY_USED"


class ApprovalHashMismatchError(ApprovalError):
    code = "APPROVAL_HASH_MISMATCH"


class PolicyVersionChangedError(ApprovalError):
    code = "POLICY_VERSION_CHANGED"


class ApprovalContextMismatchError(ApprovalError):
    code = "APPROVAL_CONTEXT_MISMATCH"


class ApprovalContextError(ApprovalError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _sha256_hex(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _new_approval_id() -> str:
    return f"apr_{secrets.token_hex(8)}"


class ApprovalStore:
    """SQLite WAL store enforcing protocol/jobs/approval.schema.json invariants."""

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
                CREATE TABLE IF NOT EXISTS approvals (
                    id TEXT PRIMARY KEY,
                    job_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    session_id TEXT,
                    step_index INTEGER,
                    action TEXT NOT NULL,
                    target TEXT NOT NULL,
                    args_hash TEXT NOT NULL,
                    policy_version INTEGER,
                    recipe_version TEXT,
                    target_ref TEXT,
                    screen_hash TEXT,
                    summary TEXT NOT NULL,
                    risk TEXT NOT NULL DEFAULT 'normal',
                    status TEXT NOT NULL,
                    decided_by TEXT,
                    decided_at TEXT,
                    token_hash TEXT,
                    token_used_at TEXT,
                    single_use INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_approvals_tenant_status "
                "ON approvals (tenant_id, status, created_at DESC)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_approvals_job "
                "ON approvals (job_id, created_at DESC)"
            )
        finally:
            conn.close()

    def _row_to_record(self, row: sqlite3.Row) -> ApprovalRecord:
        payload: dict[str, Any] = {
            "id": row["id"],
            "jobId": row["job_id"],
            "tenantId": row["tenant_id"],
            "sessionId": row["session_id"],
            "stepIndex": row["step_index"],
            "action": row["action"],
            "target": row["target"],
            "argsHash": row["args_hash"],
            "policyVersion": row["policy_version"],
            "recipeVersion": row["recipe_version"],
            "targetRef": row["target_ref"],
            "summary": row["summary"],
            "risk": row["risk"],
            "status": row["status"],
            "decidedBy": row["decided_by"],
            "decidedAt": row["decided_at"],
            "tokenHash": row["token_hash"],
            "tokenUsedAt": row["token_used_at"],
            "singleUse": True,
            "createdAt": row["created_at"],
            "expiresAt": row["expires_at"],
        }
        return ApprovalRecord.model_validate(payload)

    def create_pending(
        self,
        *,
        job_id: str,
        tenant_id: str,
        action: str,
        target: str,
        args_hash: str,
        summary: str,
        approval_id: str | None = None,
        session_id: str | None = None,
        step_index: int | None = None,
        policy_version: int | None = None,
        recipe_version: str | None = None,
        target_ref: str | None = None,
        screen_hash: str | None = None,
        risk: Literal["normal", "sensitive"] = "normal",
        ttl_seconds: int = 300,
        now: datetime | None = None,
    ) -> ApprovalRecord:
        """Create a new PENDING approval bound to immutable context fields."""
        if ttl_seconds < 30 or ttl_seconds > 600:
            raise ValueError("ttl_seconds must be within 30..600 seconds")
        ts_dt = _ensure_utc(now or _utc_now())
        exp_dt = ts_dt + timedelta(seconds=ttl_seconds)
        apr_id = approval_id or _new_approval_id()

        candidate = ApprovalRecord(
            id=apr_id,
            jobId=job_id,
            tenantId=tenant_id,
            sessionId=session_id,
            stepIndex=step_index,
            action=action,
            target=target,
            argsHash=args_hash,
            policyVersion=policy_version,
            recipeVersion=recipe_version,
            targetRef=target_ref,
            summary=summary,
            risk=risk,
            status="PENDING",
            decidedBy=None,
            decidedAt=None,
            tokenHash=None,
            tokenUsedAt=None,
            singleUse=True,
            createdAt=ts_dt,
            expiresAt=exp_dt,
        )

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                """
                INSERT INTO approvals (
                    id, job_id, tenant_id, session_id, step_index, action, target,
                    args_hash, policy_version, recipe_version, target_ref, screen_hash,
                    summary, risk, status, decided_by, decided_at, token_hash,
                    token_used_at, single_use, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    candidate.id,
                    candidate.jobId,
                    candidate.tenantId,
                    candidate.sessionId,
                    candidate.stepIndex,
                    candidate.action,
                    candidate.target,
                    candidate.argsHash,
                    candidate.policyVersion,
                    candidate.recipeVersion,
                    candidate.targetRef,
                    screen_hash,
                    candidate.summary,
                    candidate.risk,
                    candidate.status,
                    None,
                    None,
                    None,
                    None,
                    1,
                    ts_dt.isoformat(),
                    exp_dt.isoformat(),
                ),
            )
            conn.execute("COMMIT;")
            return candidate
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def get(self, approval_id: str, *, tenant_id: str | None = None) -> ApprovalRecord:
        conn = self._connect()
        try:
            if tenant_id is not None:
                row = conn.execute(
                    "SELECT * FROM approvals WHERE id = ? AND tenant_id = ?",
                    (approval_id, tenant_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM approvals WHERE id = ?", (approval_id,)
                ).fetchone()
            if row is None:
                raise ApprovalNotFoundError(f"NOT_FOUND: approval '{approval_id}'")
            return self._row_to_record(row)
        finally:
            conn.close()

    def get_by_job(self, job_id: str, *, tenant_id: str | None = None) -> ApprovalRecord:
        conn = self._connect()
        try:
            if tenant_id is not None:
                row = conn.execute(
                    "SELECT * FROM approvals WHERE job_id = ? AND tenant_id = ? "
                    "ORDER BY created_at DESC LIMIT 1",
                    (job_id, tenant_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM approvals WHERE job_id = ? "
                    "ORDER BY created_at DESC LIMIT 1",
                    (job_id,),
                ).fetchone()
            if row is None:
                raise ApprovalNotFoundError(f"NOT_FOUND: approval for job '{job_id}'")
            return self._row_to_record(row)
        finally:
            conn.close()

    def list_approvals(
        self,
        *,
        tenant_id: str | None = None,
        status: ApprovalStatus | None = None,
        limit: int = 10,
    ) -> list[ApprovalRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if tenant_id is not None:
            clauses.append("tenant_id = ?")
            params.append(tenant_id)
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        capped = max(1, min(limit, 50))
        params.append(capped)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"SELECT * FROM approvals {where} ORDER BY created_at DESC, id DESC LIMIT ?",
                params,
            ).fetchall()
            return [self._row_to_record(r) for r in rows]
        finally:
            conn.close()

    def pending_count(self) -> int:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM approvals WHERE status = 'PENDING'"
            ).fetchone()
            return int(row["cnt"])
        finally:
            conn.close()

    def expire_pending(self, *, now: datetime | None = None) -> list[ApprovalRecord]:
        """Transition expired PENDING approvals to EXPIRED."""
        ts_dt = _ensure_utc(now or _utc_now())
        conn = self._connect()
        expired_ids: list[str] = []
        try:
            conn.execute("BEGIN IMMEDIATE;")
            rows = conn.execute(
                "SELECT id, expires_at FROM approvals WHERE status = 'PENDING'"
            ).fetchall()
            for row in rows:
                if _ensure_utc(datetime.fromisoformat(row["expires_at"])) <= ts_dt:
                    conn.execute(
                        "UPDATE approvals SET status = 'EXPIRED' WHERE id = ?",
                        (row["id"],),
                    )
                    expired_ids.append(row["id"])
            conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

        return [self.get(aid) for aid in expired_ids]

    def decide(
        self,
        req: ApprovalDecisionRequest,
        *,
        now: datetime | None = None,
    ) -> tuple[ApprovalRecord, str | None]:
        """Record an owner decision from PC local UI. Never expose this via MCP.

        Returns (updated_record, one_time_raw_token_or_None).
        """
        ts_dt = _ensure_utc(now or _utc_now())
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            row = conn.execute(
                "SELECT * FROM approvals WHERE id = ?", (req.approvalId,)
            ).fetchone()
            if row is None:
                conn.execute("ROLLBACK;")
                raise ApprovalNotFoundError(f"NOT_FOUND: approval '{req.approvalId}'")

            if row["status"] != "PENDING":
                conn.execute("ROLLBACK;")
                raise ApprovalStateError(
                    f"JOB_STATE_CONFLICT: approval '{req.approvalId}' is already {row['status']}"
                )

            if _ensure_utc(datetime.fromisoformat(row["expires_at"])) <= ts_dt:
                conn.execute(
                    "UPDATE approvals SET status = 'EXPIRED' WHERE id = ?",
                    (req.approvalId,),
                )
                conn.execute("COMMIT;")
                raise ApprovalExpiredError(
                    f"APPROVAL_EXPIRED: approval '{req.approvalId}' expired before decision"
                )

            raw_token: str | None = None
            token_hash: str | None = None
            new_status: ApprovalStatus = "DENIED"
            if req.decision == "approve":
                new_status = "APPROVED"
                raw_token = secrets.token_urlsafe(32)
                token_hash = _sha256_hex(raw_token)

            conn.execute(
                """
                UPDATE approvals
                SET status = ?, decided_by = 'owner_local_ui', decided_at = ?, token_hash = ?
                WHERE id = ?
                """,
                (new_status, ts_dt.isoformat(), token_hash, req.approvalId),
            )
            updated = conn.execute(
                "SELECT * FROM approvals WHERE id = ?", (req.approvalId,)
            ).fetchone()
            conn.execute("COMMIT;")
            return self._row_to_record(updated), raw_token
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def consume_and_verify(
        self,
        approval_id: str,
        *,
        raw_token: str,
        args_hash: str,
        tenant_id: str,
        policy_version: int | None = None,
        recipe_version: str | None = None,
        target_ref: str | None = None,
        screen_hash: str | None = None,
        now: datetime | None = None,
    ) -> ApprovalRecord:
        """Atomically verify all context bindings and consume a single-use approval token.

        Fail-closed: any context/hash/policy mismatch invalidates the approval so it cannot
        be retried later.
        """
        ts_dt = _ensure_utc(now or _utc_now())
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            row = conn.execute(
                "SELECT * FROM approvals WHERE id = ?", (approval_id,)
            ).fetchone()
            if row is None:
                conn.execute("ROLLBACK;")
                raise ApprovalNotFoundError(f"NOT_FOUND: approval '{approval_id}'")

            if row["token_used_at"] is not None:
                conn.execute("ROLLBACK;")
                raise ApprovalAlreadyUsedError(
                    f"APPROVAL_ALREADY_USED: token for '{approval_id}' was already consumed"
                )

            if row["status"] == "DENIED":
                conn.execute("ROLLBACK;")
                raise ApprovalDeniedError(f"APPROVAL_DENIED: '{approval_id}'")

            if row["status"] == "EXPIRED" or _ensure_utc(
                datetime.fromisoformat(row["expires_at"])
            ) <= ts_dt:
                conn.execute(
                    "UPDATE approvals SET status = 'EXPIRED' WHERE id = ?",
                    (approval_id,),
                )
                conn.execute("COMMIT;")
                raise ApprovalExpiredError(f"APPROVAL_EXPIRED: '{approval_id}'")

            if row["status"] != "APPROVED" or not row["token_hash"]:
                conn.execute("ROLLBACK;")
                raise ApprovalContextError(
                    "PENDING_APPROVAL", f"approval '{approval_id}' is not approved yet"
                )

            supplied_hash = _sha256_hex(raw_token)
            if not hmac.compare_digest(supplied_hash, row["token_hash"]):
                conn.execute("ROLLBACK;")
                raise ApprovalContextError("AUTH_FAILED", "approval token mismatch")

            def _invalidate_and_commit() -> None:
                conn.execute(
                    "UPDATE approvals SET status = 'EXPIRED' WHERE id = ?",
                    (approval_id,),
                )
                conn.execute("COMMIT;")

            # Context binding re-verification immediately before execution (TOCTOU defense)
            if not hmac.compare_digest(row["args_hash"], args_hash):
                _invalidate_and_commit()
                raise ApprovalHashMismatchError(
                    "APPROVAL_HASH_MISMATCH: execution args_hash differs from approved args_hash"
                )

            if (
                row["policy_version"] is not None
                and policy_version != row["policy_version"]
            ):
                _invalidate_and_commit()
                raise PolicyVersionChangedError(
                    "POLICY_VERSION_CHANGED: policy revision changed after approval"
                )

            if row["tenant_id"] != tenant_id:
                _invalidate_and_commit()
                raise ApprovalContextMismatchError(
                    "APPROVAL_CONTEXT_MISMATCH: tenant_id mismatch"
                )

            if (
                row["recipe_version"] is not None
                and recipe_version != row["recipe_version"]
            ):
                _invalidate_and_commit()
                raise ApprovalContextMismatchError(
                    "APPROVAL_CONTEXT_MISMATCH: recipe_version changed after approval"
                )

            if row["target_ref"] is not None and target_ref != row["target_ref"]:
                _invalidate_and_commit()
                raise ApprovalContextMismatchError(
                    "APPROVAL_CONTEXT_MISMATCH: target_ref changed after approval"
                )

            if row["screen_hash"] is not None and screen_hash != row["screen_hash"]:
                _invalidate_and_commit()
                raise ApprovalContextMismatchError(
                    "APPROVAL_CONTEXT_MISMATCH: screen_hash changed after approval"
                )

            conn.execute(
                "UPDATE approvals SET token_used_at = ? WHERE id = ?",
                (ts_dt.isoformat(), approval_id),
            )
            consumed = conn.execute(
                "SELECT * FROM approvals WHERE id = ?", (approval_id,)
            ).fetchone()
            conn.execute("COMMIT;")
            return self._row_to_record(consumed)
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()
