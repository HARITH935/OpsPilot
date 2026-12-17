"""The control-plane cache (12.3a, ADR 0027): the cache on its own, then through GraphQL and the consumer.
A fake Redis (tests/fake_redis.py) stands in for the server; test_cache_redis.py runs the same cache on a real one."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, TypeVar

import pytest
from conftest import T0
from fake_redis import FakeRedis
from langgraph.checkpoint.memory import InMemorySaver
from test_consumer import make_handler, message
from test_graphql import add
from test_investigation import FakeTools

from app import state as model
from app.cache import (
    BACKOFF_S,
    TTL_HEALTH,
    TTL_INCIDENT,
    TTL_LIST,
    VERSION_KEY,
    Cache,
    dump_health,
    dump_state,
    dump_summaries,
    hash_of,
    parse_health,
    parse_state,
    parse_summaries,
)
from app.consumer import Counters
from app.graph import build_graph, current, serializer
from app.graphql_api import Context, load_state, schema
from app.health import Health, HealthUnavailable, LinkRow, ServiceRow
from app.main import metrics_text
from app.store import IncidentFilter, MemoryStore

T = TypeVar("T")


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make_cache(redis: FakeRedis | None = None, clock: Clock | None = None) -> tuple[Cache, FakeRedis, Clock]:
    redis = redis or FakeRedis()
    clock = clock or Clock()
    return Cache(redis, redis, clock=clock), redis, clock


def counted(cache: Cache) -> tuple[dict[tuple[str, str], int], dict[tuple[str, str], int]]:
    return cache.metrics.snapshot()


async def fetch_text(cache: Cache, key: str, load: Callable[[], Awaitable[str | None]], **kw: Any) -> str | None:
    return await cache.fetch("t", key, 60, load, lambda v: v, lambda r: r, **kw)  # type: ignore[arg-type,return-value]


class Source:
    """What the cache protects: counts how often the real read happens."""

    def __init__(self, value: str | None = "answer") -> None:
        self.value = value
        self.reads = 0

    async def __call__(self) -> str | None:
        self.reads += 1
        return self.value


# ── The cache on its own ────────────────────────────────────────────────────────────────────────────────────────────
def test_a_miss_reads_the_source_and_stores_it_with_its_ttl_then_a_hit_does_not() -> None:
    cache, redis, _ = make_cache()
    source = Source()
    assert asyncio.run(fetch_text(cache, "k", source)) == "answer"
    assert asyncio.run(fetch_text(cache, "k", source)) == "answer"
    assert source.reads == 1
    assert redis.ttls == {"k": 60}
    assert counted(cache) == ({("t", "miss"): 1, ("t", "hit"): 1}, {})


def test_an_error_from_the_source_goes_up_and_is_never_stored() -> None:
    cache, redis, _ = make_cache()

    async def failing() -> str:
        raise HealthUnavailable("prometheus is away")

    with pytest.raises(HealthUnavailable):
        asyncio.run(fetch_text(cache, "k", failing))
    assert redis.data == {}  # the next request asks again instead of being told "unavailable" for a minute


def test_nothing_is_not_stored_so_unknown_ids_do_not_fill_redis() -> None:
    cache, redis, _ = make_cache()
    source = Source(None)
    assert asyncio.run(fetch_text(cache, "incident:nope", source)) is None
    assert asyncio.run(fetch_text(cache, "incident:nope", source)) is None
    assert redis.data == {} and source.reads == 2


def test_redis_down_costs_one_failed_call_then_the_source_is_read_directly_until_the_pause_ends() -> None:
    cache, redis, clock = make_cache()
    redis.down = True
    source = Source()
    assert asyncio.run(fetch_text(cache, "k", source)) == "answer"  # fail-open: the query still answers
    assert counted(cache)[1] == {("t", "get"): 1}
    calls = len(redis.calls)
    assert asyncio.run(fetch_text(cache, "k", source)) == "answer"
    assert len(redis.calls) == calls  # the pause: Redis isn't even asked, so an outage doesn't cost a timeout each
    assert source.reads == 2
    redis.down = False
    clock.now += BACKOFF_S + 1
    assert asyncio.run(fetch_text(cache, "k", source)) == "answer"
    assert asyncio.run(fetch_text(cache, "k", source)) == "answer"  # and it is a cache again
    assert source.reads == 3 and redis.count("SET") == 1


def test_an_entry_that_cannot_be_read_is_replaced_not_served() -> None:
    cache, redis, _ = make_cache()
    redis.data["incident:x"] = "{ not json"
    source = Source()

    async def go() -> object:
        return await cache.fetch("incident", "incident:x", 60, source, lambda v: v, parse_summaries)  # type: ignore[arg-type]

    asyncio.run(go())
    assert counted(cache)[1] == {("incident", "decode"): 1}
    assert redis.data["incident:x"] == "answer"  # the next lookup finds a good entry


def test_a_value_stored_while_an_incident_changed_is_not_kept() -> None:
    """The race: our read starts, the consumer writes + invalidates, then we would keep the old answer 5 minutes."""
    cache, redis, _ = make_cache()

    async def reads_while_the_consumer_writes() -> str:
        cache.incident_changed("x")  # the consumer, in its own thread, between our read and our store
        return "old"

    assert asyncio.run(fetch_text(cache, "incident:x", reads_while_the_consumer_writes, watch_writes=True)) == "old"
    assert "incident:x" not in redis.data
    # ...and without watching, the same sequence keeps it: the guard is what holds the line
    assert asyncio.run(fetch_text(cache, "plain", reads_while_the_consumer_writes)) == "old"
    assert redis.data["plain"] == "old"


def test_invalidation_moves_the_list_version_and_removes_the_incidents_keys() -> None:
    cache, redis, _ = make_cache()
    redis.data.update({"incident:det-e1": "a", "incident:det-e1:summary": "b", "incident:det-e2": "c"})
    cache.incident_changed("det-e1")
    assert redis.keys("incident:") == ["incident:det-e2"]  # only that incident's
    assert redis.data[VERSION_KEY] == "1"
    cache.incident_changed("det-e2")
    assert redis.data[VERSION_KEY] == "2"


def test_a_list_page_is_read_again_after_any_incident_changes_and_the_old_page_is_left_to_expire() -> None:
    cache, redis, _ = make_cache()
    source = Source()

    async def page() -> str | None:
        return await cache.fetch_list("list", "abc", source, lambda v: v, lambda r: r)  # type: ignore[arg-type,return-value]

    asyncio.run(page())
    asyncio.run(page())
    assert source.reads == 1 and redis.keys("incidents:list:v0:") == ["incidents:list:v0:abc"]
    assert redis.ttls["incidents:list:v0:abc"] == TTL_LIST
    cache.incident_changed("det-e1")
    asyncio.run(page())
    assert source.reads == 2 and redis.keys("incidents:list:v1:") == ["incidents:list:v1:abc"]
    assert "incidents:list:v0:abc" in redis.data  # never read again; its TTL removes it (no SCAN, no KEYS)


def test_a_failed_invalidation_makes_reads_skip_redis_for_as_long_as_the_longest_ttl() -> None:
    cache, redis, clock = make_cache()
    redis.data["k"] = "stale-from-before"  # what the DEL that failed should have removed
    redis.down = True
    cache.incident_changed("det-e1")  # Redis was away: nothing was invalidated
    assert counted(cache)[1] == {("incident", "invalidate"): 1}
    redis.down = False
    calls = len(redis.calls)
    source = Source("fresh")
    clock.now += TTL_INCIDENT - 1
    assert asyncio.run(fetch_text(cache, "k", source)) == "fresh"  # not the stale entry, though Redis is back
    assert len(redis.calls) == calls  # Redis wasn't even asked
    clock.now += 2  # by now every entry from before the failure has expired by itself (a real Redis; this fake doesn't)
    assert asyncio.run(fetch_text(cache, "k", source)) == "stale-from-before"
    assert len(redis.calls) > calls  # reads use Redis again


def test_the_ttls_are_the_ones_part_b_asks_for() -> None:
    assert (TTL_HEALTH, TTL_LIST, TTL_INCIDENT) == (15, 60, 300)  # health = the scrape interval; list; one incident


def test_metrics_text_carries_the_cache_counters_in_prometheus_format() -> None:
    cache, redis, _ = make_cache()
    asyncio.run(fetch_text(cache, "k", Source()))
    asyncio.run(fetch_text(cache, "k", Source()))
    redis.down = True
    cache.incident_changed("det-e1")
    text = metrics_text(Counters(), None, cache.metrics)
    assert 'cache_requests_total{cache="t",result="hit"} 1' in text
    assert 'cache_requests_total{cache="t",result="miss"} 1' in text
    assert 'cache_errors_total{cache="incident",operation="invalidate"} 1' in text
    assert "# TYPE cache_requests_total counter" in text and "# TYPE cache_errors_total counter" in text
    assert "cache_requests_total" not in metrics_text(Counters())  # no cache configured: no cache series


def test_key_hash_is_stable_and_tells_arguments_apart() -> None:
    assert hash_of("OPEN", None, 20, None) == hash_of("OPEN", None, 20, None)
    assert hash_of("OPEN", None, 20, None) != hash_of("OPEN", None, 21, None)
    assert hash_of("OPEN", None, 20, None) != hash_of(None, "OPEN", 20, None)


# ── What goes into Redis ────────────────────────────────────────────────────────────────────────────────────────────
def test_health_survives_the_round_trip_with_no_data_still_null() -> None:
    health = Health(
        services=[ServiceRow("order-service", 12.5, 0.02, 0.31), ServiceRow("payment-service", None, None, None)],
        links=[LinkRow("api-gateway", "order-service", 900)],
    )
    assert parse_health(dump_health(health)) == health


def test_summaries_survive_the_round_trip_times_and_nulls_included() -> None:
    world = World()
    add(world, "e1", "payment-service", 0)  # type: ignore[arg-type]
    resolved = current(world.graph, "det-e1").model_copy(update={"status": "resolved"})
    world.store.record(resolved, T0 + timedelta(minutes=7))
    rows = world.store.list_incidents(IncidentFilter(), 10, None)
    assert rows and rows[0].resolved_at is not None and rows[0].mttr_seconds == 420.0
    assert parse_summaries(dump_summaries(rows)) == rows


def test_a_cached_incident_leaves_out_the_tools_raw_output_and_keeps_everything_else() -> None:
    world = World()
    add(world, "e2", "order-service", 10, tools=FakeTools())  # type: ignore[arg-type]
    state = current(world.graph, "det-e2")
    assert state.evidence and all(e.detail for e in state.evidence)  # the checkpoint does hold the raw answers
    text = dump_state(state)
    assert '"detail"' not in text  # ...and Redis does not
    back = parse_state(text)
    assert [(e.data_ref, e.summary, e.query) for e in back.evidence] == [
        (e.data_ref, e.summary, e.query) for e in state.evidence
    ]
    assert back.timeline == state.timeline and back.root_candidates == state.root_candidates


# ── Through GraphQL ─────────────────────────────────────────────────────────────────────────────────────────────────
class CountingStore(MemoryStore):
    def __init__(self) -> None:
        super().__init__()
        self.reads = {"list": 0, "summary": 0}

    def list_incidents(self, *args: Any, **kwargs: Any) -> Any:
        self.reads["list"] += 1
        return super().list_incidents(*args, **kwargs)

    def get_summary(self, *args: Any, **kwargs: Any) -> Any:
        self.reads["summary"] += 1
        return super().get_summary(*args, **kwargs)


class CountingHealth:
    def __init__(self) -> None:
        self.reads = 0
        self.fail = False

    def read(self) -> Health:
        self.reads += 1
        if self.fail:
            raise HealthUnavailable("service health is unavailable (ToolError)")
        return Health([ServiceRow("order-service", 12.5, 0.02, 0.31)], [LinkRow("api-gateway", "order-service", 900)])


@dataclass
class World:
    store: CountingStore = field(default_factory=CountingStore)
    graph: Any = field(default_factory=lambda: build_graph(InMemorySaver(serde=serializer())))
    redis: FakeRedis = field(default_factory=FakeRedis)
    clock: Clock = field(default_factory=Clock)
    health: CountingHealth = field(default_factory=CountingHealth)
    state_reads: list[str] = field(default_factory=list)
    cache: Cache | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        self.cache = Cache(self.redis, self.redis, clock=self.clock)

    def run(self, query: str) -> dict[str, Any]:
        def read(incident_id: str) -> model.IncidentState | None:
            self.state_reads.append(incident_id)
            return load_state(self.graph, incident_id)

        context = Context(store=self.store, load_state=read, health=self.health, cache=self.cache)
        result = asyncio.run(schema.execute(query, context_value=context))
        return {"data": result.data, "errors": [e.message for e in result.errors or []]}


LIST = "{ incidents { edges { node { id status } } } }"
DETAIL = '{ incident(id: "det-e2") { status evidence { summary } timeline { step } } }'


@pytest.fixture
def world() -> World:
    w = World()
    add(w, "e1", "payment-service", 0)  # type: ignore[arg-type]
    add(w, "e2", "order-service", 10, tools=FakeTools())  # type: ignore[arg-type]
    return w


def test_the_second_list_query_does_not_touch_the_database(world: World) -> None:
    first = world.run(LIST)
    reads = world.store.reads["list"]
    assert world.run(LIST) == first
    assert world.store.reads["list"] == reads  # served from Redis
    assert world.run(LIST.replace("incidents {", "incidents(first: 1) {")) != first  # another page: its own entry
    assert world.store.reads["list"] == reads + 1


def test_an_incident_opens_its_checkpoint_once_across_requests(world: World) -> None:
    first = world.run(DETAIL)
    assert first["errors"] == [] and first["data"]["incident"]["evidence"]
    reads = len(world.state_reads)
    assert reads == 1
    assert world.run(DETAIL) == first
    assert len(world.state_reads) == reads
    assert world.store.reads["summary"] == 1  # the row too


def test_graphql_through_the_cache_gives_exactly_the_answers_it_gives_without_one(world: World) -> None:
    with_cache = [world.run(q) for q in (LIST, DETAIL, DETAIL, LIST)]
    world.cache = None
    assert [world.run(q) for q in (LIST, DETAIL, DETAIL, LIST)] == with_cache


def test_an_unknown_incident_is_answered_null_and_not_stored(world: World) -> None:
    assert world.run('{ incident(id: "nope") { id } }')["data"] == {"incident": None}
    assert world.redis.keys("incident:nope") == []


def test_service_health_is_read_once_per_15_seconds_and_a_failure_is_not_remembered(world: World) -> None:
    query = "{ serviceHealth { name errorShare } serviceLinks { calls } }"
    world.run(query)
    reads = world.health.reads
    world.run(query)
    assert world.health.reads == reads
    assert world.redis.ttls["metrics:health"] == TTL_HEALTH
    world.redis.expire("metrics:health")
    world.health.fail = True
    assert world.run(query)["errors"] == ["service health is unavailable (ToolError)"]
    world.health.fail = False
    assert world.run(query)["errors"] == []  # the next request asks again


def test_redis_being_down_does_not_change_a_single_answer(world: World) -> None:
    good = [world.run(q) for q in (LIST, DETAIL)]
    world.redis.down = True
    world.redis.data.clear()
    assert [world.run(q) for q in (LIST, DETAIL)] == good


# ── The consumer tells the cache what changed ───────────────────────────────────────────────────────────────────────
def test_what_the_consumer_writes_is_visible_to_the_next_query() -> None:
    cache, redis, _ = make_cache()
    handler = make_handler()
    handler.cache = cache
    world = World(store=handler.store, graph=handler.graph, redis=redis)  # type: ignore[arg-type]
    world.cache = cache
    detail = '{ incident(id: "det-e1") { timeline { step } } }'
    ids = lambda r: [e["node"]["id"] for e in r["data"]["incidents"]["edges"]]  # noqa: E731

    handler.handle(message("e1", "payment-service", ("error_share_5xx",)))
    assert ids(world.run(LIST)) == ["det-e1"]
    steps = len(world.run(detail)["data"]["incident"]["timeline"])
    assert "incident:det-e1" in redis.data and "incident:det-e1:summary" in redis.data

    handler.handle(message("e2", "api-gateway", ("error_share_5xx",), seconds=60))  # joins det-e1 a minute later
    assert "incident:det-e1" not in redis.data and "incident:det-e1:summary" not in redis.data  # it changed: dropped
    assert len(world.run(detail)["data"]["incident"]["timeline"]) > steps  # and the new steps show at once

    cached = redis.keys("incident:")
    handler.handle(message("e3", "order-service", ("error_share_5xx",), seconds=1200))  # another incident, 20 min on
    assert redis.keys("incident:") == [*cached]  # det-e1 did not change: its entries stay
    assert ids(world.run(LIST)) == ["det-e3", "det-e1"]  # but every list is new: the new incident is there already


class Probe(FakeTools):
    """Looks at the incident list from inside the investigation, the first time a tool is called."""

    def __init__(self, look: Callable[[], Any]) -> None:
        super().__init__()
        self.look = look
        self.looked: list[Any] = []

    def call(self, *args: Any, **kwargs: Any) -> Any:
        if not self.looked:
            self.looked.append(self.look())  # one look is enough; the specialists run side by side
        return super().call(*args, **kwargs)


def test_the_list_shows_a_new_incident_while_it_is_still_being_investigated() -> None:
    """12.6: a visitor must be able to watch an incident appear, not find it when its investigation has ended. The
    list page was cached (empty) just before the alert; assign() and each step must have invalidated it."""
    cache, redis, _ = make_cache()
    handler = make_handler()
    handler.cache = cache
    world = World(store=handler.store, graph=handler.graph, redis=redis)  # type: ignore[arg-type]
    world.cache = cache
    page = "{ incidents { edges { node { id severity status services } } } }"
    nodes = lambda: [e["node"] for e in world.run(page)["data"]["incidents"]["edges"]]  # noqa: E731
    assert nodes() == [] and nodes() == []  # cached: the second read did not reach the store

    probe = Probe(nodes)
    handler.tools = lambda: nullcontext(probe)  # type: ignore[assignment,return-value]
    handler.handle(message("e1", "payment-service", ("error_share_5xx",)))

    [during] = probe.looked
    assert [n["id"] for n in during] == ["det-e1"]  # there, though no investigation had ended
    assert during[0]["severity"] == "SEV1"  # triage had already been recorded
    assert during[0]["services"] == ["payment-service"]
    assert nodes()[0]["severity"] == "SEV1"  # and still right at the end


def test_the_incidents_row_follows_every_step_and_ends_on_the_final_state() -> None:
    handler = make_handler()
    rows: list[Any] = []
    original = handler.store.record

    def spy(state: model.IncidentState, now: Any) -> None:
        original(state, now)
        rows.append((state.severity, state.status, len(state.timeline)))

    handler.store.record = spy  # type: ignore[method-assign]
    handler.tools = lambda: nullcontext(FakeTools())  # type: ignore[assignment,return-value]
    handler.handle(message("e1", "payment-service", ("error_share_5xx",)))
    lengths = [n for _, _, n in rows]
    assert len(rows) >= 4  # the input, triage, the investigation's steps
    assert lengths == sorted(lengths) and lengths[0] == 0 and lengths[-1] > lengths[1]  # it grows, step by step
    final = current(handler.graph, "det-e1")
    assert rows[-1] == (final.severity, final.status, len(final.timeline))  # the last write is the finished state
    summary = handler.store.get_summary("det-e1")
    assert summary is not None and summary.severity == final.severity and summary.status == final.status


def test_a_redelivered_alert_also_tells_the_cache() -> None:
    cache, redis, _ = make_cache()
    handler = make_handler()
    handler.cache = cache
    handler.handle(message("e1", "payment-service", ("error_share_5xx",)))
    version = redis.data[VERSION_KEY]
    assert handler.handle(message("e1", "payment-service", ("error_share_5xx",))) == "duplicate"
    assert redis.data[VERSION_KEY] != version  # the repaired row is new to every list


def test_the_cache_is_told_only_after_the_row_is_written() -> None:
    """Told first, a reader could refill the cache from the old row in between and keep it for the whole TTL."""
    cache, _, _ = make_cache()
    handler = make_handler()
    handler.cache = cache
    seen: list[object] = []
    original = cache.incident_changed

    def spy(incident_id: str) -> None:
        seen.append(handler.store.get_summary(incident_id))  # what a reader would find at this very moment
        original(incident_id)

    cache.incident_changed = spy  # type: ignore[method-assign]
    handler.handle(message("e1", "payment-service", ("error_share_5xx",)))
    # Told after assign() (a bare row), then after each step of the graph: the input, then triage (the severity)
    assert len(seen) == 3 and all(row is not None for row in seen)
    assert [row.severity for row in seen if row is not None] == [None, None, "SEV1"]


def test_the_consumer_goes_on_when_the_cache_is_down() -> None:
    cache, redis, _ = make_cache()
    handler = make_handler()
    handler.cache = cache
    redis.down = True
    assert handler.handle(message("e1", "payment-service", ("error_share_5xx",))) == "new_incident"
    assert handler.store.get_summary("det-e1") is not None  # the incident is saved, the alert is not retried
    errors = counted(cache)[1]
    assert set(errors) == {("incident", "invalidate")} and errors[("incident", "invalidate")] >= 2  # told at every step


def test_a_handler_without_a_cache_works_as_before() -> None:
    handler = make_handler()
    assert handler.cache is None
    assert handler.handle(message("e1")) == "new_incident"
