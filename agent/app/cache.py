"""The control-plane cache (step 12.3, ADR 0027, Part B §B5.7): GraphQL's answers kept in a Redis of their own.

    resolver → cache.fetch(...) → Redis hit? → answer
                                  miss/down → the real read (Postgres checkpoint, Prometheus, Jaeger) → store → answer

Cache-aside, three kinds of entry:
    metrics:health                        15 s   the service health + links (= Prometheus' scrape interval)
    incidents:list:v<N>:<filter-hash>     60 s   one page of the incident list; N changes whenever an incident does
    incident:<id>, incident:<id>:summary 300 s   one incident's checkpoint (no raw tool output) / its list row

**Invalidation** (`incident_changed`, called by the consumer after each write): `INCR incidents:list:ver` and `DEL` the
incident's keys. Old list keys are never read again and expire by TTL (the version-key pattern: no SCAN, no KEYS).

**Fail-open**: Redis down, slow or answering nonsense never fails a query, it just reads the real source (and counts
`cache_errors_total`). After an error, reads skip Redis for a few seconds so an outage costs one timeout, not one per
request. After a failed *invalidation*, they skip it for as long as the longest TTL: any entry written before the
failure has expired by then, so nobody is served what the failed DEL should have removed.

**Never** used by the anomaly detector or the investigation's tools: diagnosis always reads live data. Only the GraphQL
resolvers (app/graphql_api.py) and the consumer's invalidation come here.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import asdict
from datetime import datetime
from typing import Any, Protocol, TypeVar

from redis.exceptions import RedisError

from app.health import Health, LinkRow, ServiceRow
from app.state import IncidentState
from app.store import IncidentSummary

log = logging.getLogger("agent.cache")

T = TypeVar("T")

TTL_HEALTH = 15  # seconds: Prometheus scrapes every 15 s, so a younger answer would be the same numbers
TTL_LIST = 60
TTL_INCIDENT = 300
BACKOFF_S = 5.0  # after a Redis error, reads go straight to the source for this long
VERSION_KEY = "incidents:list:ver"
FAILURES = (RedisError, OSError, TimeoutError)  # what a Redis that is down, slow or cut off raises


class AsyncRedis(Protocol):
    """The two calls the resolvers need (redis.asyncio.Redis has them; so does the test fake)."""

    async def get(self, name: str) -> str | None: ...
    async def set(self, name: str, value: str, ex: int) -> Any: ...


class SyncRedis(Protocol):
    """What the consumer's thread needs: it has no event loop, so it gets a plain client."""

    def incr(self, name: str) -> int: ...
    def delete(self, *names: str) -> int: ...


class CacheMetrics:
    """`cache_requests_total{cache,result}` and `cache_errors_total{cache,operation}` (B5.7), for /metrics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()  # the event loop and the consumer's thread both count
        self._requests: dict[tuple[str, str], int] = {}
        self._errors: dict[tuple[str, str], int] = {}

    def request(self, cache: str, result: str) -> None:
        with self._lock:
            self._requests[(cache, result)] = self._requests.get((cache, result), 0) + 1

    def error(self, cache: str, operation: str) -> None:
        with self._lock:
            self._errors[(cache, operation)] = self._errors.get((cache, operation), 0) + 1

    def snapshot(self) -> tuple[dict[tuple[str, str], int], dict[tuple[str, str], int]]:
        with self._lock:
            return dict(self._requests), dict(self._errors)


class Cache:
    def __init__(
        self,
        aio: AsyncRedis,
        sync: SyncRedis,
        metrics: CacheMetrics | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._aio = aio
        self._sync = sync
        self.metrics = metrics or CacheMetrics()
        self._clock = clock
        self._skip_until = 0.0  # reads bypass Redis until this moment (monotonic seconds)

    # ── reads (the event loop) ──────────────────────────────────────────────────────────────────────────────────────
    async def fetch(
        self,
        cache: str,
        key: str,
        ttl: int,
        load: Callable[[], Awaitable[T]],
        dump: Callable[[T], str],
        parse: Callable[[str], T],
        *,
        watch_writes: bool = False,
    ) -> T:
        """The cached value, or `load()` stored under `key` for `ttl` seconds. What `load` raises goes straight up
        (an error is never cached). A `None` is never cached either: an unknown id must not fill Redis with keys.

        watch_writes: don't store if any incident changed while we were reading. The race it closes: this read starts,
        the consumer writes and invalidates, and only then do we store the (old) answer for the whole TTL."""
        if self._clock() < self._skip_until:
            self.metrics.request(cache, "miss")
            return await load()
        version = 0
        try:
            if watch_writes:
                version = await self._version()
            raw = await self._aio.get(key)
        except FAILURES as e:
            self._failed(cache, "get", e)
            self.metrics.request(cache, "miss")
            return await load()
        if raw is not None:
            try:
                value = parse(raw)
            except (ValueError, TypeError, KeyError) as e:  # an entry we can't read (an older format): as if absent
                self.metrics.error(cache, "decode")
                log.warning("cache entry %s unreadable, reading the source instead: %s", key, type(e).__name__)
            else:
                self.metrics.request(cache, "hit")
                return value
        self.metrics.request(cache, "miss")
        fresh = await load()
        if fresh is None:
            return fresh
        try:
            if watch_writes and await self._version() != version:
                return fresh
            await self._aio.set(key, dump(fresh), ex=ttl)
        except FAILURES as e:
            self._failed(cache, "set", e)
        return fresh

    async def fetch_list(
        self,
        cache: str,
        filter_key: str,
        load: Callable[[], Awaitable[T]],
        dump: Callable[[T], str],
        parse: Callable[[str], T],
    ) -> T:
        """A page of the incident list. The key carries the list's version: when any incident changes the version
        moves, so a page read before the change (even one still being stored) is never read again."""
        if self._clock() < self._skip_until:
            self.metrics.request(cache, "miss")
            return await load()
        try:
            version = await self._version()
        except FAILURES as e:
            self._failed(cache, "get", e)
            self.metrics.request(cache, "miss")
            return await load()
        return await self.fetch(cache, f"incidents:list:v{version}:{filter_key}", TTL_LIST, load, dump, parse)

    async def _version(self) -> int:
        raw = await self._aio.get(VERSION_KEY)
        return int(raw) if raw else 0

    # ── invalidation (the consumer's thread) ────────────────────────────────────────────────────────────────────────
    def incident_changed(self, incident_id: str) -> None:
        """After the incident's row is written: every list is stale and this incident's entries are too. Tried even
        while reads are skipping Redis (an outage that ends must not leave old entries behind)."""
        try:
            self._sync.incr(VERSION_KEY)
            self._sync.delete(f"incident:{incident_id}", f"incident:{incident_id}:summary")
        except FAILURES as e:
            self._failed("incident", "invalidate", e, hold=TTL_INCIDENT)

    def _failed(self, cache: str, operation: str, error: BaseException, hold: float = BACKOFF_S) -> None:
        self.metrics.error(cache, operation)
        self._skip_until = max(self._skip_until, self._clock() + hold)
        log.warning(
            "cache %s %s failed (%s): reading the source for %.0f s", cache, operation, type(error).__name__, hold
        )


def hash_of(*parts: object) -> str:
    """A short, stable key for a query's arguments (a filter, a page size, a cursor)."""
    return hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()[:16]


# ── What goes into Redis: JSON, no pickles (Redis holds nothing that could run when read) ───────────────────────────
def dump_health(health: Health) -> str:
    return json.dumps(asdict(health))


def parse_health(raw: str) -> Health:
    data = json.loads(raw)
    return Health(
        services=[ServiceRow(**s) for s in data["services"]],
        links=[LinkRow(**link) for link in data["links"]],
    )


_TIMES = ("started_at", "last_alert_at", "resolved_at", "updated_at")


def _summary_to_json(row: IncidentSummary) -> dict[str, Any]:
    data = asdict(row)
    for name in _TIMES:
        data[name] = data[name].isoformat() if data[name] else None
    return data


def _summary_from_json(data: Mapping[str, Any]) -> IncidentSummary:
    times = {name: datetime.fromisoformat(data[name]) if data[name] else None for name in _TIMES}
    return IncidentSummary(**{**data, **times})


def dump_summaries(rows: list[IncidentSummary]) -> str:
    return json.dumps([_summary_to_json(r) for r in rows])


def parse_summaries(raw: str) -> list[IncidentSummary]:
    return [_summary_from_json(d) for d in json.loads(raw)]


def dump_summary(row: IncidentSummary) -> str:
    return json.dumps(_summary_to_json(row))


def parse_summary(raw: str) -> IncidentSummary:
    return _summary_from_json(json.loads(raw))


def dump_state(state: IncidentState) -> str:
    # Without Evidence.detail (the tools' raw answers, up to 4 KB each): GraphQL never serves it, Redis need not hold it
    return state.model_dump_json(exclude={"evidence": {"__all__": {"detail"}}})


def parse_state(raw: str) -> IncidentState:
    return IncidentState.model_validate_json(raw)


def cache_from_env(env: Mapping[str, str]) -> Cache | None:
    """The cache of this pod, or None (no cache, everything read live) without REDIS_CONTROL_HOST. Short timeouts: a
    Redis that hangs must cost a query a fraction of a second, not the 10 s a socket would otherwise wait."""
    host = env.get("REDIS_CONTROL_HOST")
    if not host:
        return None
    import redis
    import redis.asyncio
    import redis.asyncio.retry
    import redis.backoff
    import redis.retry

    options: dict[str, Any] = {
        "host": host,
        "port": int(env.get("REDIS_CONTROL_PORT", "6379")),
        "password": env.get("REDIS_CONTROL_PASSWORD") or None,
        "decode_responses": True,
        "socket_connect_timeout": 0.25,
        "socket_timeout": 0.5,
    }
    # redis-py retries a failed connection 3 times with growing pauses by default (~5 s in all): the cache has its own
    # pause after an error (BACKOFF_S), so the client must fail at once. The two clients have their own Retry classes.
    no_retry = redis.backoff.NoBackoff()
    return Cache(
        redis.asyncio.Redis(**options, retry=redis.asyncio.retry.Retry(no_retry, 0)),
        redis.Redis(**options, retry=redis.retry.Retry(no_retry, 0)),
    )
