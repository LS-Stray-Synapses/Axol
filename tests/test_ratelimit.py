from modules.ratelimit import FIRST_DELAY, MAX_DELAY, WINDOW, LoginLimiter


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def test_five_failures_are_free_then_a_wait():
    clock = Clock()
    limiter = LoginLimiter(clock=clock)
    for _ in range(5):
        assert limiter.check("user:maria") == 0
        limiter.failure("user:maria")

    assert limiter.check("user:maria") == FIRST_DELAY


def test_the_wait_doubles_up_to_the_cap():
    clock = Clock()
    limiter = LoginLimiter(clock=clock)
    for _ in range(6):
        limiter.failure("k")
    assert limiter.check("k") == 2 * FIRST_DELAY
    for _ in range(20):
        limiter.failure("k")
    assert limiter.check("k") == MAX_DELAY == 15 * 60


def test_old_failures_drop_out_of_the_window():
    clock = Clock()
    limiter = LoginLimiter(clock=clock)
    for _ in range(5):
        limiter.failure("k")

    clock.now += WINDOW + 1

    assert limiter.check("k") == 0


def test_success_clears_the_key():
    limiter = LoginLimiter(clock=Clock())
    for _ in range(5):
        limiter.failure("k")

    limiter.success("k")

    assert limiter.check("k") == 0
