"""How the agent asks the executor (10.3, ADR 0032): the executor is another pod (agent/executor/), the only one
allowed to change the cluster. The agent sends it an approved plan and asks how the target's pods stand; for a fix
pull request (10.4, ADR 0033) it sends the fix's files and asks how the sandbox's test run stands.

EXECUTOR_URL    e.g. http://agent-executor.opspilot-agent.svc:9100 (the chart sets it); unset: no executor
EXECUTOR_TOKEN  the shared token from the Secret Helm generates; both pods get the same one
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from app.state import RemediationPlan

TIMEOUT_S = 10.0  # the executor patches one object: well under a second; a slow API server gets 10


@dataclass(frozen=True)
class Done:
    ok: bool  # carried out (or found carried out already for this plan)
    summary: str  # the executor's own words, or why nothing was done


@dataclass(frozen=True)
class Pods:
    settled: bool  # every desired pod of the latest spec updated, ready and available (at least one)
    ready: int
    desired: int


FixState = Literal["testing", "failed", "passed", "opened", "refused"]


@dataclass(frozen=True)
class FixRun:
    """A fix's test run in the sandbox (10.4): the executor's FixStatus. "refused": the executor wouldn't start it
    (or couldn't be reached), and `summary` says why."""

    state: FixState
    summary: str
    pull_request: str = ""  # its web address once opened


@dataclass(frozen=True)
class FixDraft:
    """What the fixer wrote (app/fixer.py): the pull request's title and text, and the files' whole new contents."""

    title: str
    body: str
    files: dict[str, str]  # path from the repository's root → content
    tokens: int = 0  # what writing it cost
    diff: str = ""  # what it changes (clipped): what a second attempt is shown if this one fails


class ExecutorUnavailable(Exception):
    """The executor didn't answer, or answered with an error: the target's state is unknown."""


class Executor(Protocol):
    def act(self, incident_id: str, plan_id: str, plan: RemediationPlan) -> Done: ...
    def pods(self, target: str) -> Pods: ...
    def start_fix(self, incident_id: str, fix_id: str, plan: RemediationPlan, draft: FixDraft) -> FixRun: ...
    def fix(self, fix_id: str) -> FixRun: ...


class HttpExecutor:
    def __init__(self, base_url: str, token: str, timeout: float = TIMEOUT_S) -> None:
        self._base = base_url.rstrip("/")
        self._token = token
        self._timeout = timeout

    def act(self, incident_id: str, plan_id: str, plan: RemediationPlan) -> Done:
        body = {
            "incident_id": incident_id,
            "plan_id": plan_id,
            "action": plan.action,
            "target": plan.target,
            "params": plan.params,
        }
        try:
            status, answer = self._send("POST", "/actions", body)
        except ExecutorUnavailable as e:
            return Done(False, str(e))
        if status == 200:
            return Done(True, str(answer.get("summary", "done")))
        return Done(False, f"the executor refused ({status}): {answer.get('detail', 'no reason given')}")

    def pods(self, target: str) -> Pods:
        status, answer = self._send("GET", f"/targets/{target}", None)
        if status != 200:
            raise ExecutorUnavailable(f"the executor answered {status}: {answer.get('detail', '')}"[:300])
        return Pods(settled=bool(answer["settled"]), ready=int(answer["ready"]), desired=int(answer["desired"]))

    def start_fix(self, incident_id: str, fix_id: str, plan: RemediationPlan, draft: FixDraft) -> FixRun:
        """Starts the sandbox's test run (202), or finds the one this fix id started before (the same answer)."""
        body = {
            "incident_id": incident_id,
            "plan_id": fix_id,
            "action": plan.action,
            "target": plan.target,
            "title": draft.title,
            "body": draft.body,
            "files": [{"path": path, "content": content} for path, content in sorted(draft.files.items())],
        }
        try:
            status, answer = self._send("POST", "/fixes", body)
        except ExecutorUnavailable as e:
            return FixRun("refused", str(e))
        if status == 202:
            try:
                return _fix_run(answer)
            except ExecutorUnavailable as e:
                return FixRun("refused", str(e))
        return FixRun("refused", f"the executor refused ({status}): {_detail(answer)}"[:600])

    def fix(self, fix_id: str) -> FixRun:
        status, answer = self._send("GET", f"/fixes/{fix_id}", None)
        if status != 200:
            raise ExecutorUnavailable(f"the executor answered {status}: {_detail(answer)}"[:300])
        return _fix_run(answer)

    def _send(self, method: str, path: str, body: object) -> tuple[int, dict[str, Any]]:
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"}
        request = urllib.request.Request(self._base + path, data=data, headers=headers, method=method)  # noqa: S310
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:  # noqa: S310
                return response.status, _json(response.read(65536))
        except urllib.error.HTTPError as error:
            with error:
                return error.code, _json(error.read(65536))
        except (TimeoutError, urllib.error.URLError) as error:
            raise ExecutorUnavailable(f"the executor is unreachable: {error}") from None


def _fix_run(answer: dict[str, Any]) -> FixRun:
    state = answer.get("state")
    if state not in ("testing", "failed", "passed", "opened"):
        raise ExecutorUnavailable(f"the executor answered an unknown fix state {state!r}")
    return FixRun(state, str(answer.get("summary", "")), str(answer.get("pull_request") or ""))


def _detail(answer: dict[str, Any]) -> str:
    """FastAPI's reason: a string, or (a body of the wrong shape) a list of what was wrong."""
    detail = answer.get("detail", "no reason given")
    if isinstance(detail, list):
        return "; ".join(f"{'.'.join(map(str, d.get('loc', [])))}: {d.get('msg', '')}" for d in detail[:3])
    return str(detail)


def _json(raw: bytes) -> dict[str, Any]:
    try:
        body = json.loads(raw)
    except ValueError:
        return {"detail": raw.decode("utf-8", errors="replace")[:300]}
    return body if isinstance(body, dict) else {"detail": str(body)[:300]}


def executor_from_env(env: Mapping[str, str]) -> HttpExecutor | None:
    if not env.get("EXECUTOR_URL"):
        return None
    return HttpExecutor(env["EXECUTOR_URL"], env.get("EXECUTOR_TOKEN", ""))
