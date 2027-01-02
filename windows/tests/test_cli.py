"""Unit tests for TanbungpodDaemon loopback IPC and tanbungpodctl CLI."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from pydantic import ValidationError

from tanbungpod.cli.main import main as cli_main
from tanbungpod.daemon import DaemonConfig, TanbungpodDaemon
from tanbungpod.daemon.service import IPC_TOKEN_HEADER


def test_daemon_config_rejects_external_bind_host(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        DaemonConfig(data_dir=tmp_path, ipc_host="0.0.0.0")


def test_daemon_loopback_ipc_requires_launch_token_and_recovers_running_jobs(
    tmp_path: Path,
) -> None:
    cfg = DaemonConfig(data_dir=tmp_path, ipc_host="127.0.0.1", ipc_port=0)
    daemon = TanbungpodDaemon(
        cfg, adb_runner=lambda _args: (127, "", "adb not installed")
    )
    job, _ = daemon.jobs.submit(
        tenant_id="antigravity-cli",
        session_id="ses_a1b2c3d4",
        recipe="adhoc:tanbungpod.status",
        idempotency_key="sub_daemon_ipc_01",
    )
    daemon.jobs.transition(job.id, "RUNNING")

    interrupted = daemon.start(start_ipc=True)
    try:
        assert interrupted == [job.id]
        assert daemon.jobs.get(job.id).state == "INTERRUPTED"

        assert daemon.ipc_address is not None
        host, port = daemon.ipc_address
        assert host == "127.0.0.1"
        url = f"http://{host}:{port}/status"

        # Request without launch token is rejected (401)
        with pytest.raises(urllib.error.HTTPError) as unauth:
            urllib.request.urlopen(url, timeout=3)
        assert unauth.value.code == 401

        # Request with launch token succeeds
        req = urllib.request.Request(
            url, headers={IPC_TOKEN_HEADER: daemon.launch_token}
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
        assert data["service"] == "tanbungpod"
        assert data["paused"] is False
        assert data["jobs"]["counts_by_state"]["INTERRUPTED"] == 1
        assert daemon.launch_token not in json.dumps(data)
    finally:
        daemon.stop()


def test_cli_status_jobs_and_audit_verify_output_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    daemon = TanbungpodDaemon(DaemonConfig(data_dir=tmp_path))
    daemon.jobs.submit(
        tenant_id="antigravity-cli",
        session_id="ses_a1b2c3d4",
        recipe="example-read-mail-summary",
        idempotency_key="sub_cli_test_0001",
    )
    daemon.audit.append(
        tenant_id="antigravity-cli",
        tool="tanbungpod.status",
        args={},
        outcome="read",
    )

    rc = cli_main(["--data-dir", str(tmp_path), "status", "--no-poll"])
    assert rc == 0
    status_out = json.loads(capsys.readouterr().out)
    assert status_out["service"] == "tanbungpod"
    assert status_out["jobs"]["counts_by_state"]["QUEUED"] == 1
    assert status_out["audit"]["ok"] is True

    rc_jobs = cli_main(["--data-dir", str(tmp_path), "jobs", "--state", "QUEUED"])
    assert rc_jobs == 0
    jobs_out = json.loads(capsys.readouterr().out)
    assert jobs_out["count"] == 1
    assert jobs_out["jobs"][0]["recipe"] == "example-read-mail-summary"

    rc_audit = cli_main(["--data-dir", str(tmp_path), "audit-verify"])
    assert rc_audit == 0
    audit_out = json.loads(capsys.readouterr().out)
    assert audit_out["ok"] is True
    assert audit_out["last_seq"] == 1

    rc_pol = cli_main(["--data-dir", str(tmp_path), "policy-status"])
    assert rc_pol == 0
    pol_out = json.loads(capsys.readouterr().out)
    assert pol_out["revision"] == 1
    assert pol_out["default_decision"] == "deny"

    rc_apr = cli_main(["--data-dir", str(tmp_path), "approvals", "--status", "PENDING"])
    assert rc_apr == 0
    apr_out = json.loads(capsys.readouterr().out)
    assert apr_out["count"] == 0

