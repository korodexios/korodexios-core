"""The sign-in limiter slows password guessing per name and per address."""

from __future__ import annotations

from korodexios_core.kernel.signin_limit import FREE_TRIES, SignInLimiter


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _fail(limiter: SignInLimiter, times: int, name: str = "ann", address: str = "1.1.1.1") -> None:
    for _ in range(times):
        limiter.failed(name, address)


def test_free_tries_do_not_wait() -> None:
    limiter = SignInLimiter(Clock())
    _fail(limiter, FREE_TRIES)
    assert limiter.wait("ann", "1.1.1.1") == 0


def test_sixth_failure_waits_30_then_doubles() -> None:
    clock = Clock()
    limiter = SignInLimiter(clock)
    _fail(limiter, FREE_TRIES + 1)
    assert limiter.wait("ann", "1.1.1.1") == 30
    clock.now += 10
    assert limiter.wait("ann", "1.1.1.1") == 20
    clock.now += 20
    assert limiter.wait("ann", "1.1.1.1") == 0
    _fail(limiter, 1)
    assert limiter.wait("ann", "1.1.1.1") == 60


def test_wait_is_capped_at_900() -> None:
    limiter = SignInLimiter(Clock())
    _fail(limiter, FREE_TRIES + 30)
    assert limiter.wait("ann", "1.1.1.1") == 900


def test_other_name_from_same_address_is_held() -> None:
    limiter = SignInLimiter(Clock())
    _fail(limiter, FREE_TRIES + 1)
    assert limiter.wait("bob", "1.1.1.1") == 30
    assert limiter.wait("bob", "2.2.2.2") == 0


def test_success_clears_name_but_not_address() -> None:
    limiter = SignInLimiter(Clock())
    _fail(limiter, FREE_TRIES + 1)
    limiter.succeeded("ann", "1.1.1.1")
    assert limiter.wait("ann", "2.2.2.2") == 0
    assert limiter.wait("ann", "1.1.1.1") == 30


def test_name_and_address_keys_do_not_collide() -> None:
    limiter = SignInLimiter(Clock())
    _fail(limiter, FREE_TRIES + 1, name="9.9.9.9", address="x")
    assert limiter.wait("other", "9.9.9.9") == 0


def test_table_is_bounded() -> None:
    limiter = SignInLimiter(Clock())
    for i in range(5000):
        limiter.failed(f"user{i}", f"addr{i}")
    assert limiter.tracked() == 4096


def test_quiet_hour_restarts_the_count() -> None:
    clock = Clock()
    limiter = SignInLimiter(clock)
    _fail(limiter, FREE_TRIES + 1)
    clock.now += 3601
    _fail(limiter, 1)
    assert limiter.wait("ann", "1.1.1.1") == 0


def test_many_failures_stay_capped_and_fast() -> None:
    limiter = SignInLimiter(Clock())
    _fail(limiter, 10_000)
    assert limiter.wait("ann", "1.1.1.1") == 900


def test_begin_counts_the_attempt_at_once_and_blocks_the_seventh() -> None:
    limiter = SignInLimiter(Clock())
    assert [limiter.begin("ann", "1.1.1.1") for _ in range(FREE_TRIES + 1)] == [0] * 6
    assert limiter.begin("ann", "1.1.1.1") == 30


def test_settle_ok_clears_the_name_and_withdraws_the_attempt_from_the_address() -> None:
    limiter = SignInLimiter(Clock())
    _fail(limiter, FREE_TRIES, "other", "1.1.1.1")
    assert limiter.begin("ann", "1.1.1.1") == 0  # the address is now at six, blocked
    limiter.settle("ann", "1.1.1.1", ok=True)
    assert limiter.wait("ann", "1.1.1.1") == 0
    assert limiter.begin("other", "1.1.1.1") == 0
    limiter.settle("other", "1.1.1.1", ok=False)
    assert limiter.wait("zed", "1.1.1.1") == 30, "failures stay counted"
