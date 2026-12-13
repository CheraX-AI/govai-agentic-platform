"""Check the time-limited cache with an injected clock."""

from govai_mcp.adapters.department.cache import TtlCache


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def test_hit_before_expiry_and_miss_after():
    clock = Clock()
    cache = TtlCache(10, clock=clock)
    cache.put("a", 1)
    clock.now += 9
    assert cache.get("a") == 1
    clock.now += 1
    assert cache.get("a") is None


def test_zero_seconds_always_misses():
    cache = TtlCache(0)
    cache.put("a", 1)
    assert cache.get("a") is None


def test_keys_are_separate():
    cache = TtlCache(10, clock=Clock())
    cache.put("a", 1)
    cache.put("b", 2)
    assert cache.get("a") == 1
    assert cache.get("b") == 2
    assert cache.get("c") is None


def test_full_cache_clears():
    cache = TtlCache(10, max_entries=2, clock=Clock())
    cache.put("a", 1)
    cache.put("b", 2)
    cache.put("c", 3)
    assert cache.get("a") is None
    assert cache.get("b") is None
    assert cache.get("c") == 3
