"""Fix pull requests (step 10.4, ADR 0033): a fix is built and tested in the sandbox, then becomes a pull request.

    POST /fixes            {incident_id, plan_id, action, target, title, body, files}  → the sandbox starts (or runs)
    GET  /fixes/{plan_id}  testing → failed | passed → opened (the pull request's address)

The fix's files go into a ConfigMap and a Job in the sandbox namespace builds the target service with them and runs
its tests that need no Docker (deploy/sandbox/run.sh), with every connection blocked. Both are named after the plan
(`fix-<plan id>`): asked again, the executor finds them and starts nothing new. A passed fix becomes a pull request
from the branch opspilot/fix-<incident> with the label opspilot-autofix, if the executor has a GitHub token, and is
never merged. What the executor needs later lives in the ConfigMap and on GitHub: a restarted executor goes on.

What a fix may change is checked here first (and again in the sandbox): only files under the target service's
src/main or src/test (a config fix: only src/main/resources), text, at most 10 files and 300 KB.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

from executor.actions import Refused, Targets
from executor.github import FixFiles, GitHub, GitHubError
from executor.kube import KubeError, SandboxKube

FIX_ACTIONS = ("CODE_FIX_PR", "CONFIG_FIX_PR")
MAX_FILES = 10
MAX_FILE_BYTES = 100_000
MAX_TOTAL_BYTES = 300_000  # a ConfigMap holds 1 MiB; the fixes this is for change one to three files
DEADLINE_S = 900  # the Job is stopped after 15 min: a build that hangs mustn't hold the incident forever
KEEP_S = 3600  # Kubernetes removes a finished Job (and its pod) an hour later: no delete verb is needed
SUMMARY = "== sandbox summary"  # run.sh prints its summary after this line
LOG_LINES = "80"
# services/<service>/src/main/... or src/test/...: letters, digits and ._/- only, so a path is safe in a shell, a
# ConfigMap and a git tree alike
PATH = re.compile(r"^services/(?P<service>[a-z][a-z-]*)/src/(?P<part>main|test)/(?P<rest>[A-Za-z0-9_./-]+)$")


class FixFile(BaseModel):
    path: str = Field(max_length=300)
    content: str


class FixRequest(BaseModel):
    incident_id: str = Field(pattern=r"^[\w.:-]{1,80}$")
    plan_id: str = Field(pattern=r"^[0-9a-f]{12}$")  # app/remediation.py plan_id(): 12 hex digits
    action: str
    target: str
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(max_length=20_000)
    files: list[FixFile] = Field(min_length=1, max_length=MAX_FILES)


class FixStatus(BaseModel):
    plan_id: str
    state: Literal["testing", "failed", "passed", "opened"]
    summary: str  # what the sandbox found, or why there's no pull request
    pull_request: str | None = None  # its web address, once opened


@dataclass(frozen=True)
class Sandbox:
    namespace: str
    image: str
    source_commit: str  # the commit the image's sources are from: the pull request's branch starts there

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Sandbox | None:
        image = env.get("EXECUTOR_SANDBOX_IMAGE", "").strip()
        if not image:
            return None
        return cls(
            env.get("EXECUTOR_SANDBOX_NAMESPACE", "opspilot-sandbox"),
            image,
            env.get("EXECUTOR_SOURCE_COMMIT", "").strip(),
        )

    def path(self, kind: Literal["Job", "ConfigMap", "Pod"], name: str = "") -> str:
        base = {
            "Job": f"/apis/batch/v1/namespaces/{self.namespace}/jobs",
            "ConfigMap": f"/api/v1/namespaces/{self.namespace}/configmaps",
            "Pod": f"/api/v1/namespaces/{self.namespace}/pods",
        }[kind]
        return f"{base}/{name}" if name else base


def check(request: FixRequest, targets: Targets) -> None:
    """Refused (422) unless the fix is one the executor may test: the right action, a service it knows, paths inside
    that service, text of a sensible size."""
    if request.action not in FIX_ACTIONS:
        raise Refused(422, f"{request.action!r} is not a fix the executor tests")
    if request.target not in targets.deployments:
        raise Refused(422, f"{request.target!r} is not a service this executor knows")
    seen: set[str] = set()
    total = 0
    for f in request.files:
        m = PATH.match(f.path)
        if m is None or any(part in ("", ".", "..") for part in f.path.split("/")):
            raise Refused(422, f"{f.path!r}: a fix changes files under services/<service>/src/main or src/test only")
        if m["service"] != request.target:
            raise Refused(422, f"{f.path!r} is not in {request.target}")
        if request.action == "CONFIG_FIX_PR" and not f.path.startswith(
            f"services/{request.target}/src/main/resources/"
        ):
            raise Refused(422, f"{f.path!r}: a configuration fix changes src/main/resources only")
        if f.path in seen:
            raise Refused(422, f"{f.path!r} is in the fix twice")
        seen.add(f.path)
        size = len(f.content.encode("utf-8"))
        if size > MAX_FILE_BYTES or "\x00" in f.content:
            raise Refused(422, f"{f.path!r}: not a text file of at most {MAX_FILE_BYTES} bytes")
        total += size
    if total > MAX_TOTAL_BYTES:
        raise Refused(422, f"the fix's files come to {total} bytes, more than {MAX_TOTAL_BYTES}")


def start(kube: SandboxKube, sandbox: Sandbox, targets: Targets, request: FixRequest) -> tuple[FixStatus, bool]:
    """Checks the fix, then starts its sandbox run; True if it did. Already started for this plan: where it stands,
    and nothing new (False)."""
    check(request, targets)
    name = _name(request.plan_id)
    if kube.get(sandbox.path("Job", name)) is not None:
        return state(kube, sandbox, request.plan_id, None), False
    try:
        kube.create(sandbox.path("ConfigMap"), config_map(sandbox, name, request))
    except KubeError as e:
        if e.status != 409:  # 409: made by an earlier try that stopped before the Job: it holds the same fix
            raise
    kube.create(sandbox.path("Job"), job(sandbox, name, request.target))
    started = FixStatus(
        plan_id=request.plan_id,
        state="testing",
        summary=f"building and testing {request.target} with the fix's {len(request.files)} file(s) in the sandbox",
    )
    return started, True


def state(kube: SandboxKube, sandbox: Sandbox, plan_id: str, github: GitHub | None) -> FixStatus:
    """Where the plan's fix stands. Passed and a GitHub token here: the pull request is opened (or found open)."""
    name = _name(plan_id)
    found = kube.get(sandbox.path("Job", name))
    if found is None:
        raise Refused(409, f"no fix was started for plan {plan_id}")
    status = found.get("status", {})
    conditions = {c.get("type"): c for c in status.get("conditions", []) if c.get("status") == "True"}
    if "Complete" in conditions or int(status.get("succeeded", 0)) > 0:
        return _passed(kube, sandbox, plan_id, _summary(kube, sandbox, name), github)
    if "Failed" in conditions or int(status.get("failed", 0)) > 0:
        why = conditions.get("Failed", {})
        summary = _summary(kube, sandbox, name)
        if why.get("reason") == "DeadlineExceeded":
            summary = f"stopped after {DEADLINE_S // 60} min without an answer. {summary}"
        return FixStatus(plan_id=plan_id, state="failed", summary=summary)
    started = status.get("startTime", "")
    return FixStatus(
        plan_id=plan_id,
        state="testing",
        summary=f"building and testing in the sandbox{f' since {started}' if started else ''}",
    )


def _passed(kube: SandboxKube, sandbox: Sandbox, plan_id: str, tested: str, github: GitHub | None) -> FixStatus:
    if github is None:
        return FixStatus(plan_id=plan_id, state="passed", summary=f"{tested}. No pull request: no GitHub token here")
    stored = kube.get(sandbox.path("ConfigMap", _name(plan_id)))
    if stored is None:
        return FixStatus(
            plan_id=plan_id, state="passed", summary=f"{tested}. No pull request: the fix's files are gone"
        )
    data: dict[str, str] = stored.get("data", {})
    branch = branch_for(data.get("incident", plan_id))
    try:
        url = github.find(branch)
        note = ""
        if url is None:
            if not sandbox.source_commit:
                return FixStatus(
                    plan_id=plan_id, state="passed", summary=f"{tested}. No pull request: the source commit is unknown"
                )
            body = data.get("body", "") + "\n\n---\nTested in OpsPilot's sandbox before this pull request:\n\n```\n"
            body += tested + "\n```\n"
            url, note = github.open(branch, sandbox.source_commit, FixFiles(_files(data), data.get("title", ""), body))
    except GitHubError as e:  # tried again on the next question
        return FixStatus(
            plan_id=plan_id, state="passed", summary=f"{tested}. GitHub refused the pull request ({e.status}: {e})"
        )
    return FixStatus(plan_id=plan_id, state="opened", summary=tested + (f". {note}" if note else ""), pull_request=url)


# ── What goes into the cluster ─────────────────────────────────────────────────────────────────────────────────────
def config_map(sandbox: Sandbox, name: str, request: FixRequest) -> dict[str, Any]:
    """The fix's files as f0, f1, ... (a ConfigMap's keys can't hold a path), `paths` mapping them back, and what the
    pull request needs later."""
    data = {f"f{i}": f.content for i, f in enumerate(request.files)}
    data["paths"] = "".join(f"f{i} {f.path}\n" for i, f in enumerate(request.files))
    data.update(
        incident=request.incident_id,
        action=request.action,
        target=request.target,
        title=request.title,
        body=request.body,
    )
    return {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": name, "namespace": sandbox.namespace, "labels": _labels(request.plan_id)},
        "data": data,
    }


def job(sandbox: Sandbox, name: str, target: str) -> dict[str, Any]:
    """One try (no retries), 15 minutes at most, gone an hour after; a pod that passes the "restricted" Pod Security
    level, with no Kubernetes token and no network (the namespace's NetworkPolicy)."""
    plan = name.removeprefix("fix-")
    return {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {"name": name, "namespace": sandbox.namespace, "labels": _labels(plan)},
        "spec": {
            "backoffLimit": 0,
            "activeDeadlineSeconds": DEADLINE_S,
            "ttlSecondsAfterFinished": KEEP_S,
            "template": {
                "metadata": {"labels": _labels(plan)},
                "spec": {
                    "restartPolicy": "Never",
                    "automountServiceAccountToken": False,  # the sandbox may not talk to Kubernetes
                    "enableServiceLinks": False,
                    "securityContext": {
                        "runAsNonRoot": True,
                        "runAsUser": 10001,
                        "runAsGroup": 10001,
                        "seccompProfile": {"type": "RuntimeDefault"},
                    },
                    "containers": [
                        {
                            "name": "sandbox",
                            "image": sandbox.image,
                            "imagePullPolicy": "IfNotPresent",  # loaded into the nodes, never pulled
                            "args": [target],
                            "env": [
                                # every JVM (Maven's and the tests' fork) gets 40 % of the limit: both fit in it
                                {"name": "JAVA_TOOL_OPTIONS", "value": "-XX:MaxRAMPercentage=40"},
                            ],
                            "securityContext": {
                                "allowPrivilegeEscalation": False,
                                "capabilities": {"drop": ["ALL"]},
                                # the build writes target/ and Maven's bookkeeping in the image's own folders; the
                                # pod is thrown away after this one run
                                "readOnlyRootFilesystem": False,
                            },
                            "resources": {
                                "requests": {"cpu": "1", "memory": "1536Mi"},
                                "limits": {"memory": "2560Mi"},
                            },
                            "volumeMounts": [{"name": "patch", "mountPath": "/patch", "readOnly": True}],
                        }
                    ],
                    "volumes": [{"name": "patch", "configMap": {"name": name}}],
                },
            },
        },
    }


# ── Helpers ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _name(plan_id: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{12}", plan_id):
        raise Refused(422, f"{plan_id!r} is not a plan id")
    return f"fix-{plan_id}"


def branch_for(incident_id: str) -> str:
    """B5.4: opspilot/fix-<incident>; a branch name keeps letters, digits and . _ - only."""
    return "opspilot/fix-" + re.sub(r"[^A-Za-z0-9._-]", "-", incident_id)[:80]


def _labels(plan_id: str) -> dict[str, str]:
    return {
        "app.kubernetes.io/name": "opspilot-sandbox",
        "app.kubernetes.io/part-of": "opspilot",
        "opspilot.io/plan": plan_id,
    }


def _files(data: dict[str, str]) -> dict[str, str]:
    files: dict[str, str] = {}
    for line in data.get("paths", "").splitlines():
        key, _, path = line.partition(" ")
        if key in data and path:
            files[path] = data[key]
    return files


def _summary(kube: SandboxKube, sandbox: Sandbox, name: str) -> str:
    """run.sh's summary from the pod's log, or what Kubernetes says about a pod that never got there."""
    pods = kube.get(sandbox.path("Pod"), {"labelSelector": f"job-name={name}"}) or {}
    items = pods.get("items", [])
    if not items:
        return "the sandbox's pod is gone (its log with it)"
    pod = max(items, key=lambda p: p.get("metadata", {}).get("creationTimestamp", ""))
    log = kube.text(sandbox.path("Pod", pod["metadata"]["name"]) + "/log", {"tailLines": LOG_LINES}) or ""
    if SUMMARY in log:
        return log.rsplit(SUMMARY, 1)[1].strip()[:4000]
    for status in pod.get("status", {}).get("containerStatuses", []):
        ended = status.get("state", {}).get("terminated") or {}
        if ended.get("reason"):  # OOMKilled, Error, ...
            return f"the sandbox stopped before its summary: {ended['reason']} (exit {ended.get('exitCode')})"
    return "no summary from the sandbox (yet)"


__all__ = [
    "FIX_ACTIONS",
    "FixRequest",
    "FixStatus",
    "Sandbox",
    "branch_for",
    "check",
    "config_map",
    "job",
    "start",
    "state",
]
