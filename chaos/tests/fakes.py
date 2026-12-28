"""Stand-ins for the cluster, Prometheus, the traffic and the clock, so the runner can be tested without Kubernetes."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from opspilot_chaos.scenario import Load


class FakeClock:
    """Time only moves when the runner sleeps: a 3-minute wait takes no real time."""

    def __init__(self) -> None:
        self.t = 0.0

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds


class FakeCluster:
    def __init__(self) -> None:
        # deployment → container env (None = from a Secret), as the service chart sets it
        self.env: dict[str, dict[str, str | None]] = {
            "payment-service": {"DB_USERNAME": None, "DB_PASSWORD": None},
            "order-service": {"DB_USERNAME": None, "EXTRA": "kept"},
        }
        self.replica_counts: dict[tuple[str, str], int] = {("StatefulSet", "redis"): 1}
        self.chaos: dict[str, tuple[str, dict[str, Any]]] = {}
        self.calls: list[str] = []
        self.unready_rounds = 0  # how many times not_ready() still reports something
        self.fail_on: str | None = None  # make one method raise

    def _maybe_fail(self, method: str) -> None:
        self.calls.append(method)
        if self.fail_on == method:
            raise RuntimeError(f"{method} failed")

    def env_of(self, deployment: str, container: str) -> dict[str, str | None]:
        self._maybe_fail("env_of")
        return dict(self.env[deployment])

    def set_env(self, deployment: str, container: str, env: dict[str, str]) -> None:
        self._maybe_fail("set_env")
        self.env[deployment].update(env)

    def unset_env(self, deployment: str, container: str, names: list[str]) -> None:
        self._maybe_fail("unset_env")
        for n in names:
            # Already gone is fine, as in the real cluster (C01 and C05 of 2026-12-20: rolled back first, then reverted)
            self.env[deployment].pop(n, None)

    def replicas(self, kind: str, name: str) -> int:
        self._maybe_fail("replicas")
        return self.replica_counts[(kind, name)]

    def scale(self, kind: str, name: str, replicas: int) -> None:
        self._maybe_fail("scale")
        self.replica_counts[(kind, name)] = replicas

    def create_chaos(self, kind: str, name: str, spec: dict[str, Any]) -> None:
        self._maybe_fail("create_chaos")
        self.chaos[name] = (kind, spec)

    def delete_chaos(self, kind: str, name: str) -> None:
        self._maybe_fail("delete_chaos")
        self.chaos.pop(name, None)

    def chaos_objects(self) -> list[tuple[str, str]]:
        return [(kind, name) for name, (kind, _spec) in self.chaos.items()]

    def not_ready(self) -> list[str]:
        self.calls.append("not_ready")
        if self.unready_rounds > 0:
            self.unready_rounds -= 1
            return ["deployment/payment-service"]
        return []


class FakePrometheus:
    """Answers with whatever `rule` says about the fake cluster right now (e.g. 3.0 while an env var is set)."""

    def __init__(self, rule: Callable[[], float | None]) -> None:
        self.rule = rule
        self.queries = 0

    def value(self, query: str) -> float | None:
        self.queries += 1
        return self.rule()


class FakeTraffic:
    def __init__(self) -> None:
        self.started: list[int] = []  # the number of shoppers of each start
        self.loads: list[Load] = []
        self.stopped = 0

    def start(self, load: Load) -> None:
        self.started.append(load.users)
        self.loads.append(load)

    def stop(self) -> None:
        self.stopped += 1


class FakeAnnotations:
    """Grafana's annotations, written into the cluster's call list so a test sees when the fault was marked."""

    def __init__(self, calls: list[str], down: bool = False) -> None:
        self.calls, self.down = calls, down
        self.opened: list[tuple[str, list[str]]] = []
        self.closed: list[int] = []

    def start(self, text: str, tags: list[str]) -> int:
        self.calls.append("mark_start")
        if self.down:
            raise ConnectionError("Grafana is down")
        self.opened.append((text, tags))
        return 7

    def end(self, annotation_id: int) -> None:
        self.calls.append("mark_end")
        if self.down:
            raise ConnectionError("Grafana is down")
        self.closed.append(annotation_id)
