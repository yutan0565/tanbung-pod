"""ADB USB device monitor state machine and monotonic lease fencing."""

from __future__ import annotations

import subprocess
import threading
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, Field

from tanbungpod.contracts import Lease

DeviceConnectionState = Literal[
    "DISCONNECTED",
    "UNAUTHORIZED",
    "OFFLINE",
    "CONNECTED",
    "LOCKED",
    "RECONNECTED",
]

AdbRunner = Callable[[list[str]], tuple[int, str, str]]


class LeaseError(Exception):
    """Raised when screen lease acquisition, renewal, or fencing validation fails."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


class AdbDeviceInfo(BaseModel):
    serial: str
    adb_state: str
    model: str | None = None
    transport_id: str | None = None


class DeviceManagerStatus(BaseModel):
    state: DeviceConnectionState
    connected: bool
    serial: str | None = None
    adb_available: bool = True
    reconnect_count: int = 0
    current_lease_epoch: int = 0
    active_lease: Lease | None = None
    last_polled_at: datetime | None = None
    last_error: str | None = None


def parse_adb_devices_output(stdout: str) -> list[AdbDeviceInfo]:
    """Parse `adb devices -l` output into structured entries."""
    devices: list[AdbDeviceInfo] = []
    for raw in stdout.splitlines():
        line = raw.strip()
        if not line or line.startswith("List of devices attached") or line.startswith("*"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        # Reject network ADB (host:port) per protocol/device-bridge/v1/methods.json
        if ":" in serial:
            continue
        model: str | None = None
        transport_id: str | None = None
        for token in parts[2:]:
            if token.startswith("model:"):
                model = token.split(":", 1)[1]
            elif token.startswith("transport_id:"):
                transport_id = token.split(":", 1)[1]
        devices.append(
            AdbDeviceInfo(
                serial=serial,
                adb_state=state,
                model=model,
                transport_id=transport_id,
            )
        )
    return devices


def _default_adb_runner(args: list[str]) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError:
        return 127, "", "adb not found"
    except subprocess.TimeoutExpired:
        return 124, "", "adb timeout"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class DeviceManager:
    """Monitors USB ADB connection state and enforces monotonic screen lease fencing."""

    def __init__(
        self,
        *,
        adb_binary: str = "adb",
        preferred_serial: str | None = None,
        adb_runner: AdbRunner | None = None,
    ) -> None:
        self._adb_binary = adb_binary
        self._preferred_serial = preferred_serial
        self._runner = adb_runner or _default_adb_runner
        self._lock = threading.Lock()

        self._state: DeviceConnectionState = "DISCONNECTED"
        self._serial: str | None = None
        self._ever_connected = False
        self._adb_available = True
        self._reconnect_count = 0
        self._last_polled_at: datetime | None = None
        self._last_error: str | None = None

        self._epoch = 0
        self._active_lease: Lease | None = None

    def _clear_expired_lease(self, now: datetime) -> None:
        if self._active_lease is not None and self._active_lease.expiresAt <= now:
            self._active_lease = None

    def poll_once(self, *, now: datetime | None = None) -> DeviceManagerStatus:
        """Poll `adb devices -l` once and advance the device connection state machine."""
        ts = now or _utc_now()
        code, stdout, stderr = self._runner([self._adb_binary, "devices", "-l"])

        with self._lock:
            self._last_polled_at = ts
            self._clear_expired_lease(ts)

            if code == 127:
                self._adb_available = False
                self._last_error = "adb binary not installed"
                self._set_disconnected_locked()
                return self._snapshot_locked(ts)

            if code != 0:
                self._adb_available = True
                self._last_error = (stderr or f"adb exit {code}").strip()[:200]
                self._set_disconnected_locked()
                return self._snapshot_locked(ts)

            self._adb_available = True
            self._last_error = None
            devices = parse_adb_devices_output(stdout)
            target = self._select_device(devices)

            if target is None:
                self._set_disconnected_locked()
            elif target.adb_state == "unauthorized":
                self._state = "UNAUTHORIZED"
                self._serial = target.serial
                self._active_lease = None
            elif target.adb_state == "offline":
                self._state = "OFFLINE"
                self._serial = target.serial
                self._active_lease = None
            elif target.adb_state == "device":
                was_disconnected = self._state in ("DISCONNECTED", "OFFLINE", "UNAUTHORIZED")
                serial_changed = self._serial is not None and self._serial != target.serial
                self._serial = target.serial
                if self._ever_connected and (was_disconnected or serial_changed):
                    self._state = "RECONNECTED"
                    self._reconnect_count += 1
                    # Invalidate previous lease/stateRef on reconnect (DEVICE_RECONNECTED)
                    self._active_lease = None
                    self._epoch += 1
                else:
                    self._state = "CONNECTED"
                self._ever_connected = True
            else:
                self._set_disconnected_locked()

            return self._snapshot_locked(ts)

    def acknowledge_reconnected(self) -> None:
        """Transition RECONNECTED -> CONNECTED once caller refreshed screen context."""
        with self._lock:
            if self._state == "RECONNECTED":
                self._state = "CONNECTED"

    def _set_disconnected_locked(self) -> None:
        self._state = "DISCONNECTED"
        self._active_lease = None

    def _select_device(self, devices: list[AdbDeviceInfo]) -> AdbDeviceInfo | None:
        if not devices:
            return None
        if self._preferred_serial:
            for dev in devices:
                if dev.serial == self._preferred_serial:
                    return dev
            return None
        return devices[0]

    def acquire_lease(
        self,
        holder: str,
        *,
        ttl_seconds: int = 30,
        now: datetime | None = None,
    ) -> Lease:
        """Acquire exclusive screen lease with a strictly monotonic fencing epoch."""
        if len(holder) < 8 or len(holder) > 128:
            raise ValueError("holder must be 8..128 characters")
        if ttl_seconds < 1 or ttl_seconds > 300:
            raise ValueError("ttl_seconds must be 1..300")
        ts = now or _utc_now()
        with self._lock:
            self._clear_expired_lease(ts)
            if self._active_lease is not None and self._active_lease.holder != holder:
                raise LeaseError(
                    "LEASE_HELD",
                    f"lease currently held by '{self._active_lease.holder}'",
                )
            self._epoch += 1
            lease = Lease(
                holder=holder,
                epoch=self._epoch,
                expiresAt=ts + timedelta(seconds=ttl_seconds),
                ttlSeconds=ttl_seconds,
            )
            self._active_lease = lease
            return lease

    def renew_lease(
        self,
        holder: str,
        *,
        ttl_seconds: int = 30,
        now: datetime | None = None,
    ) -> Lease:
        """Extend TTL for current active lease holder without changing epoch."""
        if ttl_seconds < 1 or ttl_seconds > 300:
            raise ValueError("ttl_seconds must be 1..300")
        ts = now or _utc_now()
        with self._lock:
            self._clear_expired_lease(ts)
            if self._active_lease is None:
                raise LeaseError("LEASE_EXPIRED", "no active lease to renew")
            if self._active_lease.holder != holder:
                raise LeaseError(
                    "LEASE_HELD",
                    f"lease held by '{self._active_lease.holder}', not '{holder}'",
                )
            renewed = Lease(
                holder=holder,
                epoch=self._active_lease.epoch,
                expiresAt=ts + timedelta(seconds=ttl_seconds),
                ttlSeconds=ttl_seconds,
            )
            self._active_lease = renewed
            return renewed

    def release_lease(self, holder: str, *, now: datetime | None = None) -> bool:
        """Release active lease if held by holder."""
        ts = now or _utc_now()
        with self._lock:
            self._clear_expired_lease(ts)
            if self._active_lease is None:
                return False
            if self._active_lease.holder != holder:
                raise LeaseError("LEASE_HELD", "cannot release lease owned by another holder")
            self._active_lease = None
            return True

    def handoff_to_human(
        self, *, ttl_seconds: int = 300, now: datetime | None = None
    ) -> Lease:
        """Preempt any agent lease with a new epoch owned by human handoff."""
        ts = now or _utc_now()
        with self._lock:
            self._epoch += 1
            lease = Lease(
                holder="owner_human_handoff",
                epoch=self._epoch,
                expiresAt=ts + timedelta(seconds=ttl_seconds),
                ttlSeconds=ttl_seconds,
            )
            self._active_lease = lease
            return lease

    def validate_fencing(
        self,
        holder: str,
        lease_epoch: int,
        *,
        now: datetime | None = None,
    ) -> None:
        """Verify fencing epoch and active holder before any device action."""
        ts = now or _utc_now()
        with self._lock:
            self._clear_expired_lease(ts)
            if lease_epoch < self._epoch:
                raise LeaseError(
                    "LEASE_STALE",
                    f"stale lease_epoch={lease_epoch} < current={self._epoch}",
                )
            if self._active_lease is None:
                raise LeaseError("LEASE_EXPIRED", "screen lease missing or expired")
            if self._active_lease.holder != holder:
                raise LeaseError("LEASE_HELD", "screen lease belongs to another holder")
            if lease_epoch != self._active_lease.epoch:
                raise LeaseError("LEASE_STALE", "lease_epoch does not match active lease")

    def status(self, *, now: datetime | None = None) -> DeviceManagerStatus:
        ts = now or _utc_now()
        with self._lock:
            self._clear_expired_lease(ts)
            return self._snapshot_locked(ts)

    def _snapshot_locked(self, now: datetime) -> DeviceManagerStatus:
        _ = now
        return DeviceManagerStatus(
            state=self._state,
            connected=self._state in ("CONNECTED", "RECONNECTED"),
            serial=self._serial,
            adb_available=self._adb_available,
            reconnect_count=self._reconnect_count,
            current_lease_epoch=self._epoch,
            active_lease=self._active_lease,
            last_polled_at=self._last_polled_at,
            last_error=self._last_error,
        )
