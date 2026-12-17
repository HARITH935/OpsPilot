"""The cache on the real redis-py clients (12.3a). Two groups:

- a Redis that isn't there (a closed port): runs everywhere, and proves the *real* client's errors are the ones the
  cache treats as "Redis is away", and that it answers quickly (the fake can't prove either);
- a real Redis server (CI: AGENT_TEST_REDIS_HOST + a redis service container): the calls the cache makes, as Redis
  understands them: SET with a TTL, string answers, INCR/DEL, and one async client across a whole run.
"""

from __future__ import annotations

import asyncio
import os
import socket
import time

import pytest
import redis
from test_consumer import make_handler, message

from app.cache import TTL_LIST, VERSION_KEY, Cache, cache_from_env, dump_summaries, parse_summaries
from app.store import IncidentFilter, IncidentSummary, MemoryStore

real = pytest.mark.skipif(not os.environ.get("AGENT_TEST_REDIS_HOST"), reason="no Redis server (AGENT_TEST_REDIS_HOST)")


def closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])  # nobody listens here once the socket is closed


async def text(cache: Cache, key: str, calls: list[str]) -> str | None:
    async def load() -> str:
        calls.append(key)
        return "answer"

    return await cache.fetch("t", key, 60, load, lambda v: v, lambda r: r)  # type: ignore[arg-type,return-value]


def test_no_host_means_no_cache() -> None:
    assert cache_from_env({}) is None
    assert cache_from_env({"REDIS_CONTROL_HOST": ""}) is None


def test_a_redis_that_is_not_there_never_fails_a_query_and_costs_well_under_a_second() -> None:
    cache = cache_from_env({"REDIS_CONTROL_HOST": "127.0.0.1", "REDIS_CONTROL_PORT": str(closed_port())})
    assert cache is not None
    calls: list[str] = []

    async def go() -> list[str | None]:
        return [await text(cache, "k", calls), await text(cache, "k", calls)]

    started = time.monotonic()
    assert asyncio.run(go()) == ["answer", "answer"]
    assert time.monotonic() - started < 2  # one refused connection, then the pause: not a timeout per query
    assert calls == ["k", "k"]  # both answered from the source
    requests, errors = cache.metrics.snapshot()
    assert errors == {("t", "get"): 1} and requests == {("t", "miss"): 2}


def test_invalidating_with_no_redis_neither_raises_nor_blocks_the_consumer() -> None:
    cache = cache_from_env({"REDIS_CONTROL_HOST": "127.0.0.1", "REDIS_CONTROL_PORT": str(closed_port())})
    assert cache is not None
    handler = make_handler()
    handler.cache = cache
    started = time.monotonic()
    assert handler.handle(message("e1", "payment-service", ("error_share_5xx",))) == "new_incident"
    assert time.monotonic() - started < 3
    errors = cache.metrics.snapshot()[1]
    assert set(errors) == {("incident", "invalidate")} and errors[("incident", "invalidate")] >= 2  # every call counted


@pytest.mark.redis
@real
def test_a_real_redis_stores_with_a_ttl_and_answers_as_text() -> None:
    host, port = os.environ["AGENT_TEST_REDIS_HOST"], int(os.environ.get("AGENT_TEST_REDIS_PORT", "6379"))
    cache = cache_from_env({"REDIS_CONTROL_HOST": host, "REDIS_CONTROL_PORT": str(port)})
    assert cache is not None
    plain = redis.Redis(host=host, port=port, decode_responses=True)
    plain.flushdb()  # a throwaway server of this job
    calls: list[str] = []

    async def go() -> None:  # one event loop for the whole run, as in the app: an async client belongs to its loop
        assert await text(cache, "k", calls) == "answer"
        assert await text(cache, "k", calls) == "answer"
        assert calls == ["k"]

    asyncio.run(go())
    assert plain.get("k") == "answer" and 0 < plain.ttl("k") <= 60
    assert cache.metrics.snapshot() == ({("t", "miss"): 1, ("t", "hit"): 1}, {})


@pytest.mark.redis
@real
def test_a_real_redis_list_pages_follow_the_version_and_invalidation_deletes() -> None:
    host, port = os.environ["AGENT_TEST_REDIS_HOST"], int(os.environ.get("AGENT_TEST_REDIS_PORT", "6379"))
    cache = cache_from_env({"REDIS_CONTROL_HOST": host, "REDIS_CONTROL_PORT": str(port)})
    assert cache is not None
    plain = redis.Redis(host=host, port=port, decode_responses=True)
    plain.flushdb()
    store = MemoryStore()
    handler = make_handler(store)
    handler.handle(message("e1", "payment-service", ("error_share_5xx",)))
    reads: list[int] = []

    async def page() -> list[str]:
        async def load() -> list[IncidentSummary]:
            reads.append(1)
            return store.list_incidents(IncidentFilter(), 10, None)

        rows = await cache.fetch_list("list", "all", load, dump_summaries, parse_summaries)
        return [r.incident_id for r in rows]

    async def go() -> None:
        assert await page() == ["det-e1"] and await page() == ["det-e1"]
        assert len(reads) == 1  # the second page came from Redis, with its datetimes intact
        handler.handle(message("e2", "order-service", ("error_share_5xx",), seconds=1200))
        cache.incident_changed("det-e2")
        assert await page() == ["det-e2", "det-e1"] and len(reads) == 2

    asyncio.run(go())
    assert plain.get(VERSION_KEY) is not None and int(plain.get(VERSION_KEY) or 0) >= 1
    # "v" + a number = the page entries; a bare "v*" would also match the counter "incidents:list:ver" (no TTL)
    pages = sorted(plain.scan_iter("incidents:list:v[0-9]*"))
    assert pages != []
    assert all(0 < plain.ttl(k) <= TTL_LIST for k in pages)
    plain.set("incident:det-e1", "x")
    cache.incident_changed("det-e1")
    assert plain.get("incident:det-e1") is None  # DEL of two names, one of them absent: fine
