"""A very small Kubernetes API client: read one object, list some, patch one (ADR 0032 decision 2); create one and
read a pod's log, for the sandbox (step 10.4, ADR 0033).

The agent's read-only tool servers have their own client (mcp_servers/kubernetes.py) that can only GET; this one can
also PATCH and CREATE, and lives only in the executor's pod, whose ServiceAccount is the one allowed to write. Python's
own urllib, as everywhere else in the agent: no Kubernetes library to add.
"""

from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal, Protocol

ACCOUNT = Path("/var/run/secrets/kubernetes.io/serviceaccount")  # the pod's token and the cluster's CA
TIMEOUT_S = 10.0
BODY_LIMIT = 4 * 1024 * 1024  # a ReplicaSet list of one Deployment is a few hundred KB at most
LOG_LIMIT = 64 * 1024  # a pod's log: only its last lines are read

# How Kubernetes should read a patch (its Content-Type):
#   json:      a list of operations ("replace this path with that value"): exact, nothing merged (the rollback)
#   merge:     a partial object, merged key by key; a list in it replaces the whole list (HPA floor, replicas)
#   strategic: like merge, but lists Kubernetes knows (containers, env) are merged item by item (the restart)
PatchKind = Literal["json", "merge", "strategic"]
CONTENT_TYPES: dict[PatchKind, str] = {
    "json": "application/json-patch+json",
    "merge": "application/merge-patch+json",
    "strategic": "application/strategic-merge-patch+json",
}


class KubeError(Exception):
    """The API refused or couldn't be reached. `status` is the HTTP status (0: no answer at all)."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class Kube(Protocol):
    def get(self, path: str, params: Mapping[str, str] | None = None) -> dict[str, Any] | None:
        """The object, or None if it doesn't exist (404)."""
        ...

    def patch(self, path: str, body: object, kind: PatchKind) -> dict[str, Any]: ...


class SandboxKube(Protocol):
    """What the fixes need (executor/fixes.py): read, create (never change or delete), read a pod's log."""

    def get(self, path: str, params: Mapping[str, str] | None = None) -> dict[str, Any] | None: ...

    def create(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        """The object as created. KubeError 409 if one of that name exists already."""
        ...

    def text(self, path: str, params: Mapping[str, str] | None = None) -> str | None:
        """A plain-text answer (a pod's log), or None if there is none (404)."""
        ...


class UrlKube:
    """The real API server, as the pod's own ServiceAccount (its token is renewed while the pod runs: read per call)."""

    def __init__(self, base_url: str, account: Path = ACCOUNT) -> None:
        self._base = base_url.rstrip("/")
        self._token = account / "token"
        self._ssl = ssl.create_default_context(cafile=str(account / "ca.crt"))

    @classmethod
    def in_cluster(cls, env: Mapping[str, str], account: Path = ACCOUNT) -> UrlKube:
        host, port = env["KUBERNETES_SERVICE_HOST"], env.get("KUBERNETES_SERVICE_PORT", "443")
        if ":" in host:  # an IPv6 address goes in brackets in a URL
            host = f"[{host}]"
        return cls(f"https://{host}:{port}", account)

    def get(self, path: str, params: Mapping[str, str] | None = None) -> dict[str, Any] | None:
        url = self._base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        status, body = self._send(urllib.request.Request(url, headers=self._headers(), method="GET"))  # noqa: S310
        return None if status == 404 else body

    def patch(self, path: str, body: object, kind: PatchKind) -> dict[str, Any]:
        headers = {**self._headers(), "Content-Type": CONTENT_TYPES[kind]}
        data = json.dumps(body).encode()
        request = urllib.request.Request(self._base + path, data=data, headers=headers, method="PATCH")  # noqa: S310
        status, answer = self._send(request)
        if status == 404:
            raise KubeError(404, f"{path} doesn't exist")
        return answer

    def create(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        headers = {**self._headers(), "Content-Type": "application/json"}
        data = json.dumps(body).encode()
        request = urllib.request.Request(self._base + path, data=data, headers=headers, method="POST")  # noqa: S310
        status, answer = self._send(request)
        if status == 404:
            raise KubeError(404, f"{path} doesn't exist (no such namespace?)")
        return answer

    def text(self, path: str, params: Mapping[str, str] | None = None) -> str | None:
        url = self._base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        # */*, as kubectl asks: the API server negotiates a log stream only against its own formats (JSON, YAML,
        # protobuf) and answers "text/plain" with 406, then sends the log as plain text anyway
        headers = {**self._headers(), "Accept": "*/*"}
        status, raw = self._raw(urllib.request.Request(url, headers=headers, method="GET"), LOG_LIMIT)  # noqa: S310
        return None if status == 404 else raw.decode("utf-8", errors="replace")

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token.read_text().strip()}", "Accept": "application/json"}

    def _send(self, request: urllib.request.Request) -> tuple[int, dict[str, Any]]:
        status, raw = self._raw(request, BODY_LIMIT)
        return (404, {}) if status == 404 else (status, _json(raw))

    def _raw(self, request: urllib.request.Request, limit: int) -> tuple[int, bytes]:
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_S, context=self._ssl) as response:  # noqa: S310
                return response.status, response.read(limit)
        except urllib.error.HTTPError as error:
            with error:
                if error.code == 404:
                    return 404, b""
                raise KubeError(error.code, _reason(error.read(BODY_LIMIT))) from None
        except (TimeoutError, urllib.error.URLError) as error:
            raise KubeError(0, f"the Kubernetes API didn't answer: {error}") from None


def _json(raw: bytes) -> dict[str, Any]:
    try:
        body = json.loads(raw)
    except ValueError as e:
        raise KubeError(0, "the Kubernetes API answered something that isn't JSON") from e
    if not isinstance(body, dict):
        raise KubeError(0, "the Kubernetes API answered JSON that isn't an object")
    return body


def _reason(raw: bytes) -> str:
    """The Status object's message ("deployments.apps \\"x\\" is forbidden: ..."), short."""
    try:
        message = json.loads(raw).get("message", "")
    except (ValueError, AttributeError):
        message = raw.decode("utf-8", errors="replace")
    return str(message)[:300] or "no reason given"
