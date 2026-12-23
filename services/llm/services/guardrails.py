import time
from collections.abc import Callable
from enum import IntEnum


class Deadline:
    """The time one request has left. Every downstream call draws on the same budget."""

    def __init__(self, budget: float, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._ends_at = clock() + budget

    def remaining(self) -> float:
        return max(0.0, self._ends_at - self._clock())

    def share(self, cap: float, reserve: float = 0.0) -> float:
        """Time a call may use: its own cap, or what is left after the reserve."""
        return max(0.0, min(cap, self.remaining() - reserve))


class BreakerState(IntEnum):
    CLOSED = 0
    HALF_OPEN = 1
    OPEN = 2


class CircuitBreaker:
    """Stops calling a dependency that keeps failing.

    Opens after `failure_threshold` failures in a row. Once `recovery_time` has
    passed it lets one probe through at a time, and closes after
    `success_threshold` probes succeed. A failed probe opens it again.
    """

    def __init__(
        self,
        failure_threshold: int,
        recovery_time: float,
        success_threshold: int = 2,
        on_change: Callable[[BreakerState], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_time = recovery_time
        self.success_threshold = success_threshold
        self.state = BreakerState.CLOSED
        self._on_change = on_change
        self._clock = clock
        self._failures = 0
        self._successes = 0
        self._opened_at = 0.0
        self._probing = False

    def acquire(self) -> bool:
        """Ask to make a call. Every True needs a matching record_* or release."""
        if self.state is BreakerState.OPEN:
            if self._clock() - self._opened_at < self.recovery_time:
                return False
            self._successes = 0
            self._move_to(BreakerState.HALF_OPEN)
        if self.state is BreakerState.HALF_OPEN:
            if self._probing:
                return False
            self._probing = True
        return True

    def record_success(self) -> None:
        self._probing = False
        self._failures = 0
        if self.state is BreakerState.HALF_OPEN:
            self._successes += 1
            if self._successes >= self.success_threshold:
                self._move_to(BreakerState.CLOSED)

    def record_failure(self) -> None:
        self._probing = False
        self._failures += 1
        if self.state is BreakerState.HALF_OPEN or self._failures >= self.failure_threshold:
            self._opened_at = self._clock()
            self._failures = 0
            self._move_to(BreakerState.OPEN)

    def release(self) -> None:
        """Give a slot back without a verdict, e.g. when the caller hung up."""
        self._probing = False

    def _move_to(self, state: BreakerState) -> None:
        if state is self.state:
            return
        self.state = state
        if self._on_change:
            self._on_change(state)
