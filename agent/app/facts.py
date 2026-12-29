"""Two facts code can read in a look's evidence without asking the model (ADR 0043):

- `stopped()`: a StatefulSet that ran before the trouble and is now scaled to 0 (Redis in C09). In two graded runs the
  agent wrote "Redis is down" and still named the service that calls it, so its plan scaled the wrong thing.
- `fresh_rollout()`: a service's newest revision, if it went out shortly before the alarms. Undoing it is the quickest
  way back to a healthy shop, whatever exactly is wrong in it.

Both read only the newest look's evidence: an earlier look's describes an earlier moment. Unless it is the same moment:
two services alarming in one detector poll start two looks at it, and the second one's answers are left out as already
there (state.add_evidence). In C02 on 2026-12-29 that hid the new revision from the second look's plan.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.investigation import ref_of
from app.state import IncidentState

FRESH = timedelta(minutes=15)  # how long before the first alarm a rollout may have begun and still be suspected
RESTART = "restarted at: "  # how the rollout tool names a plain restart: a new revision that changes nothing


@dataclass(frozen=True)
class Rollout:
    service: str
    revision: int
    minutes: int  # it began this long before the incident's first alarm; negative: after it


def stopped(state: IncidentState) -> list[str]:
    """StatefulSets wanted before the trouble and now wanted 0 times. Only StatefulSets: a Deployment here has an
    autoscaler, which Kubernetes switches off at 0 pods, so raising its floor (ADR 0032) would not start it."""
    wanted: dict[str, dict[str, float]] = {}
    for data in _answers(state, "kube_statefulset_replicas"):  # app/comparison.py's "pods wanted"
        for series in data.get("series", []):
            labels, last = series.get("labels", {}), series.get("last")
            if labels.get("statefulset") and isinstance(last, int | float):
                wanted.setdefault(labels["statefulset"], {})[labels.get("when", "now")] = last
    return sorted(name for name, pods in wanted.items() if pods.get("now") == 0 and pods.get("before", 0) >= 1)


def fresh_rollout(state: IncidentState, service: str) -> Rollout | None:
    """The service's newest revision, if undoing it makes sense. None when there is nothing before it, when it is
    itself an undo (rolling that back would bring the bad revision back), when it is only a restart, or when it began
    too long before the first alarm or after the newest one."""
    history = [d for d in _answers(state, "kubernetes.rollout_history(") if d.get("deployment") == service]
    if not history or not state.alerts:
        return None
    revisions = history[-1].get("revisions", [])  # newest first
    if len(revisions) < 2:
        return None
    newest, older = revisions[0], revisions[1]
    made, before = _time(newest.get("created")), _time(older.get("created"))
    # An undo takes the old ReplicaSet again: the newest revision is then older than the one before it
    if made is None or before is None or made < before:
        return None
    changes = newest.get("changes", [])
    if changes and all(change.startswith(RESTART) for change in changes):
        return None
    alarms = [a.payload.window_end for a in state.alerts]
    if not min(alarms) - FRESH <= made <= max(alarms):
        return None
    return Rollout(service, int(newest["revision"]), round((min(alarms) - made).total_seconds() / 60))


def _answers(state: IncidentState, asked: str) -> Iterator[dict[str, Any]]:
    """The tools' answers in the newest look to questions containing `asked`; one that isn't JSON is skipped."""
    for n, item in enumerate(state.evidence):
        if asked not in item.query:
            continue
        same_moment = state.look_at is not None and item.data_ref == ref_of(item.source, item.query, state.look_at)
        if n < state.look_evidence and not same_moment:
            continue
        try:
            data = json.loads(item.detail)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            yield data


def _time(raw: object) -> datetime | None:
    try:
        return datetime.fromisoformat(raw) if isinstance(raw, str) else None
    except ValueError:
        return None
