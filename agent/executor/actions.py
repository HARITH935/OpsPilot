"""What the executor may do, and how (step 10.3, ADR 0032).

Three actions, each with its exact parameters, on a fixed list of objects in one namespace: anything else is refused
before Kubernetes is asked. The Role (deploy/helm/agent/templates/executor.yaml) names the same objects, so a bug here
still couldn't touch anything else.

    ROLLBACK_DEPLOYMENT {"to": "previous_revision"}  the pod template of the revision before, whole (decision 5)
    RESTART_POD         {}                           a rolling restart: new pods first, then old ones go (decision 6)
    SCALE_DEPLOYMENT    {"by": 1}                    the autoscaler's floor to the pods running + 1, or the replicas
                                                     + 1 (decision 1 and its addendum)

Every action writes `opspilot.io/executed: <incident>/<plan id>` on the object it changes, in the same patch: asked
again for the same plan, it answers "already done" and changes nothing (decision 4).
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from executor.kube import Kube, KubeError

ACTIONS: dict[str, dict[str, object]] = {  # the same parameters the plan writes (app/remediation.py PARAMS)
    "ROLLBACK_DEPLOYMENT": {"to": "previous_revision"},
    "RESTART_POD": {},
    "SCALE_DEPLOYMENT": {"by": 1},
}
MARK = "opspilot.io/executed"  # the idempotency key, on the object an action changed
REVISION = "deployment.kubernetes.io/revision"  # Kubernetes numbers a Deployment's pod templates 1, 2, 3, ...
MAX_REPLICAS = 3  # a target without an autoscaler gets at most this many (the HPAs' maximum, the topics' partitions)


class ActionRequest(BaseModel):
    incident_id: str = Field(pattern=r"^[\w.:-]{1,80}$")
    plan_id: str = Field(pattern=r"^[0-9a-f]{12}$")  # app/remediation.py plan_id(): 12 hex digits
    action: str
    target: str
    params: dict[str, object] = {}


class Outcome(BaseModel):
    result: Literal["done", "already_done"]
    action: str
    target: str
    kind: Literal["Deployment", "StatefulSet", "HorizontalPodAutoscaler"]  # the object that was changed
    summary: str


class TargetStatus(BaseModel):
    name: str
    kind: Literal["Deployment", "StatefulSet"]
    desired: int
    ready: int
    settled: bool  # the latest spec rolled out: every desired pod updated, ready and available, at least one
    floor: int | None = None  # the autoscaler's minReplicas, if it has one
    ceiling: int | None = None  # its maxReplicas


class Refused(Exception):
    """Not done. `status` 422: not allowed (action, parameters, target); 409: allowed but not possible now."""

    def __init__(self, status: Literal[409, 422], message: str) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Targets:
    namespace: str
    deployments: frozenset[str]
    statefulsets: frozenset[str]

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Targets:
        def names(key: str) -> frozenset[str]:
            return frozenset(n.strip() for n in env.get(key, "").split(",") if n.strip())

        return cls(
            env.get("EXECUTOR_NAMESPACE", "opspilot-apps"),
            names("EXECUTOR_DEPLOYMENTS"),
            names("EXECUTOR_STATEFULSETS"),
        )

    def kind_of(self, name: str) -> Literal["Deployment", "StatefulSet"]:
        if name in self.deployments:
            return "Deployment"
        if name in self.statefulsets:
            return "StatefulSet"
        raise Refused(422, f"{name!r} is not something this executor may change")

    def path(self, kind: str, name: str) -> str:
        if kind == "HorizontalPodAutoscaler":
            return f"/apis/autoscaling/v2/namespaces/{self.namespace}/horizontalpodautoscalers/{name}"
        plural = {"Deployment": "deployments", "StatefulSet": "statefulsets", "ReplicaSet": "replicasets"}[kind]
        return f"/apis/apps/v1/namespaces/{self.namespace}/{plural}/{name}"


Clock = Callable[[], datetime]


def execute(kube: Kube, targets: Targets, request: ActionRequest, clock: Clock = lambda: datetime.now(UTC)) -> Outcome:
    """Checks the request against the whitelist, then carries it out (or finds it already carried out)."""
    if request.action not in ACTIONS:
        raise Refused(422, f"{request.action!r} is not an action the executor carries out")
    if request.params != ACTIONS[request.action]:
        raise Refused(422, f"{request.action} takes exactly {ACTIONS[request.action]}, not {request.params}")
    kind = targets.kind_of(request.target)
    key = f"{request.incident_id}/{request.plan_id}"
    if request.action == "SCALE_DEPLOYMENT":
        return _scale(kube, targets, request, kind, key)
    if kind != "Deployment":
        raise Refused(422, f"{request.action} is for a Deployment; {request.target} is a {kind}")
    if request.action == "ROLLBACK_DEPLOYMENT":
        return _rollback(kube, targets, request, key)
    return _restart(kube, targets, request, key, clock)


def status(kube: Kube, targets: Targets, name: str) -> TargetStatus:
    """Where the target stands: what the recovery check (app/recovery.py) asks every 15 s."""
    kind = targets.kind_of(name)
    obj = _get(kube, targets, kind, name)
    spec, st = obj.get("spec", {}), obj.get("status", {})
    desired = int(spec.get("replicas", 1))
    ready = int(st.get("readyReplicas", 0))
    rolled_out = int(st.get("observedGeneration", 0)) >= int(obj["metadata"].get("generation", 0))
    updated = int(st.get("updatedReplicas", 0))
    available = int(st.get("availableReplicas", ready))  # a StatefulSet reports it too since Kubernetes 1.22
    floor = ceiling = None
    if kind == "Deployment" and (hpa := kube.get(targets.path("HorizontalPodAutoscaler", name))) is not None:
        floor, ceiling = int(hpa["spec"].get("minReplicas", 1)), int(hpa["spec"]["maxReplicas"])
    settled = desired >= 1 and rolled_out and min(updated, ready, available) >= desired
    return TargetStatus(
        name=name, kind=kind, desired=desired, ready=ready, settled=settled, floor=floor, ceiling=ceiling
    )


# ── The actions ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _rollback(kube: Kube, targets: Targets, request: ActionRequest, key: str) -> Outcome:
    deployment = _get(kube, targets, "Deployment", request.target)
    if _marked(deployment, key):
        return _again(request, "Deployment")
    meta = deployment["metadata"]
    current = int(meta.get("annotations", {}).get(REVISION, 0))
    selector = ",".join(f"{k}={v}" for k, v in deployment["spec"]["selector"]["matchLabels"].items())
    listed = kube.get(f"/apis/apps/v1/namespaces/{targets.namespace}/replicasets", {"labelSelector": selector}) or {}
    # Only this Deployment's ReplicaSets (another one could share the labels), and only revisions before the current
    owned = [rs for rs in listed.get("items", []) if _owned_by(rs, meta["uid"])]
    older = [rs for rs in owned if 0 < _revision(rs) < current]
    if not older:
        raise Refused(409, f"{request.target} has no revision before {current}: nothing to roll back to")
    previous = max(older, key=_revision)
    template = copy.deepcopy(previous["spec"]["template"])
    # Kubernetes adds this label to a ReplicaSet's pods to tell its versions apart; the Deployment sets it again itself
    template.get("metadata", {}).get("labels", {}).pop("pod-template-hash", None)
    ops: list[dict[str, Any]] = [{"op": "replace", "path": "/spec/template", "value": template}]
    ops.append(_mark_op(meta, key))
    kube.patch(targets.path("Deployment", request.target), ops, "json")
    differs = _differences(deployment["spec"]["template"], template)
    return Outcome(
        result="done",
        action=request.action,
        target=request.target,
        kind="Deployment",
        summary=f"rolled {request.target} back from revision {current} to revision {_revision(previous)} ({differs})",
    )


def _restart(kube: Kube, targets: Targets, request: ActionRequest, key: str, clock: Clock) -> Outcome:
    deployment = _get(kube, targets, "Deployment", request.target)
    if _marked(deployment, key):
        return _again(request, "Deployment")
    now = clock().isoformat(timespec="seconds")
    body = {
        "metadata": {"annotations": {MARK: key}},
        # A changed pod template is a new rollout: new pods start and must pass readiness before old ones stop
        "spec": {"template": {"metadata": {"annotations": {"kubectl.kubernetes.io/restartedAt": now}}}},
    }
    kube.patch(targets.path("Deployment", request.target), body, "strategic")
    return Outcome(
        result="done",
        action=request.action,
        target=request.target,
        kind="Deployment",
        summary=f"rolling restart of {request.target}: new pods replace the old ones as they become ready",
    )


def _scale(kube: Kube, targets: Targets, request: ActionRequest, kind: str, key: str) -> Outcome:
    by = int(ACTIONS["SCALE_DEPLOYMENT"]["by"])  # type: ignore[call-overload]
    hpa = kube.get(targets.path("HorizontalPodAutoscaler", request.target)) if kind == "Deployment" else None
    if hpa is not None:
        # The autoscaler owns the replica count: raise its floor, or it would undo our count (decision 1)
        if _marked(hpa, key):
            return _again(request, "HorizontalPodAutoscaler")
        floor, ceiling = int(hpa["spec"].get("minReplicas", 1)), int(hpa["spec"]["maxReplicas"])
        # One pod more than run now (addendum): the autoscaler may already have added pods above its floor (C07 runs
        # 2 with a floor of 1), and floor + 1 would then add none
        running = int(_get(kube, targets, kind, request.target)["spec"].get("replicas", floor))
        base = max(floor, running)
        if base >= ceiling:
            raise Refused(409, f"{request.target} runs {base} pods, its autoscaler's most: nothing to add")
        new = min(ceiling, base + by)
        body = {"metadata": {"annotations": {MARK: key}}, "spec": {"minReplicas": new}}
        kube.patch(targets.path("HorizontalPodAutoscaler", request.target), body, "merge")
        more = f", one more than the {running} running" if running > floor else ""
        return Outcome(
            result="done",
            action=request.action,
            target=request.target,
            kind="HorizontalPodAutoscaler",
            summary=(
                f"raised {request.target}'s autoscaler floor from {floor} to {new} pods{more} (at most {ceiling}); "
                "lower it again once the cause is fixed (a Helm upgrade resets it)"
            ),
        )
    obj = _get(kube, targets, kind, request.target)
    if _marked(obj, key):
        return _again(request, kind)
    current = int(obj["spec"].get("replicas", 1))
    if current >= MAX_REPLICAS:
        raise Refused(409, f"{request.target} has {current} replicas, the most it may have: nothing to add")
    new = current + by
    body = {"metadata": {"annotations": {MARK: key}}, "spec": {"replicas": new}}
    kube.patch(targets.path(kind, request.target), body, "merge")
    return Outcome(
        result="done",
        action=request.action,
        target=request.target,
        kind=kind,  # type: ignore[arg-type]
        summary=f"scaled {request.target} from {current} to {new} replicas",
    )


# ── Helpers ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _get(kube: Kube, targets: Targets, kind: str, name: str) -> dict[str, Any]:
    obj = kube.get(targets.path(kind, name))
    if obj is None:
        raise Refused(409, f"there is no {kind} {name} in {targets.namespace}")
    return obj


def _marked(obj: dict[str, Any], key: str) -> bool:
    return (obj.get("metadata", {}).get("annotations") or {}).get(MARK) == key


def _again(request: ActionRequest, kind: str) -> Outcome:
    return Outcome(
        result="already_done",
        action=request.action,
        target=request.target,
        kind=kind,  # type: ignore[arg-type]
        summary=f"already carried out for this plan ({MARK} on the {kind}): nothing changed",
    )


def _mark_op(meta: dict[str, Any], key: str) -> dict[str, Any]:
    """A JSON-patch operation that writes the mark. In a JSON pointer "/" is written "~1"."""
    if meta.get("annotations"):
        return {"op": "add", "path": "/metadata/annotations/" + MARK.replace("/", "~1"), "value": key}
    return {"op": "add", "path": "/metadata/annotations", "value": {MARK: key}}


def _owned_by(replicaset: dict[str, Any], uid: str) -> bool:
    return any(ref.get("uid") == uid for ref in replicaset.get("metadata", {}).get("ownerReferences", []))


def _revision(replicaset: dict[str, Any]) -> int:
    try:
        return int(replicaset.get("metadata", {}).get("annotations", {}).get(REVISION, 0))
    except ValueError:
        return 0


def _differences(now: dict[str, Any], before: dict[str, Any]) -> str:
    """How many settings the rollback changes, counted, never shown: values may be secrets, and the names of the
    chaos lab's fault switches must not reach the agent (ADR 0027)."""
    images = sum(
        1 for a, b in zip(_containers(now), _containers(before), strict=False) if a.get("image") != b.get("image")
    )
    env_now, env_before = _env(now), _env(before)
    changed = sum(1 for k in env_now.keys() | env_before.keys() if env_now.get(k) != env_before.get(k))
    parts = []
    if images:
        parts.append(f"{images} image{'s' if images > 1 else ''} changed")
    parts.append(f"{changed} environment variable{'' if changed == 1 else 's'} differ{'s' if changed == 1 else ''}")
    return ", ".join(parts)


def _containers(template: dict[str, Any]) -> list[dict[str, Any]]:
    return list(template.get("spec", {}).get("containers", []))


def _env(template: dict[str, Any]) -> dict[str, object]:
    return {
        f"{c.get('name')}/{e.get('name')}": e.get("value", e.get("valueFrom"))
        for c in _containers(template)
        for e in c.get("env", [])
    }


__all__ = [
    "ACTIONS",
    "ActionRequest",
    "KubeError",
    "Outcome",
    "Refused",
    "TargetStatus",
    "Targets",
    "execute",
    "status",
]
