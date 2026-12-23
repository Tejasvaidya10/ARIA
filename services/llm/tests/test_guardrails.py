from services.llm.services.guardrails import BreakerState, CircuitBreaker, Deadline


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def test_deadline_shares_shrink_with_the_budget() -> None:
    clock = Clock()
    deadline = Deadline(10, clock)
    assert deadline.share(5) == 5
    clock.now += 7
    assert deadline.share(5) == 3
    assert deadline.share(5, reserve=1) == 2
    clock.now += 7
    assert deadline.share(5) == 0


def make_breaker(clock: Clock, seen: list[BreakerState] | None = None) -> CircuitBreaker:
    changes = [] if seen is None else seen
    return CircuitBreaker(3, recovery_time=15, on_change=changes.append, clock=clock)


def trip(breaker: CircuitBreaker) -> None:
    for _ in range(3):
        assert breaker.acquire()
        breaker.record_failure()


def test_breaker_opens_only_after_failures_in_a_row() -> None:
    breaker = make_breaker(Clock())
    breaker.record_failure()
    breaker.record_failure()
    breaker.record_success()
    breaker.record_failure()
    breaker.record_failure()
    assert breaker.acquire()
    breaker.record_failure()
    assert not breaker.acquire()


def test_breaker_recovers_through_single_probes() -> None:
    clock, seen = Clock(), list[BreakerState]()
    breaker = make_breaker(clock, seen)
    trip(breaker)

    clock.now += 15
    assert breaker.acquire()
    assert not breaker.acquire(), "only one probe at a time"
    breaker.record_success()
    assert breaker.acquire()
    breaker.record_success()
    assert seen == [BreakerState.OPEN, BreakerState.HALF_OPEN, BreakerState.CLOSED]


def test_failed_probe_opens_the_breaker_again() -> None:
    clock = Clock()
    breaker = make_breaker(clock)
    trip(breaker)
    clock.now += 15
    assert breaker.acquire()
    breaker.record_failure()
    assert breaker.state is BreakerState.OPEN
    clock.now += 14
    assert not breaker.acquire()


def test_released_probe_does_not_block_the_next_one() -> None:
    clock = Clock()
    breaker = make_breaker(clock)
    trip(breaker)
    clock.now += 15
    assert breaker.acquire()
    breaker.release()
    assert breaker.acquire()
