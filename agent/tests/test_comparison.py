"""Step 9.10 (ADR 0039): each metric now against before the trouble, and when things were rolled out."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from conftest import T0

from app.comparison import HEAP, MEASURES, Measure, asked, biggest, heap_line, line, moves
from app.investigation import _pods_line, _rollout_line
from app.tools import ToolAnswer
from mcp_servers.common import iso
from mcp_servers.prometheus import PromQL

CPU = next(m for m in MEASURES if m.what == "CPU cores")
PODS = next(m for m in MEASURES if m.what == "pods ready")
CANCELLED = next(m for m in MEASURES if m.what.startswith("orders cancelled"))


def answer(data: dict[str, Any]) -> ToolAnswer:
    return ToolAnswer("x", "y", {}, ok=True, text="{}", data=data)


def pairs(label: str, **values: tuple[float | str | None, float | str | None]) -> ToolAnswer:
    """now, before per name; None: the series is not in the answer."""
    found = [
        {"labels": {label: name.replace("_", "-"), "when": when}, "last": v}
        for name, both in values.items()
        for when, v in zip(("now", "before"), both, strict=True)
        if v is not None
    ]
    return answer({"series": found})


def test_every_query_fits_the_tools_limit_and_asks_both_moments() -> None:
    limit = next(m.max_length for m in PromQL.__metadata__[0].metadata if hasattr(m, "max_length"))
    for measure in MEASURES:
        query = asked(measure, T0, T0 - timedelta(hours=1))
        assert len(query) <= limit, (measure.what, len(query))
        assert query.count("(") == query.count(")") and query.count("{") == query.count("}"), measure.what
        assert "[10m:30s] offset 3600s" in query and '"when", "now"' in query and '"when", "before"' in query
    assert len(HEAP) <= limit and len({m.what for m in MEASURES}) == len(MEASURES)


def test_what_moved_comes_first() -> None:
    cpu = pairs("container", order_service=(0.2, 0.19), inventory_service=(1.04, 0.11), api_gateway=(0.1, 0.4))
    assert line(CPU, cpu) == (
        "CPU cores: inventory-service UP to 1.04 (before 0.11); api-gateway DOWN to 0.1 (before 0.4); "
        "order-service 0.2 (before 0.19)"
    )


def test_a_workload_whose_pods_are_all_gone_is_seen() -> None:
    gone = pairs("statefulset", redis=(0.0, 1.0))
    assert line(PODS, gone) == "pods ready: redis DOWN to 0 (before 1)"


def test_a_hair_is_no_move_and_missing_numbers_are_not_zero() -> None:
    assert not moves(CPU, pairs("container", a=(0.05, 0.01)))[0].moved  # 5 times more of nothing
    assert not moves(CPU, pairs("container", a=(1.0, None)))[0].moved  # no "before": nothing to compare with
    assert moves(CANCELLED, pairs("reason", PAYMENT_FAILED=(12.0, None)))[0].moved  # a counter's first time: from 0
    assert moves(CPU, pairs("container", a=("NaN", "NaN"))) == []
    assert line(CPU, answer({"series": []})) == "CPU cores: no data"


def test_the_ranking_names_the_biggest_change_of_all_metrics() -> None:
    wait = Measure("wait", "x", 0.002)
    found = [*moves(CPU, pairs("container", a=(1.0, 0.1))), *moves(wait, pairs("job", b=(0.5, 0.001), c=(1, 1)))]
    assert biggest(found) == (
        "what changed most against before the trouble: wait: b UP to 0.5 (before 0.001); CPU cores: a UP to 1 (before "
        "0.1)"
    )
    assert biggest([]).endswith("nothing by half or more")


def test_a_leak_climbs_and_a_sawtooth_does_not() -> None:
    def heap(*mb: float) -> str:
        samples = [[iso(T0), v * 1e6] for v in mb]
        return heap_line(answer({"series": [{"labels": {"job": "s"}, "last": 1, "samples": samples}]}))

    assert heap(60, 50, 52, 80, 110, 140).endswith(
        "60 → 50 → 52 → 80 → 110 → 140 MB (CLIMBING without a drop since 50 MB)"
    )
    assert "CLIMBING" not in heap(50, 80, 52, 81, 50, 70)
    assert "CLIMBING" not in heap(50, 51, 52, 53, 54, 55)


def rollout(*revisions: dict[str, Any], rolled: timedelta, reason: str = "NewReplicaSetAvailable") -> ToolAnswer:
    return answer(
        {
            "revision": revisions[0]["revision"],
            "replicas": 1,
            "ready": 1,
            "conditions": [f"Progressing: {reason}"],
            "rolled_out": iso(T0 + rolled),
            "revisions": list(revisions),
        }
    )


def rev(n: int, minutes: float, *changes: str) -> dict[str, Any]:
    return {"revision": n, "created": iso(T0 + timedelta(minutes=minutes)), "changes": list(changes)}


def pod(name: str, minutes: float) -> dict[str, Any]:
    started = iso(T0 + timedelta(minutes=minutes))
    return {"name": name, "app": "s", "phase": "Running", "ready": "1/1", "restarts": 0, "started_at": started}


def test_a_rollout_says_when_against_the_alarm() -> None:
    a = rollout(rev(2, -3, "env POOL: 10 → 2"), rev(1, -90), rolled=timedelta(minutes=-2))
    assert _rollout_line("s", a, T0, [pod("s-1", -3)]) == (
        "s: revision 2, 1/1 ready, rolled out 2 min before the alarm; changed env POOL: 10 → 2"
    )


def test_a_change_that_cannot_be_named_is_not_called_the_first_revision() -> None:
    a = rollout(rev(2, -3), rev(1, -90), rolled=timedelta(minutes=-2))
    assert "the pod template changed, but not its image" in _rollout_line("s", a, T0, [])
    first = rollout(rev(1, -90), rolled=timedelta(minutes=-89))
    assert _rollout_line("s", first, T0, []).endswith(
        "89 min before the alarm; the first revision, nothing changed since"
    )


def test_a_rollback_is_named_and_dated_by_its_rollout_not_its_old_replicaset() -> None:
    a = rollout(rev(3, -90, "env KEY: bad → good"), rev(2, -25, "env KEY: good → bad"), rolled=timedelta(minutes=-14))
    text = _rollout_line("s", a, T0, [])
    assert "rolled out 14 min before the alarm; went BACK to an earlier revision, which UNDID" in text
    assert text.endswith("changed env KEY: bad → good")


def test_a_pod_started_without_a_rollout() -> None:
    a = rollout(rev(1, -90), rolled=timedelta(minutes=-89))
    text = _rollout_line("s", a, T0, [pod("s-new", -1)])
    assert (
        "Started WITHOUT a rollout (every pod; an old pod was replaced, or one was added): s-new 1 min before" in text
    )
    assert "(1 of 2 pods;" in _rollout_line("s", a, T0, [pod("s-new", -1), pod("s-old", -80)])
    assert "WITHOUT" not in _rollout_line("s", a, T0, [pod("s-old", -80)])


def test_a_stuck_rollout_is_not_a_replaced_pod() -> None:
    a = rollout(rev(2, -4, "env DB: x → y"), rev(1, -90), rolled=timedelta(minutes=-4), reason="ReplicaSetUpdated")
    text = _rollout_line("s", a, T0, [pod("s-new", -2)])
    assert "NOT finished: the new pods are not ready" in text and "WITHOUT" not in text


def test_the_pods_line_counts_what_exists_and_names_the_young() -> None:
    text = _pods_line(answer({"pods": [pod("s-old", -80), pod("s-new", -1), pod("s-later", 2)]}), T0)
    assert text == (
        "the 3 pods that exist in opspilot-apps are ready, none restarted; started lately: s-new 1 min before the "
        "alarm, s-later 2 min AFTER the alarm"
    )
