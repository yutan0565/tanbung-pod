"""Unit tests for devicemgr ADB connection state machine and lease fencing."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from tanbungpod.devicemgr import DeviceManager, LeaseError, parse_adb_devices_output


def test_parse_adb_devices_filters_network_adb() -> None:
    sample = (
        "List of devices attached\n"
        "192.168.0.50:5555\tdevice product:net model:NetPhone transport_id:9\n"
        "usb_serial_01\tdevice product:p1 model:TestPhone transport_id:2\n"
    )
    devices = parse_adb_devices_output(sample)
    assert len(devices) == 1
    assert devices[0].serial == "usb_serial_01"
    assert devices[0].model == "TestPhone"


def test_adb_reconnect_invalidates_lease_and_bumps_epoch() -> None:
    outputs = iter(
        [
            (0, "List of devices attached\n", ""),
            (0, "List of devices attached\nusb_serial_01\tdevice transport_id:1\n", ""),
            (0, "List of devices attached\n", ""),
            (0, "List of devices attached\nusb_serial_01\tdevice transport_id:2\n", ""),
        ]
    )
    mgr = DeviceManager(adb_runner=lambda _args: next(outputs))
    now = datetime(2027, 1, 2, 2, 0, 0, tzinfo=timezone.utc)

    s0 = mgr.poll_once(now=now)
    assert s0.state == "DISCONNECTED"
    assert s0.connected is False

    s1 = mgr.poll_once(now=now + timedelta(seconds=2))
    assert s1.state == "CONNECTED"
    assert s1.serial == "usb_serial_01"

    lease = mgr.acquire_lease("job_holder_001", ttl_seconds=30, now=now + timedelta(seconds=3))
    assert lease.epoch == 1
    mgr.validate_fencing("job_holder_001", 1, now=now + timedelta(seconds=4))

    # USB disconnect clears lease
    s2 = mgr.poll_once(now=now + timedelta(seconds=6))
    assert s2.state == "DISCONNECTED"
    assert s2.active_lease is None

    # USB reconnect transitions to RECONNECTED and bumps epoch so old epoch is stale
    s3 = mgr.poll_once(now=now + timedelta(seconds=8))
    assert s3.state == "RECONNECTED"
    assert s3.reconnect_count == 1
    assert s3.current_lease_epoch == 2

    with pytest.raises(LeaseError) as exc_info:
        mgr.validate_fencing("job_holder_001", 1, now=now + timedelta(seconds=9))
    assert exc_info.value.code == "LEASE_STALE"

    mgr.acknowledge_reconnected()
    assert mgr.status(now=now + timedelta(seconds=10)).state == "CONNECTED"


def test_lease_fencing_held_expired_and_human_handoff() -> None:
    mgr = DeviceManager(
        adb_runner=lambda _args: (0, "List of devices attached\nusb_01\tdevice\n", "")
    )
    now = datetime(2027, 1, 2, 3, 0, 0, tzinfo=timezone.utc)
    mgr.poll_once(now=now)

    lease1 = mgr.acquire_lease("job_alpha_001", ttl_seconds=30, now=now)
    assert lease1.epoch == 1

    # Another holder cannot steal active lease
    with pytest.raises(LeaseError) as held_err:
        mgr.acquire_lease("job_beta_002", ttl_seconds=30, now=now + timedelta(seconds=5))
    assert held_err.value.code == "LEASE_HELD"

    # Renew keeps same epoch
    renewed = mgr.renew_lease("job_alpha_001", ttl_seconds=45, now=now + timedelta(seconds=10))
    assert renewed.epoch == 1

    # Human handoff bumps epoch and fences out previous agent holder
    human = mgr.handoff_to_human(ttl_seconds=120, now=now + timedelta(seconds=12))
    assert human.epoch == 2
    assert human.holder == "owner_human_handoff"

    with pytest.raises(LeaseError) as stale_err:
        mgr.validate_fencing("job_alpha_001", 1, now=now + timedelta(seconds=13))
    assert stale_err.value.code == "LEASE_STALE"

    # After human lease expires, new holder gets epoch=3
    lease3 = mgr.acquire_lease("job_beta_002", ttl_seconds=20, now=now + timedelta(seconds=200))
    assert lease3.epoch == 3
    assert mgr.release_lease("job_beta_002", now=now + timedelta(seconds=205)) is True

    with pytest.raises(LeaseError) as exp_err:
        mgr.validate_fencing("job_beta_002", 3, now=now + timedelta(seconds=206))
    assert exp_err.value.code == "LEASE_EXPIRED"
