"""Job state machine driven directly by protocol/jobs/job.schema.json x-transitions."""

from __future__ import annotations

import random
from functools import lru_cache

from tanbungpod.contracts import JobState, load_job_transitions

TERMINAL_STATES: frozenset[str] = frozenset({"COMPLETED", "FAILED", "CANCELLED"})
WAITING_STATES: frozenset[str] = frozenset(
    {"WAITING_APPROVAL", "WAITING_HUMAN_CONFIRM", "WAITING_HANDOFF"}
)


class JobStateError(Exception):
    """Raised when an invalid job state transition is attempted."""

    code = "JOB_STATE_CONFLICT"


@lru_cache(maxsize=1)
def _cached_transitions() -> dict[str, frozenset[str]]:
    raw = load_job_transitions()
    return {state: frozenset(targets) for state, targets in raw.items()}


def get_allowed_transitions(state: JobState) -> frozenset[str]:
    """Return the set of valid next states for the given state."""
    return _cached_transitions().get(state, frozenset())


def assert_valid_transition(current: JobState, target: JobState) -> None:
    """Validate state transition against protocol/jobs/job.schema.json x-transitions."""
    allowed = get_allowed_transitions(current)
    if target not in allowed:
        raise JobStateError(
            f"JOB_STATE_CONFLICT: transition {current} -> {target} is not allowed"
        )


def compute_backoff_seconds(
    attempt: int,
    *,
    backoff_schedule: tuple[int, ...] = (2, 8, 30),
    jitter: float = 0.2,
    rng: random.Random | None = None,
) -> float:
    """Compute retry backoff with +/- jitter per job.schema.json x-retry-policy."""
    if attempt < 1:
        raise ValueError("attempt must be >= 1")
    idx = min(attempt - 1, len(backoff_schedule) - 1)
    base = float(backoff_schedule[idx])
    if jitter <= 0:
        return base
    generator = rng or random
    factor = 1.0 + generator.uniform(-jitter, jitter)
    return max(0.1, round(base * factor, 3))
