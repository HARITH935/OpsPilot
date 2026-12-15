"""Dependency analysis (Part B §B5.2, step 9.3): who calls whom, as a directed graph (NetworkX) built from Jaeger's
links, and two answers taken from it by plain code, no LLM:

- the **blast radius**: the alerting services and every service that depends on them, directly or not. A
  breadth-first search (BFS) against the arrows: whoever calls a failing service is hit too.
- the **root candidates**: walking from the alerting services along their dependencies to the deepest ones that fail.
  A failing service whose own dependencies are healthy is where the trouble starts; the services above it only pass
  the failure on.

The shop's graph has **cycles**. The saga's Kafka events go both ways (order → inventory and inventory → order, the
same for payment), and Jaeger links a producer to its consumer. A graph with a cycle has no topological order ("A
before B" is impossible when B also comes before A), so the walk runs on the graph's **condensation**: each strongly
connected component (a group of services that can all reach each other) becomes one node, and what remains has no
cycles. Inside one component the order is unknown, so every failing member of a deepest failing component is a
candidate, the most anomalous first.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

import networkx as nx


@dataclass(frozen=True)
class Link:
    caller: str  # Jaeger's "parent": the service that called, or produced the Kafka event
    callee: str  # its "child": the service called, or the event's consumer
    calls: int


@dataclass(frozen=True)
class Analysis:
    services: list[str]  # every service in the graph, sorted
    blast_radius: list[str]  # the alerting services first, then the services that depend on them, nearest first
    root_candidates: list[str]  # the most anomalous first; never empty
    cycles: list[list[str]]  # the groups of services that reach each other (sorted), for the record


def graph_of(links: Iterable[Link]) -> nx.DiGraph:
    graph = nx.DiGraph()
    for link in links:
        if link.caller != link.callee:  # a service calling itself says nothing about who depends on whom
            graph.add_edge(link.caller, link.callee, calls=link.calls)
    return graph


def blast_radius(graph: nx.DiGraph, alerting: Iterable[str]) -> list[str]:
    """The alerting services, then the services that (transitively) call them, nearest first. An alerting service
    Jaeger doesn't know (no traces in the window) is still in it, alone."""
    reverse = graph.reverse(copy=False)  # arrows turned around: from a service to those that call it
    found: dict[str, None] = {}  # a dict keeps the order things were added, without duplicates
    starts = list(dict.fromkeys(alerting))
    for service in starts:
        found[service] = None
    for service in starts:
        if service in reverse:
            for caller in nx.bfs_tree(reverse, service):  # breadth first: the direct callers, then theirs
                found[caller] = None
    return list(found)


def root_candidates(graph: nx.DiGraph, alerting: Iterable[str], failing: Mapping[str, float]) -> list[str]:
    """The deepest failing services below the alerting ones. `failing`: each failing service and how far out of the
    ordinary it is (×, higher = worse). No failing service reachable (or no graph): the alerting services themselves,
    the failing ones first."""
    starts = list(dict.fromkeys(alerting))

    def worst_first(services: Iterable[str]) -> list[str]:
        return sorted(set(services), key=lambda s: (-failing.get(s, 0.0), s))

    known = [s for s in starts if s in graph]
    if not known:
        return worst_first(starts)
    condensed = nx.condensation(graph)  # one node per strongly connected component; no cycles left
    component_of: dict[str, int] = condensed.graph["mapping"]
    members: dict[int, set[str]] = {c: condensed.nodes[c]["members"] for c in condensed}

    reachable: set[int] = set()
    for service in known:
        start = component_of[service]
        reachable |= {start} | nx.descendants(condensed, start)  # the alerting service and all it depends on
    failing_components = {c for c in reachable if members[c] & failing.keys()}
    deepest = [c for c in failing_components if not nx.descendants(condensed, c) & failing_components]
    candidates = [s for c in deepest for s in members[c] if s in failing]
    return worst_first(candidates) if candidates else worst_first(starts)


def analyse(links: Iterable[Link], alerting: Iterable[str], failing: Mapping[str, float]) -> Analysis:
    graph = graph_of(links)
    alerting = list(dict.fromkeys(alerting))
    cycles = [sorted(c) for c in nx.strongly_connected_components(graph) if len(c) > 1]
    return Analysis(
        services=sorted(graph.nodes),
        blast_radius=blast_radius(graph, alerting),
        root_candidates=root_candidates(graph, alerting, failing),
        cycles=sorted(cycles),
    )
