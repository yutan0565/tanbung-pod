"""Read-only hash-chain verification for append-only audit JSONL files."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from tanbungpod.contracts import GENESIS_PREV_HASH, verify_audit_records


class AuditVerifyResult(BaseModel):
    ok: bool
    total_records: int
    mismatched_seqs: list[int]
    last_seq: int
    last_hash: str


def verify_jsonl_chain(
    jsonl_path: Path,
    *,
    expected_prev_hash: str = GENESIS_PREV_HASH,
    expected_start_seq: int = 1,
    since_seq: int | None = None,
    until_seq: int | None = None,
) -> AuditVerifyResult:
    """Verify sequence continuity and SHA-256 hash links of a JSONL audit log."""
    path = Path(jsonl_path)
    if not path.exists():
        return AuditVerifyResult(
            ok=True,
            total_records=0,
            mismatched_seqs=[],
            last_seq=expected_start_seq - 1,
            last_hash=expected_prev_hash,
        )

    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line:
                continue
            records.append(json.loads(line))

    if not records:
        return AuditVerifyResult(
            ok=True,
            total_records=0,
            mismatched_seqs=[],
            last_seq=expected_start_seq - 1,
            last_hash=expected_prev_hash,
        )

    mismatched = verify_audit_records(
        records,
        expected_prev_hash=expected_prev_hash,
        expected_start_seq=expected_start_seq,
    )
    if since_seq is not None:
        mismatched = [s for s in mismatched if s >= since_seq]
    if until_seq is not None:
        mismatched = [s for s in mismatched if s <= until_seq]

    last = records[-1]
    return AuditVerifyResult(
        ok=len(mismatched) == 0,
        total_records=len(records),
        mismatched_seqs=mismatched,
        last_seq=int(last.get("seq", 0)),
        last_hash=str(last.get("hash", "")),
    )
