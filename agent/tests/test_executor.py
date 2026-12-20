"""The executor (10.3, ADR 0032) against a fake Kubernetes API that applies the patches it gets, so each test checks
the object as it ends up, not only the request that was sent. The real API server: deploy/k3s/executor-check.sh (CI).
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from executor.actions import MARK, ActionRequest, Refused, Targets, execute, status
from executor.kube import KubeError, PatchKind
from executor.main import create_app

NS = "opspilot-apps"
DEP = f"/apis/apps/v1/namespaces/{NS}/deployments"
HPA = f"/apis/autoscaling/v2/namespaces/{NS}/horizontalpodautoscalers"
STS = f"/apis/apps/v1/namespaces/{NS}/statefulsets"
RS = f"/apis/apps/v1/namespaces/{NS}/replicasets"
TARGETS = Targets(NS, frozenset({"order-service", "inventory-service", "api-gateway"}), frozenset({"redis"}))
NOW = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
TOKEN = "t0ken-for-tests"


class FakeKube:
    """Objects by API path; a patch is applied the way the API server would apply it (for the shapes we send)."""

    def __init__(self, objects: dict[str, dict[str, Any]]) -> None:
        self.objects = objects
        self.patches: list[tuple[str, object, PatchKind]] = []
        self.fail: KubeError | None = None

    def get(self, path: str, params: dict[str, str] | None = None) -> dict[str, Any] | None:
        if path == RS:  # a list, filtered by the label selector as the API would
            wanted = dict(p.split("=") for p in (params or {})["labelSelector"].split(","))
            items = [
                o
                for p, o in self.objects.items()
                if p.startswith(RS + "/") and wanted.items() <= o["metadata"].get("labels", {}).items()
            ]
            return {"items": copy.deepcopy(items)}
        obj = self.objects.get(path)
        return copy.deepcopy(obj) if obj is not None else None

    def patch(self, path: str, body: object, kind: PatchKind) -> dict[str, Any]:
        if self.fail:
            raise self.fail
        self.patches.append((path, copy.deepcopy(body), kind))
        obj = self.objects[path]
        if kind == "json":
            for op in body:  # type: ignore[attr-defined]
                *parents, last = [p.replace("~1", "/") for p in op["path"].strip("/").split("/")]
                at = obj
                for p in parents:
                    at = at.setdefault(p, {})
                at[last] = copy.deepcopy(op["value"])
        else:
            _merge(obj, body, strategic=kind == "strategic")  # type: ignore[arg-type]
        return copy.deepcopy(obj)


def _merge(into: dict[str, Any], patch: dict[str, Any], strategic: bool) -> None:
    """A merge patch replaces a list whole; a strategic one merges lists of named items (containers, env) by name,
    keeping items the patch doesn't mention: why a rollback must not be sent as one (ADR 0032 decision 5)."""
    for k, v in patch.items():
        have = into.get(k)
        if isinstance(v, dict) and isinstance(have, dict):
            _merge(have, v, strategic)
        elif strategic and isinstance(v, list) and isinstance(have, list) and all("name" in i for i in v + have):
            by_name = {i["name"]: i for i in have}
            for item in v:
                if item["name"] in by_name:
                    _merge(by_name[item["name"]], item, strategic)
                else:
                    have.append(copy.deepcopy(item))
        else:
            into[k] = copy.deepcopy(v)


def template(env: dict[str, str], image: str = "ghcr.io/x/order:sha-1", hash_: str = "abc") -> dict[str, Any]:
    return {
        "metadata": {"labels": {"app": "order-service", "pod-template-hash": hash_}},
        "spec": {
            "containers": [{"name": "app", "image": image, "env": [{"name": k, "value": v} for k, v in env.items()]}]
        },
    }


def deployment(name: str, revision: int, env: dict[str, str], uid: str = "uid-order", **extra: Any) -> dict[str, Any]:
    t = template(env)
    t["metadata"]["labels"].pop("pod-template-hash")
    return {
        "metadata": {
            "name": name,
            "uid": uid,
            "generation": 4,
            "annotations": {"deployment.kubernetes.io/revision": str(revision)},
        },
        "spec": {
            "replicas": extra.get("replicas", 1),
            "selector": {"matchLabels": {"app": "order-service"}},
            "template": t,
        },
        "status": extra.get(
            "status",
            {"observedGeneration": 4, "replicas": 1, "updatedReplicas": 1, "readyReplicas": 1, "availableReplicas": 1},
        ),
    }


def replicaset(
    revision: int, env: dict[str, str], uid: str = "uid-order", image: str = "ghcr.io/x/order:sha-1"
) -> dict[str, Any]:
    return {
        "metadata": {
            "labels": {"app": "order-service"},
            "annotations": {"deployment.kubernetes.io/revision": str(revision)},
            "ownerReferences": [{"kind": "Deployment", "uid": uid}],
        },
        "spec": {"template": template(env, image, hash_=f"h{revision}")},
    }


def history() -> FakeKube:
    """order-service at revision 3, which added a setting; 1 and 2 before it; a stranger's ReplicaSet with the same
    labels and a higher revision, which must never be picked."""
    good = {"DB_URL": "jdbc:postgresql://postgres/orders"}
    bad = {**good, "SOME_SWITCH": "fault-7f3"}
    return FakeKube(
        {
            f"{DEP}/order-service": deployment("order-service", 3, bad),
            f"{RS}/order-1": replicaset(1, good, image="ghcr.io/x/order:sha-0"),
            f"{RS}/order-2": replicaset(2, good),
            f"{RS}/order-3": replicaset(3, bad),
            f"{RS}/other-9": replicaset(9, {}, uid="uid-someone-else"),
        }
    )


def ask(
    action: str, target: str = "order-service", params: dict[str, object] | None = None, plan: str = "aaaaaaaaaaaa"
) -> ActionRequest:
    from executor.actions import ACTIONS

    return ActionRequest(
        incident_id="inc-1",
        plan_id=plan,
        action=action,
        target=target,
        params=ACTIONS.get(action, {}) if params is None else params,
    )


# ── Rollback ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_rollback_puts_back_the_previous_revisions_template_whole() -> None:
    kube = history()
    out = execute(kube, TARGETS, ask("ROLLBACK_DEPLOYMENT"))
    after = kube.objects[f"{DEP}/order-service"]
    env = [e["name"] for e in after["spec"]["template"]["spec"]["containers"][0]["env"]]
    assert env == ["DB_URL"]  # the setting only revision 3 had is gone: replaced, not merged by name
    assert "pod-template-hash" not in after["spec"]["template"]["metadata"]["labels"]
    assert after["metadata"]["annotations"][MARK] == "inc-1/aaaaaaaaaaaa"
    assert out.result == "done" and out.kind == "Deployment"
    assert out.summary == "rolled order-service back from revision 3 to revision 2 (1 environment variable differs)"
    assert kube.patches[0][2] == "json"


def test_the_summary_counts_what_changed_and_never_names_it() -> None:
    kube = history()
    del kube.objects[f"{RS}/order-2"]  # revision 1 is the one before: another image, and the switch
    out = execute(kube, TARGETS, ask("ROLLBACK_DEPLOYMENT"))
    assert out.summary.endswith("(1 image changed, 1 environment variable differs)")
    assert "SOME_SWITCH" not in out.summary and "fault-7f3" not in out.summary


def test_only_the_deployments_own_revisions_count() -> None:
    """Another Deployment's ReplicaSet may carry the same labels and a tempting revision number: only the ones this
    Deployment owns (its uid in their ownerReferences) are its history."""
    kube = history()
    del kube.objects[f"{RS}/order-2"]
    kube.objects[f"{RS}/other-2"] = replicaset(2, {"SOMEONE_ELSES": "x"}, uid="uid-someone-else")
    out = execute(kube, TARGETS, ask("ROLLBACK_DEPLOYMENT"))
    assert "to revision 1 " in out.summary
    env = kube.objects[f"{DEP}/order-service"]["spec"]["template"]["spec"]["containers"][0]["env"]
    assert [e["name"] for e in env] == ["DB_URL"]


def test_the_same_plan_twice_rolls_back_once() -> None:
    kube = history()
    execute(kube, TARGETS, ask("ROLLBACK_DEPLOYMENT"))
    again = execute(kube, TARGETS, ask("ROLLBACK_DEPLOYMENT"))
    assert again.result == "already_done" and len(kube.patches) == 1
    other = execute(kube, TARGETS, ask("ROLLBACK_DEPLOYMENT", plan="bbbbbbbbbbbb"))  # a new plan is a new action
    assert other.result == "done" and len(kube.patches) == 2


def test_a_deployment_without_an_earlier_revision_is_not_rolled_back() -> None:
    kube = history()
    for name in ("order-1", "order-2"):
        del kube.objects[f"{RS}/{name}"]
    with pytest.raises(Refused, match="no revision before 3") as e:
        execute(kube, TARGETS, ask("ROLLBACK_DEPLOYMENT"))
    assert e.value.status == 409 and kube.patches == []


def test_a_deployment_without_annotations_gets_the_mark_all_the_same() -> None:
    kube = history()
    # Kubernetes always writes the revision annotation; still, a patch that adds below a missing map would fail
    obj = kube.objects[f"{DEP}/order-service"]
    obj["metadata"]["annotations"] = {}
    with pytest.raises(Refused):  # revision 0: nothing older; the mark op itself is checked directly below
        execute(kube, TARGETS, ask("ROLLBACK_DEPLOYMENT"))
    from executor.actions import _mark_op

    assert _mark_op({"annotations": {}}, "k") == {"op": "add", "path": "/metadata/annotations", "value": {MARK: "k"}}
    assert _mark_op({"annotations": {"a": "b"}}, "k")["path"] == "/metadata/annotations/opspilot.io~1executed"


# ── Restart ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_restart_is_a_rolling_one_through_the_pod_template() -> None:
    kube = history()
    out = execute(kube, TARGETS, ask("RESTART_POD"), clock=lambda: NOW)
    after = kube.objects[f"{DEP}/order-service"]
    assert (
        after["spec"]["template"]["metadata"]["annotations"]["kubectl.kubernetes.io/restartedAt"]
        == "2026-12-19T10:00:00+00:00"
    )
    assert after["metadata"]["annotations"][MARK] == "inc-1/aaaaaaaaaaaa"
    assert out.result == "done" and kube.patches[0][2] == "strategic"
    assert execute(kube, TARGETS, ask("RESTART_POD"), clock=lambda: NOW).result == "already_done"


# ── Scale ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def hpa(minimum: int, maximum: int = 3) -> dict[str, Any]:
    return {"metadata": {"name": "inventory-service"}, "spec": {"minReplicas": minimum, "maxReplicas": maximum}}


def autoscaled(floor: int, running: int, ceiling: int = 3) -> FakeKube:
    return FakeKube(
        {
            f"{HPA}/inventory-service": hpa(floor, ceiling),
            f"{DEP}/inventory-service": deployment("inventory-service", 1, {}, replicas=running),
        }
    )


def test_scaling_a_service_with_an_autoscaler_raises_its_floor() -> None:
    kube = autoscaled(floor=1, running=1)
    out = execute(kube, TARGETS, ask("SCALE_DEPLOYMENT", "inventory-service"))
    assert kube.objects[f"{HPA}/inventory-service"]["spec"]["minReplicas"] == 2
    assert out.kind == "HorizontalPodAutoscaler"
    assert out.summary == (
        "raised inventory-service's autoscaler floor from 1 to 2 pods (at most 3); "
        "lower it again once the cause is fixed (a Helm upgrade resets it)"
    )
    assert [p[0] for p in kube.patches] == [f"{HPA}/inventory-service"]  # the Deployment's count is left to the HPA
    assert execute(kube, TARGETS, ask("SCALE_DEPLOYMENT", "inventory-service")).result == "already_done"


def test_the_new_floor_is_one_more_than_the_pods_the_autoscaler_already_runs() -> None:
    """C07 under load: the HPA runs 2 pods on a floor of 1. Floor + 1 = 2 would add no pod at all (addendum)."""
    kube = autoscaled(floor=1, running=2)
    out = execute(kube, TARGETS, ask("SCALE_DEPLOYMENT", "inventory-service"))
    assert kube.objects[f"{HPA}/inventory-service"]["spec"]["minReplicas"] == 3
    assert "floor from 1 to 3 pods, one more than the 2 running (at most 3)" in out.summary


@pytest.mark.parametrize(("floor", "running"), [(3, 3), (1, 3)])
def test_an_autoscaler_at_its_most_is_refused(floor: int, running: int) -> None:
    kube = autoscaled(floor=floor, running=running)
    with pytest.raises(Refused, match="runs 3 pods, its autoscaler's most") as e:
        execute(kube, TARGETS, ask("SCALE_DEPLOYMENT", "inventory-service"))
    assert e.value.status == 409 and kube.patches == []


def test_scaling_redis_from_nothing_gives_it_one_replica() -> None:
    kube = FakeKube({f"{STS}/redis": {"metadata": {"name": "redis"}, "spec": {"replicas": 0}}})
    out = execute(kube, TARGETS, ask("SCALE_DEPLOYMENT", "redis"))
    assert kube.objects[f"{STS}/redis"]["spec"]["replicas"] == 1
    assert out.kind == "StatefulSet" and out.summary == "scaled redis from 0 to 1 replicas"


def test_a_deployment_without_an_autoscaler_gets_one_more_replica_up_to_three() -> None:
    kube = FakeKube({f"{DEP}/api-gateway": deployment("api-gateway", 1, {}, replicas=2)})
    assert (
        execute(kube, TARGETS, ask("SCALE_DEPLOYMENT", "api-gateway")).summary
        == "scaled api-gateway from 2 to 3 replicas"
    )
    with pytest.raises(Refused, match="the most it may have"):
        execute(kube, TARGETS, ask("SCALE_DEPLOYMENT", "api-gateway", plan="bbbbbbbbbbbb"))


# ── Refusals ─────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("request_", "reason"),
    [
        (ask("DELETE_NAMESPACE", params={}), "not an action"),
        (ask("CODE_FIX_PR", params={}), "not an action"),  # 10.4 opens pull requests; the executor never does
        (ask("SCALE_DEPLOYMENT", "inventory-service", {"by": 5}), "takes exactly"),
        (ask("ROLLBACK_DEPLOYMENT", params={"to": "revision-1"}), "takes exactly"),
        (ask("RESTART_POD", "postgres"), "not something this executor may change"),
        (ask("RESTART_POD", "kube-dns"), "not something this executor may change"),
        (ask("ROLLBACK_DEPLOYMENT", "redis"), "is for a Deployment"),
    ],
)
def test_anything_off_the_whitelist_is_refused_before_kubernetes_is_asked(request_: ActionRequest, reason: str) -> None:
    kube = history()
    with pytest.raises(Refused, match=reason) as e:
        execute(kube, TARGETS, request_)
    assert e.value.status == 422 and kube.patches == []


def test_targets_come_from_the_environment() -> None:
    t = Targets.from_env({"EXECUTOR_DEPLOYMENTS": "a, b,,", "EXECUTOR_STATEFULSETS": "redis"})
    assert t == Targets("opspilot-apps", frozenset({"a", "b"}), frozenset({"redis"}))
    assert Targets.from_env({}).deployments == frozenset()  # nothing listed: nothing may be changed


# ── Status ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_status_says_settled_only_when_every_desired_pod_is_new_and_ready() -> None:
    kube = history()
    assert status(kube, TARGETS, "order-service").settled
    rolling = {"observedGeneration": 4, "updatedReplicas": 1, "readyReplicas": 1, "availableReplicas": 1}
    kube.objects[f"{DEP}/order-service"]["spec"]["replicas"] = 2
    kube.objects[f"{DEP}/order-service"]["status"] = rolling
    assert not status(kube, TARGETS, "order-service").settled  # 1 of 2
    kube.objects[f"{DEP}/order-service"]["status"] = {
        **rolling,
        "observedGeneration": 3,
        "updatedReplicas": 2,
        "readyReplicas": 2,
        "availableReplicas": 2,
    }
    assert not status(kube, TARGETS, "order-service").settled  # the controller hasn't seen the latest spec yet


def test_status_of_a_scaled_down_statefulset_is_not_settled_and_shows_the_floor_of_an_autoscaler() -> None:
    kube = FakeKube(
        {
            f"{STS}/redis": {
                "metadata": {"generation": 2},
                "spec": {"replicas": 0},
                "status": {"observedGeneration": 2},
            },
            f"{DEP}/inventory-service": deployment("inventory-service", 1, {}),
            f"{HPA}/inventory-service": hpa(2),
        }
    )
    redis = status(kube, TARGETS, "redis")
    assert (redis.kind, redis.desired, redis.settled, redis.floor) == ("StatefulSet", 0, False, None)
    inv = status(kube, TARGETS, "inventory-service")
    assert (inv.floor, inv.ceiling) == (2, 3)


# ── The HTTP service ─────────────────────────────────────────────────────────────────────────────────────────────────
def client(kube: FakeKube) -> TestClient:
    return TestClient(create_app(kube, TARGETS, TOKEN, clock=lambda: NOW))


BODY = {
    "incident_id": "inc-1",
    "plan_id": "aaaaaaaaaaaa",
    "action": "SCALE_DEPLOYMENT",
    "target": "inventory-service",
    "params": {"by": 1},
}


def test_without_the_token_nothing_is_done() -> None:
    kube = autoscaled(floor=1, running=1)
    c = client(kube)
    for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": TOKEN}):
        assert c.post("/actions", json=BODY, headers=headers).status_code == 401
    assert c.get("/targets/inventory-service").status_code == 401
    assert kube.patches == []


def test_with_the_token_an_action_is_done_and_counted() -> None:
    kube = autoscaled(floor=1, running=1)
    c = client(kube)
    auth = {"Authorization": f"Bearer {TOKEN}"}
    first = c.post("/actions", json=BODY, headers=auth)
    assert first.status_code == 200 and first.json()["result"] == "done"
    assert c.post("/actions", json=BODY, headers=auth).json()["result"] == "already_done"
    refused = c.post("/actions", json={**BODY, "params": {"by": 2}}, headers=auth)
    assert refused.status_code == 422 and "takes exactly" in refused.json()["detail"]
    assert c.post("/actions", json={**BODY, "plan_id": "not-hex"}, headers=auth).status_code == 422  # pydantic
    assert c.post("/actions", json={**BODY, "action": "x" * 50}, headers=auth).status_code == 422
    text = c.get("/metrics").text  # no token needed: Prometheus scrapes it, and it says nothing secret
    assert 'executor_actions_total{action="SCALE_DEPLOYMENT",result="done"} 1' in text
    assert 'executor_actions_total{action="SCALE_DEPLOYMENT",result="already_done"} 1' in text
    assert 'executor_actions_total{action="other",result="refused"} 1' in text  # a made-up name gets no series


def test_kubernetes_refusing_is_a_502_and_a_conflict_a_409() -> None:
    kube = autoscaled(floor=1, running=1)
    kube.fail = KubeError(403, 'horizontalpodautoscalers "inventory-service" is forbidden')
    c = client(kube)
    auth = {"Authorization": f"Bearer {TOKEN}"}
    answer = c.post("/actions", json=BODY, headers=auth)
    assert answer.status_code == 502 and "forbidden" in answer.json()["detail"]
    kube.fail = None
    kube.objects[f"{HPA}/inventory-service"] = hpa(3)
    assert c.post("/actions", json=BODY, headers=auth).status_code == 409


def test_targets_endpoint() -> None:
    kube = history()
    c = client(kube)
    auth = {"Authorization": f"Bearer {TOKEN}"}
    body = c.get("/targets/order-service", headers=auth).json()
    assert body["settled"] is True and body["kind"] == "Deployment" and body["ready"] == 1
    assert c.get("/targets/postgres", headers=auth).status_code == 404


def test_an_executor_without_a_token_does_not_start() -> None:
    with pytest.raises(ValueError, match="EXECUTOR_TOKEN"):
        create_app(history(), TARGETS, "")
