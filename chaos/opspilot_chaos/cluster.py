"""What the runner needs from Kubernetes, as a small interface (`Cluster`), and the real implementation on top of the
official client (`KubeCluster`). The runner only talks to the interface, so its tests use a fake one, no cluster.

Everything here acts in one namespace only (safety.APPS_NAMESPACE) or creates Chaos Mesh objects in
safety.CHAOS_NAMESPACE; a scenario can't name another one.
"""

from __future__ import annotations

from typing import Any, Protocol

from opspilot_chaos.safety import APPS_NAMESPACE, CHAOS_NAMESPACE
from opspilot_chaos.scenario import CHAOS_KINDS

PART_OF, OURS = "app.kubernetes.io/part-of", "opspilot-chaos"  # the label on every Chaos Mesh object made here
TIMEOUT = 10  # seconds for every call to the API server (a guardrail: a hung call must not hang the run)


class Cluster(Protocol):
    def env_of(self, deployment: str, container: str) -> dict[str, str | None]:
        """The container's own env: name → value, or None when the value comes from a Secret or ConfigMap."""
        ...

    def set_env(self, deployment: str, container: str, env: dict[str, str]) -> None: ...

    def unset_env(self, deployment: str, container: str, names: list[str]) -> None: ...

    def replicas(self, kind: str, name: str) -> int: ...

    def scale(self, kind: str, name: str, replicas: int) -> None: ...

    def create_chaos(self, kind: str, name: str, spec: dict[str, Any]) -> None: ...

    def delete_chaos(self, kind: str, name: str) -> None: ...

    def chaos_objects(self) -> list[tuple[str, str]]:
        """(kind, name) of every Chaos Mesh object this code created and didn't delete yet."""
        ...

    def not_ready(self) -> list[str]:
        """Deployments / StatefulSets in the namespace that are still rolling out or missing ready pods."""
        ...


class KubeCluster:
    """The real cluster, through the kubeconfig (kubectl's) or, inside a pod, its ServiceAccount."""

    def __init__(self) -> None:
        from kubernetes import client, config  # imported here: `run.py --list` / `--dry-run` work without a cluster

        try:
            config.load_incluster_config()
        except config.ConfigException:
            config.load_kube_config()
        self._apps = client.AppsV1Api()
        self._custom = client.CustomObjectsApi()
        self._api_exception = client.ApiException

    def _container(self, deployment: str, container: str) -> Any:
        found = self._apps.read_namespaced_deployment(deployment, APPS_NAMESPACE, _request_timeout=TIMEOUT)
        for c in found.spec.template.spec.containers:
            if c.name == container:
                return c
        raise LookupError(f"deployment/{deployment} has no container {container}")

    def env_of(self, deployment: str, container: str) -> dict[str, str | None]:
        env = self._container(deployment, container).env or []
        return {e.name: (e.value if e.value_from is None else None) for e in env}

    def _patch_env(self, deployment: str, container: str, entries: list[dict[str, Any]]) -> None:
        # A strategic merge patch: Kubernetes merges `env` entries by name, so only these change. "$patch: delete"
        # removes one. Afterwards the pod template is exactly what it was, so a revert brings back the old ReplicaSet.
        body = {"spec": {"template": {"spec": {"containers": [{"name": container, "env": entries}]}}}}
        self._apps.patch_namespaced_deployment(
            deployment,
            APPS_NAMESPACE,
            body,
            _content_type="application/strategic-merge-patch+json",
            _request_timeout=TIMEOUT,
        )

    def set_env(self, deployment: str, container: str, env: dict[str, str]) -> None:
        self._patch_env(deployment, container, [{"name": k, "value": v} for k, v in env.items()])

    def unset_env(self, deployment: str, container: str, names: list[str]) -> None:
        self._patch_env(deployment, container, [{"name": n, "$patch": "delete"} for n in names])

    def replicas(self, kind: str, name: str) -> int:
        read = (
            self._apps.read_namespaced_deployment_scale
            if kind == "Deployment"
            else self._apps.read_namespaced_stateful_set_scale
        )
        return int(read(name, APPS_NAMESPACE, _request_timeout=TIMEOUT).spec.replicas or 0)

    def scale(self, kind: str, name: str, replicas: int) -> None:
        patch = (
            self._apps.patch_namespaced_deployment_scale
            if kind == "Deployment"
            else self._apps.patch_namespaced_stateful_set_scale
        )
        patch(name, APPS_NAMESPACE, {"spec": {"replicas": replicas}}, _request_timeout=TIMEOUT)

    def create_chaos(self, kind: str, name: str, spec: dict[str, Any]) -> None:
        body = {
            "apiVersion": "chaos-mesh.org/v1alpha1",
            "kind": kind,
            "metadata": {
                "name": name,
                "namespace": CHAOS_NAMESPACE,
                "labels": {PART_OF: OURS},
            },
            "spec": spec,
        }
        self._custom.create_namespaced_custom_object(
            "chaos-mesh.org", "v1alpha1", CHAOS_NAMESPACE, CHAOS_KINDS[kind], body, _request_timeout=TIMEOUT
        )

    def delete_chaos(self, kind: str, name: str) -> None:
        try:
            self._custom.delete_namespaced_custom_object(
                "chaos-mesh.org", "v1alpha1", CHAOS_NAMESPACE, CHAOS_KINDS[kind], name, _request_timeout=TIMEOUT
            )
        except self._api_exception as e:
            if e.status != 404:  # already gone is fine
                raise

    def chaos_objects(self) -> list[tuple[str, str]]:
        found = []
        for kind, plural in CHAOS_KINDS.items():
            objects = self._custom.list_namespaced_custom_object(
                "chaos-mesh.org",
                "v1alpha1",
                CHAOS_NAMESPACE,
                plural,
                label_selector=f"{PART_OF}={OURS}",
                _request_timeout=TIMEOUT,
            )
            found += [(kind, item["metadata"]["name"]) for item in objects["items"]]
        return found

    def not_ready(self) -> list[str]:
        waiting = []
        for d in self._apps.list_namespaced_deployment(APPS_NAMESPACE, _request_timeout=TIMEOUT).items:
            want, st = d.spec.replicas or 0, d.status
            if (
                (st.observed_generation or 0)
                < (d.metadata.generation or 0)  # the controller hasn't seen the change yet
                or (st.updated_replicas or 0) < want  # pods of the current template
                or (st.available_replicas or 0) < want  # ...and ready long enough
                or (st.replicas or 0) > want  # old pods still around (a rollout in progress)
            ):
                waiting.append(f"deployment/{d.metadata.name}")
        for s in self._apps.list_namespaced_stateful_set(APPS_NAMESPACE, _request_timeout=TIMEOUT).items:
            want, st = s.spec.replicas or 0, s.status
            if (st.ready_replicas or 0) < want or (st.observed_generation or 0) < (s.metadata.generation or 0):
                waiting.append(f"statefulset/{s.metadata.name}")
        return waiting
