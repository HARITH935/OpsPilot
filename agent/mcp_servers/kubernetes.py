"""The kubernetes tool server (Part B §B5.3, step 9.2): pods, events, a pod's log, and a Deployment's revisions with
what changed in each. Read-only, twice over: it only sends GET, and the pod's ServiceAccount may only get / list /
watch (deploy/helm/agent/templates/rbac.yaml). Only the namespaces in K8S_NAMESPACES are asked about.
    python -m mcp_servers.kubernetes      (in the agent's pod: it uses the pod's own ServiceAccount token)
"""

from __future__ import annotations

import json
import os
import ssl
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.types import CallToolResult
from pydantic import BaseModel, ConfigDict, Field

from mcp_servers.common import (
    Answer,
    Deadline,
    Fetched,
    Http,
    Name,
    ToolError,
    UrlHttp,
    clip,
    is_lab,
    iso,
    json_of,
    parse_time,
    recording_http,
    reply,
    setup_logging,
    unlabelled,
    utc_now,
)

ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")  # where Kubernetes mounts the pod's token + CA
REVISION = "deployment.kubernetes.io/revision"  # the annotation that numbers a Deployment's ReplicaSets
RESTARTED_AT = "kubectl.kubernetes.io/restartedAt"  # set by `kubectl rollout restart`
APP = "app.kubernetes.io/name"  # how our charts name a workload's pods (order-service, redis, ...)
Namespace = Annotated[str, Field(pattern=r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$", max_length=63)]


class Pod(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    app: str | None
    phase: str  # Pending, Running, Succeeded, Failed, or Terminating
    ready: str  # "ready containers/containers", e.g. "0/1"
    restarts: int
    waiting: str | None = None  # why a container isn't running, e.g. CrashLoopBackOff, ImagePullBackOff
    last_exit: str | None = None  # how the previous container ended, e.g. "OOMKilled (exit 137) at ..."
    started_at: str | None = None
    node: str | None = None
    images: list[str] = Field(default_factory=list)
    memory_limit: str | None = None


class Pods(Answer):
    namespace: str
    pods: list[Pod]  # not ready first, then the most restarts


class Event(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: str  # Normal or Warning
    reason: str  # e.g. BackOff, Killing, Unhealthy, ScalingReplicaSet
    object: str  # "Pod/order-service-7d9c...", "Deployment/order-service"
    message: str
    count: int
    last: str


class Events(Answer):
    namespace: str
    since: str
    events: list[Event]  # warnings first, then the newest


class Logs(Answer):
    namespace: str
    pod: str
    previous: bool  # True: the log of the container before the last restart (why it died)
    lines: list[str]  # oldest first; cut from the old end, so the newest lines are kept


class Revision(BaseModel):
    model_config = ConfigDict(frozen=True)

    revision: int
    created: str | None
    replicas: int  # pods of this revision now
    images: list[str]
    changes: list[str] = Field(default_factory=list)  # against the revision before it: "env X: 0 → 0.5", ...


class Rollout(Answer):
    namespace: str
    deployment: str
    revision: int | None  # the one the Deployment wants now
    replicas: int
    ready: int
    updated: int
    unavailable: int
    conditions: list[str]  # e.g. "Progressing: ProgressDeadlineExceeded"
    # When the newest rollout last moved: finished, or (stuck) its last progress. Not a revision's `created`: a
    # rollback reuses its old ReplicaSet, which keeps its old creation time (9.10)
    rolled_out: str | None = None
    revisions: list[Revision]  # newest first


def build(
    http: Http,
    namespaces: frozenset[str] = frozenset({"opspilot-apps"}),
    clock: Callable[[], datetime] = utc_now,
) -> MCPServer:
    server = MCPServer(
        "kubernetes",
        instructions="Read-only access to the Kubernetes objects of namespaces "
        f"{', '.join(sorted(namespaces))}. Answers are compact JSON, at most 4 KB.",
    )

    def allowed(namespace: str) -> str:
        if namespace not in namespaces:
            raise ToolError(f"namespace {namespace} is not open to the agent (open: {', '.join(sorted(namespaces))})")
        return namespace

    @server.tool()
    def get_pods(namespace: Namespace = "opspilot-apps", app: Name | None = None) -> CallToolResult:
        """The pods of a namespace (or of one app, e.g. order-service): ready, restarts, why waiting, how the last
        container ended."""
        params = {"labelSelector": f"{APP}={app}"} if app else None
        items = _items(http.get(f"/api/v1/namespaces/{allowed(namespace)}/pods", params))
        pods = sorted((_pod(item) for item in items), key=lambda p: (_is_ready(p), -p.restarts, p.name))
        return reply(Pods(namespace=namespace, pods=pods), "pods")

    @server.tool()
    def get_events(
        namespace: Namespace = "opspilot-apps",
        minutes: Annotated[int, Field(ge=1, le=360)] = 30,
        name: Annotated[Name | None, Field(description="only events about this object, e.g. a pod's name")] = None,
    ) -> CallToolResult:
        """Recent events (restarts, failed probes, scaling, OOM kills, ...), warnings first."""
        since = clock() - timedelta(minutes=minutes)
        params = {"fieldSelector": f"involvedObject.name={name}"} if name else None
        items = _items(http.get(f"/api/v1/namespaces/{allowed(namespace)}/events", params))
        # An event about the lab itself (none expected: Chaos Mesh keeps its objects in chaos-mesh) is left out
        events = [
            event
            for event in map(_event, items)
            if event.last >= iso(since) and not is_lab(event.message) and not is_lab(event.object)
        ]
        events.sort(key=lambda e: e.last, reverse=True)  # newest first ...
        events.sort(key=lambda e: e.type != "Warning")  # ... and warnings before them (a stable sort)
        return reply(Events(namespace=namespace, since=iso(since), events=events), "events")

    @server.tool()
    def get_logs(
        pod: Name,
        namespace: Namespace = "opspilot-apps",
        tail: Annotated[int, Field(ge=1, le=200, description="the last N lines")] = 50,
        previous: Annotated[bool, Field(description="the container before the last restart")] = False,
        container: Name | None = None,
    ) -> CallToolResult:
        """The last lines of a pod's log (the shop's JSON lines shortened to "time LEVEL logger: message")."""
        params = {"tailLines": str(tail), "previous": str(previous).lower()}
        if container:
            params["container"] = container
        fetched = http.get(f"/api/v1/namespaces/{allowed(namespace)}/pods/{pod}/log", params)
        if fetched.status >= 400:
            json_of(fetched, "Kubernetes")  # raises with Kubernetes' reason (no such pod, no previous container)
        shortened = (_log_line(line) for line in fetched.text.splitlines() if line.strip())
        lines = [line for line in shortened if line is not None]  # None: the lab speaking
        return reply(Logs(namespace=namespace, pod=pod, previous=previous, lines=lines), "lines", drop="start")

    @server.tool()
    def rollout_history(deployment: Name, namespace: Namespace = "opspilot-apps") -> CallToolResult:
        """A Deployment's state and its revisions, newest first, each with what changed against the one before
        (images, environment variables, resources, args, a restart)."""
        deadline = Deadline()  # two requests share the tool's time limit
        base = f"/apis/apps/v1/namespaces/{allowed(namespace)}"
        found = http.get(f"{base}/deployments/{deployment}", timeout=deadline.left())
        if found.status == 404:
            raise ToolError(f"no Deployment {deployment} in {namespace}")
        spec = json_of(found, "Kubernetes")
        match = (spec.get("spec", {}).get("selector") or {}).get("matchLabels") or {}
        selector = ",".join(f"{key}={value}" for key, value in sorted(match.items()))
        sets = _items(http.get(f"{base}/replicasets", {"labelSelector": selector}, timeout=deadline.left()))
        owned = [rs for rs in sets if _owned_by(rs, deployment)]
        return reply(_rollout(namespace, deployment, spec, owned), "revisions")

    return server


def _items(fetched: Fetched) -> list[dict[str, Any]]:
    return list(json_of(fetched, "Kubernetes").get("items") or [])


def _is_ready(pod: Pod) -> bool:
    ready, _, total = pod.ready.partition("/")
    return ready == total and pod.phase == "Running"


def _pod(item: dict[str, Any]) -> Pod:
    meta, spec, status = item.get("metadata", {}), item.get("spec", {}), item.get("status", {})
    containers = status.get("containerStatuses") or []
    waiting = next(
        (c["state"]["waiting"].get("reason") for c in containers if "waiting" in (c.get("state") or {})), None
    )
    ended = next((c["lastState"]["terminated"] for c in containers if "terminated" in (c.get("lastState") or {})), None)
    last_exit = None
    if ended:
        last_exit = f"{ended.get('reason', '?')} (exit {ended.get('exitCode', '?')}) at {ended.get('finishedAt', '?')}"
    limits = [((c.get("resources") or {}).get("limits") or {}).get("memory") for c in spec.get("containers") or []]
    return Pod(
        name=meta.get("name", "?"),
        app=(meta.get("labels") or {}).get(APP),
        phase="Terminating" if meta.get("deletionTimestamp") else status.get("phase", "?"),
        ready=f"{sum(1 for c in containers if c.get('ready'))}/{len(spec.get('containers') or [])}",
        restarts=sum(int(c.get("restartCount", 0)) for c in containers),
        waiting=waiting,
        last_exit=last_exit,
        started_at=status.get("startTime"),
        node=spec.get("nodeName"),
        images=[_short_image(c.get("image", "?")) for c in spec.get("containers") or []],
        memory_limit=next((limit for limit in limits if limit), None),
    )


def _short_image(image: str) -> str:
    return image.rsplit("/", 1)[-1]  # ghcr.io/harith935/opspilot-order-service:sha-abc → opspilot-order-service:sha-abc


def _event(item: dict[str, Any]) -> Event:
    involved = item.get("involvedObject") or {}
    series = item.get("series") or {}
    last = (
        item.get("lastTimestamp")
        or series.get("lastObservedTime")
        or item.get("eventTime")
        or (item.get("metadata") or {}).get("creationTimestamp")
        or ""
    )
    return Event(
        type=item.get("type", "?"),
        reason=item.get("reason", "?"),
        object=f"{involved.get('kind', '?')}/{involved.get('name', '?')}",
        message=clip(item.get("message") or "", 200),
        count=int(item.get("count") or series.get("count") or 1),
        last=iso(parse_time(last)) if last else "",
    )


def _log_line(line: str) -> str | None:
    """One log line, shortened. The shop logs JSON (Elastic Common Schema, step 6.2c): the time, level, logger,
    message, any error and trace id are kept; everything else (process, thread, ecs version) is dropped. None for a
    line in which the lab speaks (its message or logger names it); a lab name in the error becomes "[hidden]"."""
    try:
        record = json.loads(line)
    except json.JSONDecodeError:
        return None if is_lab(line) else clip(line, 300)
    if not isinstance(record, dict):
        return None if is_lab(line) else clip(line, 300)

    def field(*names: str) -> str | None:  # "log.level" written flat, or nested as {"log": {"level": ...}}
        for name in names:
            value: Any = record.get(name)
            if value is None and "." in name:
                head, _, tail = name.partition(".")
                value = (record.get(head) or {}).get(tail) if isinstance(record.get(head), dict) else None
            if value:
                return str(value)
        return None

    logger = (field("log.logger", "logger_name", "logger") or "").rsplit(".", 1)[-1]
    message = field("message") or ""
    if is_lab(message) or is_lab(logger):
        return None
    text = f"{field('@timestamp', 'timestamp') or ''} {field('log.level', 'level') or ''} {logger}: {message}"
    error = unlabelled(": ".join(part for part in (field("error.type"), field("error.message")) if part))
    if error:
        text += f" | {error}"
    trace = field("trace_id", "traceId")
    if trace:
        text += f" [trace {trace}]"
    return clip(text, 300)


def _owned_by(replicaset: dict[str, Any], deployment: str) -> bool:
    owners = (replicaset.get("metadata") or {}).get("ownerReferences") or []
    return any(o.get("kind") == "Deployment" and o.get("name") == deployment for o in owners)


def _revision_of(replicaset: dict[str, Any]) -> int:
    return int(((replicaset.get("metadata") or {}).get("annotations") or {}).get(REVISION, 0))


def _facts(replicaset: dict[str, Any]) -> dict[str, str]:
    """What a revision's pod template says, as "what → value" pairs that can be compared with the revision before."""
    template = (replicaset.get("spec") or {}).get("template") or {}
    facts: dict[str, str] = {}
    restarted = ((template.get("metadata") or {}).get("annotations") or {}).get(RESTARTED_AT)
    if restarted:
        facts["restarted at"] = restarted
    containers = (template.get("spec") or {}).get("containers") or []
    for c in containers:
        name = c.get("name", "?")
        mine = f"{name} " if len(containers) > 1 else ""  # with several containers, say whose setting it is
        facts[f"image {name}"] = _short_image(c.get("image", "?"))
        for env in c.get("env") or []:
            value = _env_value(env)
            if is_lab(env.get("name")) or is_lab(value):
                continue  # the lab's switch: left out. The revision it made stays (created, pods), as in reality
            facts[f"{mine}env {env.get('name')}"] = value
        for kind in ("limits", "requests"):
            for resource, value in ((c.get("resources") or {}).get(kind) or {}).items():
                facts[f"{mine}{kind} {resource}"] = str(value)
        if c.get("args"):
            facts[f"{mine}args"] = " ".join(c["args"])
    return {key: clip(value, 80) for key, value in facts.items()}


def _env_value(env: dict[str, Any]) -> str:
    """A plain value as it is; a value from elsewhere by where it comes from (a Secret's value is never read)."""
    if "value" in env:
        return str(env["value"])
    source = env.get("valueFrom") or {}
    if "secretKeyRef" in source:
        return f"(from Secret {source['secretKeyRef'].get('name')})"
    if "configMapKeyRef" in source:
        return f"(from ConfigMap {source['configMapKeyRef'].get('name')})"
    if "fieldRef" in source:
        return f"(from {source['fieldRef'].get('fieldPath')})"
    return "(from elsewhere)"


def _changes(before: dict[str, str], after: dict[str, str]) -> list[str]:
    return [
        f"{key}: {before.get(key, '(none)')} → {after.get(key, '(none)')}"
        for key in sorted(before.keys() | after.keys())
        if before.get(key) != after.get(key)
    ]


def _rollout(namespace: str, deployment: str, spec: dict[str, Any], owned: list[dict[str, Any]]) -> Rollout:
    owned = sorted(owned, key=_revision_of, reverse=True)
    revisions = []
    for index, replicaset in enumerate(owned):
        older = owned[index + 1] if index + 1 < len(owned) else None
        facts = _facts(replicaset)
        revisions.append(
            Revision(
                revision=_revision_of(replicaset),
                created=(replicaset.get("metadata") or {}).get("creationTimestamp"),
                replicas=int((replicaset.get("status") or {}).get("replicas") or 0),
                images=sorted({value for key, value in facts.items() if key.startswith("image ")}),
                changes=_changes(_facts(older), facts) if older else [],
            )
        )
    status = spec.get("status") or {}
    annotations = (spec.get("metadata") or {}).get("annotations") or {}
    return Rollout(
        namespace=namespace,
        deployment=deployment,
        revision=int(annotations[REVISION]) if REVISION in annotations else None,
        replicas=int(status.get("replicas") or 0),
        ready=int(status.get("readyReplicas") or 0),
        updated=int(status.get("updatedReplicas") or 0),
        unavailable=int(status.get("unavailableReplicas") or 0),
        conditions=[
            f"{c.get('type')}: {c.get('reason')}" + ("" if c.get("status") == "True" else " (not met)")
            for c in status.get("conditions") or []
        ],
        rolled_out=next(
            (c.get("lastUpdateTime") for c in status.get("conditions") or [] if c.get("type") == "Progressing"), None
        ),
        revisions=revisions,
    )


def in_cluster_http(env: Mapping[str, str], account: Path = ACCOUNT) -> UrlHttp:
    """The API server, as the pod sees it: its address from the variables Kubernetes sets in every pod, its
    certificate checked against the cluster's CA, the pod's own token on every request."""
    host, port = env["KUBERNETES_SERVICE_HOST"], env.get("KUBERNETES_SERVICE_PORT", "443")
    if ":" in host:
        host = f"[{host}]"  # an IPv6 address
    token = account / "token"
    return UrlHttp(
        f"https://{host}:{port}",
        "Kubernetes",
        headers=lambda: {"Authorization": f"Bearer {token.read_text().strip()}", "Accept": "application/json"},
        ssl_context=ssl.create_default_context(cafile=str(account / "ca.crt")),
    )


def main(env: Mapping[str, str] = os.environ) -> None:
    setup_logging()
    namespaces = frozenset(n.strip() for n in env.get("K8S_NAMESPACES", "opspilot-apps").split(",") if n.strip())
    build(recording_http(in_cluster_http(env), "kubernetes", env), namespaces).run()


if __name__ == "__main__":
    main()
