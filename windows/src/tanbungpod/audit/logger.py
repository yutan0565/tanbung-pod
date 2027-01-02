"""Append-only JSONL audit logger with SHA-256 hash chain, SQLite WAL index, and fail-closed writes."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import threading
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar

from tanbungpod.contracts import (
    GENESIS_PREV_HASH,
    AuditOutcome,
    AuditRecord,
    canonical_json,
    compute_audit_hash,
)

T = TypeVar("T")


class AuditWriteError(RuntimeError):
    """Raised when audit persistence cannot be guaranteed (fail-closed)."""

    code = "AUDIT_WRITE_FAILED"


def hmac_args_hash(secret_salt: bytes, args: Any) -> str:
    """Compute HMAC-SHA256(secret_salt, canonical_json(args)) as 64-char hex."""
    if not secret_salt:
        raise ValueError("secret_salt must be non-empty")
    payload = canonical_json(args).encode("utf-8")
    return hmac.new(secret_salt, payload, hashlib.sha256).hexdigest()


class AuditLogger:
    """Fail-closed append-only JSONL audit logger with SQLite WAL query index."""

    def __init__(
        self,
        jsonl_path: Path,
        *,
        secret_salt: bytes,
        index_db_path: Path | None = None,
        anchor_path: Path | None = None,
    ) -> None:
        if not secret_salt:
            raise ValueError("secret_salt must be non-empty")
        self._jsonl_path = Path(jsonl_path)
        self._salt = secret_salt
        self._index_db_path = (
            Path(index_db_path)
            if index_db_path is not None
            else self._jsonl_path.with_suffix(".index.db")
        )
        self._anchor_path = Path(anchor_path) if anchor_path is not None else None
        self._lock = threading.Lock()
        self._last_seq = 0
        self._last_hash = GENESIS_PREV_HASH

        self._jsonl_path.parent.mkdir(parents=True, exist_ok=True)
        self._index_db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_index_db()
        self._load_tail_state()

    @property
    def jsonl_path(self) -> Path:
        return self._jsonl_path

    @property
    def last_seq(self) -> int:
        return self._last_seq

    @property
    def last_hash(self) -> str:
        return self._last_hash

    def _connect_index(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._index_db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_index_db(self) -> None:
        with self._connect_index() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_records (
                    seq INTEGER PRIMARY KEY,
                    ts TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    session_id TEXT,
                    job_id TEXT,
                    tool TEXT NOT NULL,
                    args_hash TEXT NOT NULL,
                    approval_id TEXT,
                    outcome TEXT NOT NULL,
                    duration_ms INTEGER,
                    screen_ref TEXT,
                    prev_hash TEXT NOT NULL,
                    hash TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_audit_tenant_seq "
                "ON audit_records (tenant_id, seq DESC)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_audit_tenant_job "
                "ON audit_records (tenant_id, job_id)"
            )

    def _load_tail_state(self) -> None:
        if not self._jsonl_path.exists():
            return
        try:
            verified_rows: list[tuple[Any, ...]] = []
            with self._jsonl_path.open("r", encoding="utf-8") as fh:
                prev_hash = GENESIS_PREV_HASH
                expected_seq = 1
                last_seq = 0
                last_hash = GENESIS_PREV_HASH
                first_record = True
                for line_no, raw in enumerate(fh, start=1):
                    line = raw.strip()
                    if not line:
                        continue
                    rec = json.loads(line)
                    rec_seq = rec.get("seq")
                    if first_record:
                        first_record = False
                        if isinstance(rec_seq, int) and rec_seq == 1:
                            expected_seq = 1
                            prev_hash = GENESIS_PREV_HASH
                        elif isinstance(rec_seq, int) and rec_seq > 1:
                            expected_seq = rec_seq
                            prev_hash = str(rec.get("prevHash", ""))
                    if rec_seq != expected_seq or rec.get("prevHash") != prev_hash:
                        raise AuditWriteError(
                            f"AUDIT_WRITE_FAILED: broken chain at line {line_no}"
                        )
                    if compute_audit_hash(rec, prev_hash) != rec.get("hash"):
                        raise AuditWriteError(
                            f"AUDIT_WRITE_FAILED: hash mismatch at seq {expected_seq}"
                        )
                    verified_rows.append(
                        (
                            rec["seq"],
                            rec["ts"],
                            rec["tenantId"],
                            rec.get("sessionId"),
                            rec.get("jobId"),
                            rec["tool"],
                            rec["argsHash"],
                            rec.get("approvalId"),
                            rec["outcome"],
                            rec.get("durationMs"),
                            rec.get("screenRef"),
                            rec["prevHash"],
                            rec["hash"],
                        )
                    )
                    last_seq = expected_seq
                    last_hash = rec["hash"]
                    prev_hash = last_hash
                    expected_seq += 1
            if verified_rows:
                with self._connect_index() as conn:
                    conn.executemany(
                        """
                        INSERT OR IGNORE INTO audit_records (
                            seq, ts, tenant_id, session_id, job_id, tool,
                            args_hash, approval_id, outcome, duration_ms,
                            screen_ref, prev_hash, hash
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        verified_rows,
                    )
            self._last_seq = last_seq
            self._last_hash = last_hash
        except AuditWriteError:
            raise
        except Exception as exc:
            raise AuditWriteError(
                f"AUDIT_WRITE_FAILED: unable to load audit log tail: {exc}"
            ) from exc

    def _write_anchor(self, seq: int, record_hash: str, ts: str) -> None:
        if self._anchor_path is None:
            return
        self._anchor_path.parent.mkdir(parents=True, exist_ok=True)
        anchor = {"seq": seq, "hash": record_hash, "ts": ts}
        tmp = self._anchor_path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            fh.write(canonical_json(anchor) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        tmp.replace(self._anchor_path)

    def append(
        self,
        *,
        tenant_id: str,
        tool: str,
        args: Any,
        outcome: AuditOutcome,
        session_id: str | None = None,
        job_id: str | None = None,
        approval_id: str | None = None,
        duration_ms: int | None = None,
        screen_ref: str | None = None,
        ts: datetime | None = None,
    ) -> AuditRecord:
        """Append one hash-chained audit record; fail-closed on any persistence error."""
        with self._lock:
            now = ts or datetime.now(timezone.utc)
            ts_str = now.isoformat()
            seq = self._last_seq + 1
            prev_hash = self._last_hash
            args_hash = hmac_args_hash(self._salt, args)

            body: dict[str, Any] = {
                "seq": seq,
                "ts": ts_str,
                "tenantId": tenant_id,
                "sessionId": session_id,
                "jobId": job_id,
                "tool": tool,
                "argsHash": args_hash,
                "approvalId": approval_id,
                "outcome": outcome,
                "durationMs": duration_ms,
                "screenRef": screen_ref,
                "prevHash": prev_hash,
            }
            record_hash = compute_audit_hash(body, prev_hash)
            full_record = {**body, "hash": record_hash}
            validated = AuditRecord.model_validate(full_record)
            serialized = canonical_json(full_record) + "\n"

            try:
                with self._jsonl_path.open("a", encoding="utf-8") as fh:
                    fh.write(serialized)
                    fh.flush()
                    os.fsync(fh.fileno())
            except OSError as exc:
                raise AuditWriteError(
                    f"AUDIT_WRITE_FAILED: JSONL append failed: {exc}"
                ) from exc

            # Advance in-memory tail immediately after durable JSONL append so a
            # later index/anchor failure cannot cause duplicate seq on the next write.
            self._last_seq = seq
            self._last_hash = record_hash

            try:
                with self._connect_index() as conn:
                    conn.execute(
                        """
                        INSERT INTO audit_records (
                            seq, ts, tenant_id, session_id, job_id, tool,
                            args_hash, approval_id, outcome, duration_ms,
                            screen_ref, prev_hash, hash
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            seq,
                            ts_str,
                            tenant_id,
                            session_id,
                            job_id,
                            tool,
                            args_hash,
                            approval_id,
                            outcome,
                            duration_ms,
                            screen_ref,
                            prev_hash,
                            record_hash,
                        ),
                    )
                self._write_anchor(seq, record_hash, ts_str)
            except Exception as exc:
                raise AuditWriteError(
                    f"AUDIT_WRITE_FAILED: index/anchor update failed: {exc}"
                ) from exc

            return validated

    def execute_write_guarded(
        self,
        *,
        tenant_id: str,
        tool: str,
        args: Any,
        action: Callable[[], T],
        session_id: str | None = None,
        job_id: str | None = None,
        approval_id: str | None = None,
        pre_outcome: AuditOutcome = "not_sent",
    ) -> tuple[AuditRecord, T]:
        """Fail-closed write gate: persist audit intent BEFORE invoking action.

        If audit persistence fails, raises AuditWriteError and never calls action().
        """
        record = self.append(
            tenant_id=tenant_id,
            tool=tool,
            args=args,
            outcome=pre_outcome,
            session_id=session_id,
            job_id=job_id,
            approval_id=approval_id,
        )
        return record, action()

    def rotate(self, new_jsonl_path: Path) -> None:
        """Rotate to a new JSONL file while preserving seq and prevHash chain."""
        with self._lock:
            target = Path(new_jsonl_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            self._jsonl_path = target

    def query(
        self,
        *,
        tenant_id: str,
        job_id: str | None = None,
        tool: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 50,
    ) -> list[AuditRecord]:
        """Return latest audit records strictly scoped to tenant_id."""
        clauses = ["tenant_id = ?"]
        params: list[Any] = [tenant_id]
        if job_id is not None:
            clauses.append("job_id = ?")
            params.append(job_id)
        if tool is not None:
            clauses.append("tool = ?")
            params.append(tool)
        if since is not None:
            clauses.append("ts >= ?")
            params.append(since.isoformat())
        if until is not None:
            clauses.append("ts <= ?")
            params.append(until.isoformat())

        capped = max(1, min(limit, 200))
        sql = (
            "SELECT seq, ts, tenant_id, session_id, job_id, tool, args_hash, "
            "approval_id, outcome, duration_ms, screen_ref, prev_hash, hash "
            f"FROM audit_records WHERE {' AND '.join(clauses)} "
            "ORDER BY seq DESC LIMIT ?"
        )
        params.append(capped)
        with self._connect_index() as conn:
            rows = conn.execute(sql, params).fetchall()

        return [
            AuditRecord.model_validate(
                {
                    "seq": row["seq"],
                    "ts": row["ts"],
                    "tenantId": row["tenant_id"],
                    "sessionId": row["session_id"],
                    "jobId": row["job_id"],
                    "tool": row["tool"],
                    "argsHash": row["args_hash"],
                    "approvalId": row["approval_id"],
                    "outcome": row["outcome"],
                    "durationMs": row["duration_ms"],
                    "screenRef": row["screen_ref"],
                    "prevHash": row["prev_hash"],
                    "hash": row["hash"],
                }
            )
            for row in rows
        ]
