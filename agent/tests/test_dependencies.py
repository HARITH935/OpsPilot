"""The dependency analysis (§B5.2) on the shop's REAL graph, as Jaeger gave it to the CI cluster's run of
mcp-check.sh (tests/data/mcp-recorded/jaeger.jsonl), and on small hand-made graphs for the edge cases."""

from __future__ import annotations

import json
from pathlib import Path

from app.dependencies import Link, analyse, blast_radius, graph_of, root_candidates

RECORDED = Path(__file__).parent / "data" / "mcp-recorded" / "jaeger.jsonl"


def real_links() -> list[Link]:
    for line in RECORDED.read_text(encoding="utf-8").splitlines():
        exchange = json.loads(line)
        if exchange["path"] == "/api/dependencies":
            data = json.loads(exchange["text"])["data"]
            return [Link(d["parent"], d["child"], d["callCount"]) for d in data]
    raise AssertionError("no /api/dependencies in the recording")


def chain(*services: str) -> list[Link]:
    return [Link(a, b, 10) for a, b in zip(services, services[1:], strict=False)]


def test_the_real_graph_has_the_sagas_cycle() -> None:
    got = analyse(real_links(), ["order-service"], {})
    assert got.services == ["api-gateway", "inventory-service", "order-service", "payment-service"]
    assert got.cycles == [["inventory-service", "order-service", "payment-service"]]  # Kafka events, both ways


def test_a_failing_service_behind_the_gateway_is_the_root_not_the_gateway() -> None:
    # C05's shape: order-service answers 500s, the gateway passes them on, and the detector may alarm on the gateway
    got = analyse(real_links(), ["api-gateway"], {"api-gateway": 3.0, "order-service": 12.0})
    assert got.root_candidates == ["order-service"]
    assert got.blast_radius == ["api-gateway"]  # nobody calls the gateway: the customers aren't in the graph


def test_the_gateway_is_the_root_when_only_it_fails() -> None:
    # C10's shape: the gateway's own configuration is broken; the services behind it are fine
    assert analyse(real_links(), ["api-gateway"], {"api-gateway": 8.0}).root_candidates == ["api-gateway"]


def test_inside_the_cycle_every_failing_member_is_a_candidate_worst_first() -> None:
    got = analyse(real_links(), ["order-service"], {"order-service": 5.0, "payment-service": 40.0})
    assert got.root_candidates == ["payment-service", "order-service"]
    assert got.blast_radius[0] == "order-service"
    assert set(got.blast_radius) == {"order-service", "api-gateway", "inventory-service", "payment-service"}


def test_without_cycles_the_deepest_failing_service_wins() -> None:
    graph = graph_of(chain("gateway", "orders", "payments", "bank"))
    failing = {"gateway": 2.0, "orders": 3.0, "payments": 9.0}
    assert root_candidates(graph, ["gateway"], failing) == ["payments"]  # the bank is healthy: it ends there
    assert root_candidates(graph, ["gateway"], {**failing, "bank": 1.5}) == ["bank"]  # deepest, even if milder
    assert root_candidates(graph, ["payments"], {"orders": 7.0, "payments": 2.0}) == ["payments"]  # never upwards


def test_services_jaeger_does_not_know_and_quiet_windows() -> None:
    graph = graph_of(real_links())
    assert root_candidates(graph, ["redis"], {"redis": 50.0}) == ["redis"]  # no traces of its own (C09)
    assert blast_radius(graph, ["redis"]) == ["redis"]
    assert root_candidates(graph, ["order-service", "payment-service"], {}) == ["order-service", "payment-service"]
    assert analyse([], ["order-service"], {}).root_candidates == ["order-service"]  # Jaeger had no links at all


def test_a_service_calling_itself_is_no_dependency() -> None:
    graph = graph_of([Link("orders", "orders", 5), *chain("gateway", "orders")])
    assert sorted(graph.edges) == [("gateway", "orders")]
