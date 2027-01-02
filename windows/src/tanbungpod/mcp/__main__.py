"""Entrypoint for `python -m tanbungpod.mcp` (stdio MCP transport)."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Sequence

from tanbungpod.daemon import DaemonConfig, TanbungpodDaemon
from tanbungpod.mcp.server import run_stdio_server


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tanbungpod-mcp",
        description="Run tanbungpod v0 stdio MCP server.",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Override runtime data directory (defaults to OS app data dir outside repo).",
    )
    parser.add_argument(
        "--tenant-id",
        default=None,
        help="Server-assigned tenant ID (defaults to TANBUNGPOD_TENANT_ID or antigravity-cli).",
    )
    args = parser.parse_args(argv)
    cfg = DaemonConfig(data_dir=args.data_dir) if args.data_dir is not None else DaemonConfig()
    daemon = TanbungpodDaemon(cfg)
    asyncio.run(run_stdio_server(daemon=daemon, tenant_id=args.tenant_id))
    return 0


if __name__ == "__main__":
    sys.exit(main())
