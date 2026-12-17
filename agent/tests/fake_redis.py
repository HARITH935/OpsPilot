"""A Redis for tests that need none: a dict that speaks the few calls app/cache.py makes, async and sync, and can be
told to fail. It does not expire keys by itself (`ttls` records what each was stored with; `expire` removes one)."""

from __future__ import annotations

from redis.exceptions import ConnectionError as RedisConnectionError


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.ttls: dict[str, int] = {}
        self.down = False  # True: every call raises what a Redis that is away raises
        self.calls: list[str] = []  # "GET key", "SET key", "INCR key", "DEL key": what the cache really asked of Redis

    def _call(self, line: str) -> None:
        self.calls.append(line)
        if self.down:
            raise RedisConnectionError("fake Redis is down")

    async def get(self, name: str) -> str | None:
        self._call(f"GET {name}")
        return self.data.get(name)

    async def set(self, name: str, value: str, ex: int) -> bool:
        self._call(f"SET {name}")
        self.data[name] = value
        self.ttls[name] = ex
        return True

    def incr(self, name: str) -> int:
        self._call(f"INCR {name}")
        self.data[name] = str(int(self.data.get(name, "0")) + 1)
        return int(self.data[name])

    def delete(self, *names: str) -> int:
        removed = 0
        for name in names:
            self._call(f"DEL {name}")
            removed += self.data.pop(name, None) is not None
            self.ttls.pop(name, None)
        return removed

    def expire(self, name: str) -> None:
        """What a TTL running out does."""
        self.data.pop(name, None)
        self.ttls.pop(name, None)

    def keys(self, prefix: str) -> list[str]:
        return sorted(k for k in self.data if k.startswith(prefix))

    def count(self, verb: str) -> int:
        return sum(1 for c in self.calls if c.startswith(verb + " "))
