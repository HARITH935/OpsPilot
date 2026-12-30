"""The live lab (step 12.7, ADR 0040): "Break it yourself". A visitor picks a public scenario, the lab breaks the real
shop with it, and always puts the shop right again.

The steps are the failure lab's own (runner.py): quiet? → inject → does it show? → keep it in → ALWAYS take it out →
recovered? What this file adds:

- One fault at a time, and one start per person and per address every 10 minutes. Both are kept in memory: a restart
  forgets them, and it also takes out whatever was in.
- A fault stays in until somebody repairs it (an approved rollback), or until `fault_at_most` seconds are over.
- Nothing stays behind. While no run is going, the lab looks every 30 s for anything its scenarios could have left in
  the shop, and takes it out. That covers this pod crashing in the middle of a run, and a rollback approved too late:
  a rollback puts back the revision before, and once the lab took its fault out, that is the revision WITH the fault.

So don't run chaos/run.py with a public scenario while the live lab is installed: the lab would take that run's fault
out. The others it leaves alone (the Codespace's break.sh, ADR 0047).
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel

from opspilot_chaos.cluster import Cluster
from opspilot_chaos.prom import Prometheus
from opspilot_chaos.runner import Result, Runner
from opspilot_chaos.scenario import Action, Load, Scenario, SetEnv

log = logging.getLogger("chaos-api")

ONE_PER = 600.0  # seconds: one start per person and per address in this time (CLAUDE.md §9)
FAULT_AT_MOST = 1200.0  # seconds a fault nobody repairs stays in: time to see the diagnosis and answer the plan
SWEEP_EVERY = 30.0  # seconds between two looks for something left in the shop
QUIET_WAIT = 60.0  # seconds the shop may take to calm down before the fault goes in


class Run(BaseModel):
    """A run as anyone may see it: what and when, never who started it."""

    id: str
    scenario: str
    name: str
    state: Literal["checking", "broken", "recovering", "done", "failed"]
    started_at: str
    fault_in_at: str | None = None
    fault_out_at: str | None = None
    repaired: bool = False  # somebody took the fault out (a rollback) before the lab did
    problem: str | None = None


class Refused(Exception):
    """The run was not started, and nothing was touched. `status` is the HTTP answer."""

    def __init__(self, status: int, title: str, detail: str, retry_after: int | None = None) -> None:
        super().__init__(detail)
        self.status, self.title, self.detail, self.retry_after = status, title, detail, retry_after


class Stopping(Exception):
    """The pod is asked to stop: raised instead of sleeping on, so the runner takes the fault out at once."""


class NoTraffic:
    """The live shop has shoppers of its own: a run starts none."""

    def start(self, load: Load) -> None:
        return

    def stop(self) -> None:
        return


def still_set(cluster: Cluster, fault: SetEnv) -> list[str]:
    """The fault's variables that are on the Deployment right now, with the fault's own values."""
    now = cluster.env_of(fault.deployment, fault.container or fault.deployment)
    return [name for name, value in fault.env.items() if now.get(name) == value]


class Repaired:
    """Asked every 30 s while the fault is in: may it go before its time is up?"""

    record = None  # a person answers the plan, on the incident's page: there is no stand-in here

    def __init__(self, cluster: Cluster, scenario: Scenario) -> None:
        self._cluster, self._scenario = cluster, scenario
        self.by_somebody = False

    def check(self) -> bool:
        left = [self._still_in(action) for action in self._scenario.inject if action.chaos_mesh is None]
        if left:
            self.by_somebody = not any(left)
            return self.by_somebody
        # Kubernetes replaces a killed pod by itself: nothing to wait for. A slow network or a busy CPU stays.
        return all(a.chaos_mesh is not None and a.chaos_mesh.kind == "PodChaos" for a in self._scenario.inject)

    def _still_in(self, action: Action) -> bool:
        if action.scale is not None:  # C09: Redis was scaled to 0. Any other number is somebody's repair
            return self._cluster.replicas(action.scale.kind, action.scale.name) == action.scale.replicas
        assert action.set_env is not None
        # A rollback puts the pod template from before the fault back, and the fault's variables are gone with it
        return bool(still_set(self._cluster, action.set_env))


@dataclass
class _Going:
    """The run that is going, or the last one. The runner writes into `result` as it goes."""

    id: str
    scenario: Scenario
    result: Result
    finished: bool = False
    repaired: bool = False

    def shown(self) -> Run:
        r = self.result
        if self.finished:
            state = "failed" if r.errors else "done"
        elif r.reverted_at is not None:
            state = "recovering"
        else:
            state = "checking" if r.injected_at is None else "broken"
        return Run(
            id=self.id,
            scenario=self.scenario.id,
            name=self.scenario.name,
            state=state,
            started_at=r.started_at,
            fault_in_at=r.injected_at,
            fault_out_at=r.reverted_at if r.injected_at else None,
            repaired=self.repaired,
            problem=self._problem() if self.finished else None,
        )

    def _problem(self) -> str | None:
        """In words for a visitor. The errors themselves can hold Kubernetes' whole answer: they go to the log."""
        if not self.result.errors:
            return None
        if self.result.injected_at is None:
            return "Nothing was broken: the shop was not quiet, or the fault could not go in."
        return "The run did not go as planned. The fault is taken out again."


@dataclass
class LiveLab:
    cluster: Cluster
    prometheus: Prometheus
    scenarios: dict[str, Scenario]
    fault_at_most: float = FAULT_AT_MOST
    one_per: float = ONE_PER
    now: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] | None = None  # tests: a fake clock's; None = real time, cut short by close()
    background: Callable[[Callable[[], None]], None] | None = None  # tests: run at once; None = a thread
    _going: _Going | None = None
    _starts: dict[str, float] = field(default_factory=dict)  # who started a run, and when
    _state: threading.Lock = field(default_factory=threading.Lock)  # around _going and _starts, never held for long
    _shop: threading.Lock = field(default_factory=threading.Lock)  # who may change the shop now: a run, or the sweep
    _stop: threading.Event = field(default_factory=threading.Event)
    _threads: list[threading.Thread] = field(default_factory=list)

    # ── what the API asks ──────────────────────────────────────────────────────────────────────────────────────────

    def public(self) -> list[Scenario]:
        return [s for s in self.scenarios.values() if s.public]

    def current(self) -> Run | None:
        with self._state:
            return self._going.shown() if self._going else None

    def start(self, scenario_id: str, user: str, address: str) -> Run:
        """Starts the run and answers at once; the run itself goes on in the background."""
        scenario = self.scenarios.get(scenario_id)
        if scenario is None:
            raise Refused(404, "No such scenario", f"There is no scenario {scenario_id[:20]!r}.")
        if not scenario.public:
            raise Refused(403, "Not a public scenario", f"{scenario.id} runs in the benchmark only.")
        with self._state:
            if self._going is not None and not self._going.finished:
                name = self._going.scenario.name
                raise Refused(409, "Another fault is in", f'"{name}" is going right now. One fault at a time.')
            self._count(user, address)
            self._going = going = _Going(f"{scenario.id.lower()}-{int(time.time())}", scenario, Result.begin(scenario))
        log.info("%s started by %s", scenario.id, user, extra={"run_id": going.id})
        (self.background or self._thread)(lambda: self._break_it(going))
        return going.shown()

    def _count(self, user: str, address: str) -> None:
        now = self.now()
        self._starts = {who: at for who, at in self._starts.items() if now - at < self.one_per}  # forget old ones
        keys = (f"user {user}", f"address {address}")
        waits = [self.one_per - (now - self._starts[key]) for key in keys if key in self._starts]
        if waits:
            wait = math.ceil(max(waits))
            raise Refused(
                429,
                "One run every 10 minutes",
                f"You (or somebody at your address) started one already. Try again in {math.ceil(wait / 60)} min.",
                retry_after=wait,
            )
        self._starts.update(dict.fromkeys(keys, now))

    # ── the run ────────────────────────────────────────────────────────────────────────────────────────────────────

    def _break_it(self, going: _Going) -> None:
        watch = Repaired(self.cluster, going.scenario)
        extra = {"run_id": going.id}
        runner = Runner(
            self.cluster,
            self.prometheus,
            NoTraffic(),
            None,
            quiet_wait=QUIET_WAIT,
            cooldown=0,
            stand_in=lambda _scenario, _injected: watch,
            watch_at_most=self.fault_at_most,
            log=lambda line: log.info("%s", line.strip(), extra=extra),
            sleep=self.sleep or self._sleep,
            now=self.now,
        )
        try:
            with self._shop:  # after a sweep that is just going
                runner.run(going.scenario, going.result)
        except Exception as e:  # noqa: BLE001 (Stopping, or a bug: the run is over and the fault is out either way)
            going.result.errors.append(f"{type(e).__name__}: {e}")
        with self._state:
            going.repaired, going.finished = watch.by_somebody, True
        log.info("%s over: %s", going.scenario.id, "; ".join(going.result.errors) or "as planned", extra=extra)

    def _sleep(self, seconds: float) -> None:
        if self._stop.wait(seconds):
            raise Stopping("the lab was asked to stop")

    # ── nothing stays behind ───────────────────────────────────────────────────────────────────────────────────────

    def sweep(self) -> list[str]:
        """Takes out whatever the public scenarios could have left in the shop. Says what it found."""
        found = []
        for scenario in self.public():
            for action in scenario.inject:
                if action.set_env is not None and (names := still_set(self.cluster, action.set_env)):
                    deployment = action.set_env.deployment
                    self.cluster.unset_env(deployment, action.set_env.container or deployment, names)
                    found.append(f"{', '.join(names)} on {deployment}")
        for kind, name in self.cluster.chaos_objects():
            self.cluster.delete_chaos(kind, name)
            found.append(f"{kind} {name}")
        return found

    def _keep_clean(self) -> None:
        while not self._stop.is_set():
            if self._shop.acquire(blocking=False):  # else a run is going, and it takes its own fault out
                try:
                    for what in self.sweep():
                        log.warning("found in the shop with no run going, taken out: %s", what)
                except Exception as e:  # noqa: BLE001 (Kubernetes didn't answer: look again in 30 s)
                    log.warning("could not look for leftovers: %s: %s", type(e).__name__, e)
                finally:
                    self._shop.release()
            self._stop.wait(SWEEP_EVERY)

    # ── life ───────────────────────────────────────────────────────────────────────────────────────────────────────

    def open(self) -> None:
        self._thread(self._keep_clean)

    def alive(self) -> bool:
        """The sweep still looks (its thread is the first one started). If not, Kubernetes restarts the pod."""
        return bool(self._threads) and self._threads[0].is_alive()

    def close(self) -> None:
        """The pod stops: a fault that is in goes out now. Kubernetes waits 30 s before it kills the pod."""
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=25)

    def _thread(self, work: Callable[[], None]) -> None:
        self._threads = self._threads[:1] + [t for t in self._threads[1:] if t.is_alive()]
        thread = threading.Thread(target=work, daemon=True)
        self._threads.append(thread)
        thread.start()
