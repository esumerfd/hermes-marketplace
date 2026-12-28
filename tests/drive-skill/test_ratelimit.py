"""Token bucket rate limiter."""

from drive_skill.ratelimit import TokenBucket


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.slept = []

    def time(self):
        return self.now

    def sleep(self, s):
        self.slept.append(s)
        self.now += s


def bucket(c):
    return TokenBucket(rate=20, capacity=20, clock=c.time, sleep=c.sleep)


def test_allows_burst_up_to_capacity_without_sleeping():
    c = FakeClock()
    b = bucket(c)
    for _ in range(20):
        b.acquire()
    assert c.slept == []


def test_sleeps_when_empty():
    c = FakeClock()
    b = bucket(c)
    for _ in range(21):
        b.acquire()
    assert len(c.slept) == 1
    assert abs(c.slept[0] - 0.05) < 1e-9


def test_refills_over_time():
    c = FakeClock()
    b = bucket(c)
    for _ in range(20):
        b.acquire()
    c.now += 1.0
    for _ in range(20):
        b.acquire()
    assert c.slept == []
