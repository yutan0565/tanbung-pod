"""tanbungpodctl CLI (status, jobs, approvals, policy-status, audit-verify)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from tanbungpod.audit import verify_jsonl_chain
from tanbungpod.daemon import DaemonConfig, TanbungpodDaemon


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tanbungpodctl",
        description="tanbungpod PC daemon CLI (v0)",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Override runtime data directory (defaults to OS app data dir outside repo).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser(
        "status", help="Show hub, device, jobs, policy, approvals, and audit status as JSON."
    )
    p_status.add_argument(
        "--no-poll",
        action="store_true",
        help="Skip invoking `adb devices -l` during status check.",
    )

    p_jobs = sub.add_parser("jobs", help="List recent jobs as JSON.")
    p_jobs.add_argument("--tenant", default=None, help="Filter by tenantId.")
    p_jobs.add_argument("--state", default=None, help="Filter by JobState.")
    p_jobs.add_argument(
        "--limit", type=int, default=20, help="Max jobs to return (1..100)."
    )

    p_apr = sub.add_parser("approvals", help="List recent approvals as JSON.")
    p_apr.add_argument("--tenant", default=None, help="Filter by tenantId.")
    p_apr.add_argument(
        "--status",
        choices=["PENDING", "APPROVED", "DENIED", "EXPIRED"],
        default=None,
        help="Filter by ApprovalStatus.",
    )
    p_apr.add_argument(
        "--limit", type=int, default=20, help="Max approvals to return (1..50)."
    )

    p_pol = sub.add_parser("policy-status", help="Show active policy revision and summary.")
    p_pol.add_argument(
        "--tenant", default="antigravity-cli", help="Tenant ID for summary scope."
    )

    sub.add_parser("audit-verify", help="Verify append-only audit JSONL hash chain.")
    return parser


def _make_daemon(data_dir: Path | None) -> TanbungpodDaemon:
    cfg = DaemonConfig(data_dir=data_dir) if data_dir is not None else DaemonConfig()
    return TanbungpodDaemon(cfg)


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    daemon = _make_daemon(args.data_dir)

    if args.command == "status":
        payload = daemon.status(poll_device=not args.no_poll)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.command == "jobs":
        records = daemon.jobs.list_jobs(
            tenant_id=args.tenant,
            state=args.state,
            limit=args.limit,
        )
        payload = {
            "count": len(records),
            "jobs": [r.model_dump(mode="json") for r in records],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.command == "approvals":
        daemon.approvals.expire_pending()
        records = daemon.approvals.list_approvals(
            tenant_id=args.tenant,
            status=args.status,
            limit=args.limit,
        )
        payload = {
            "count": len(records),
            "approvals": [r.model_dump(mode="json") for r in records],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.command == "policy-status":
        payload = daemon.policy.summary_for_tenant(args.tenant)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.command == "audit-verify":
        result = verify_jsonl_chain(daemon.config.audit_jsonl_path)
        print(json.dumps(result.model_dump(mode="json"), ensure_ascii=False, indent=2))
        return 0 if result.ok else 1

    parser.error(f"unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
