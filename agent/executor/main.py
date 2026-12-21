"""The executor as a service (step 10.3, ADR 0032): the agent's image, its own pod and ServiceAccount.

    python -m executor.main      # the chart's command for this Deployment (the agent's is python -m app.main)

Settings from the environment:
EXECUTOR_TOKEN          required: every request must carry it (Authorization: Bearer ...); empty = the pod won't start
EXECUTOR_NAMESPACE      default opspilot-apps: the one namespace it acts in
EXECUTOR_DEPLOYMENTS    the Deployments it may change (comma-separated); their autoscalers too
EXECUTOR_STATEFULSETS   the StatefulSets it may scale
EXECUTOR_SANDBOX_IMAGE  the sandbox's image (10.4, ADR 0033); empty = no fixes tested here
EXECUTOR_SANDBOX_NAMESPACE  default opspilot-sandbox: where the sandbox's Jobs run
EXECUTOR_SOURCE_COMMIT  the commit the sandbox's sources are from: a fix's pull request branches off there
EXECUTOR_GITHUB_TOKEN   write access to the repository's contents and pull requests; empty = fixes are tested, not
                        turned into pull requests
EXECUTOR_GITHUB_REPO    default HARITH935/OpsPilot
PORT                    default 9100
KUBERNETES_SERVICE_HOST/PORT   set by Kubernetes in every pod: where the API server is

Endpoints:
POST /actions             {incident_id, plan_id, action, target, params} → 200 done / already done;
                          422 not allowed, 409 not possible now, 401 no or wrong token, 502 Kubernetes refused
GET  /targets/{name}      pods desired and ready, rolled out or not, the autoscaler's floor: for the recovery check
POST /fixes               {incident_id, plan_id, action, target, title, body, files} → 202: the sandbox tests it
                          (10.4); 422 not allowed, 409 no sandbox here
GET  /fixes/{plan_id}     testing / failed / passed / opened (with the pull request's address)
GET  /healthz/live, /metrics (Prometheus)
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse

from executor import fixes
from executor.actions import ActionRequest, Outcome, Refused, Targets, TargetStatus, execute, status
from executor.fixes import FixRequest, FixStatus, Sandbox
from executor.github import GitHub, github_from_env
from executor.kube import Kube, KubeError, SandboxKube, UrlKube

log = logging.getLogger("executor")


def create_app(
    kube: Kube,
    targets: Targets,
    token: str,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    sandbox: Sandbox | None = None,
    github: GitHub | None = None,
    sandbox_kube: SandboxKube | None = None,
) -> FastAPI:
    if not token:
        raise ValueError("EXECUTOR_TOKEN is empty: the executor refuses to run without one")
    app = FastAPI(title="OpsPilot executor")
    counts: dict[tuple[str, str], int] = {}  # (action, result) → how many

    def authorised(request: Request) -> None:
        given = request.headers.get("authorization", "")
        # compare_digest takes as long for a wrong first character as for a wrong last one: no hint from the timing
        if not hmac.compare_digest(given.encode(), f"Bearer {token}".encode()):
            raise HTTPException(status_code=401, detail="no valid token")

    @app.post("/actions", dependencies=[Depends(authorised)])
    def act(body: ActionRequest) -> Outcome:
        try:
            outcome = execute(kube, targets, body, clock)
        except Refused as e:
            _count(counts, body.action, "refused")
            log.warning("refused %s %s: %s", body.action, body.target, e, extra={"incident_id": body.incident_id})
            raise HTTPException(status_code=e.status, detail=str(e)) from e
        except KubeError as e:
            _count(counts, body.action, "failed")
            log.error(
                "Kubernetes refused %s %s: %s", body.action, body.target, e, extra={"incident_id": body.incident_id}
            )
            raise HTTPException(status_code=502, detail=f"Kubernetes answered {e.status}: {e}") from e
        _count(counts, body.action, outcome.result)
        log.info("%s", outcome.summary, extra={"incident_id": body.incident_id})
        return outcome

    @app.get("/targets/{name}", dependencies=[Depends(authorised)])
    def target(name: str) -> TargetStatus:
        try:
            return status(kube, targets, name)
        except Refused as e:
            raise HTTPException(status_code=404 if e.status == 422 else 409, detail=str(e)) from e
        except KubeError as e:
            raise HTTPException(status_code=502, detail=f"Kubernetes answered {e.status}: {e}") from e

    @app.post("/fixes", status_code=202, dependencies=[Depends(authorised)])
    def fix(body: FixRequest) -> FixStatus:
        if sandbox is None or sandbox_kube is None:
            raise HTTPException(status_code=409, detail="no sandbox here: fixes can't be tested")
        try:
            started, new = fixes.start(sandbox_kube, sandbox, targets, body)
        except Refused as e:
            _count(counts, body.action, "refused")
            log.warning("refused fix %s: %s", body.plan_id, e, extra={"incident_id": body.incident_id})
            raise HTTPException(status_code=e.status, detail=str(e)) from e
        except KubeError as e:
            _count(counts, body.action, "failed")
            log.error("Kubernetes refused the sandbox: %s", e, extra={"incident_id": body.incident_id})
            raise HTTPException(status_code=502, detail=f"Kubernetes answered {e.status}: {e}") from e
        _count(counts, body.action, "started" if new else "asked_again")
        log.info("fix %s: %s", body.plan_id, started.summary, extra={"incident_id": body.incident_id})
        return started

    @app.get("/fixes/{plan_id}", dependencies=[Depends(authorised)])
    def fix_status(plan_id: str) -> FixStatus:
        if sandbox is None or sandbox_kube is None:
            raise HTTPException(status_code=409, detail="no sandbox here: fixes can't be tested")
        try:
            return fixes.state(sandbox_kube, sandbox, plan_id, github)
        except Refused as e:
            raise HTTPException(status_code=404 if e.status == 409 else e.status, detail=str(e)) from e
        except KubeError as e:
            raise HTTPException(status_code=502, detail=f"Kubernetes answered {e.status}: {e}") from e

    @app.get("/healthz/live")
    def live() -> dict[str, str]:
        return {"status": "alive"}

    @app.get("/metrics")
    def metrics() -> PlainTextResponse:
        lines = [
            "# HELP executor_actions_total actions asked of the executor, by what became of them",
            "# TYPE executor_actions_total counter",
            *(f'executor_actions_total{{action="{a}",result="{r}"}} {n}' for (a, r), n in sorted(counts.items())),
        ]
        return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")

    return app


def _count(counts: dict[tuple[str, str], int], action: str, result: str) -> None:
    # Only known actions get their own series: a made-up action name must not create new series in Prometheus
    known = ("ROLLBACK_DEPLOYMENT", "RESTART_POD", "SCALE_DEPLOYMENT", *fixes.FIX_ACTIONS)
    name = action if action in known else "other"
    counts[(name, result)] = counts.get((name, result), 0) + 1


class JsonLines(logging.Formatter):
    """One JSON object per line (CLAUDE.md §7), as the agent logs."""

    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "service": "executor",
            "message": record.getMessage(),
        }
        if incident_id := getattr(record, "incident_id", None):
            line["incident_id"] = incident_id
        return json.dumps(line)


def main() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLines())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    targets = Targets.from_env(os.environ)
    kube = UrlKube.in_cluster(os.environ)
    sandbox = Sandbox.from_env(os.environ)
    github = github_from_env(os.environ)
    app = create_app(
        kube, targets, os.environ.get("EXECUTOR_TOKEN", ""), sandbox=sandbox, github=github, sandbox_kube=kube
    )
    log.info(
        "acting in %s on Deployments %s and StatefulSets %s",
        targets.namespace,
        sorted(targets.deployments),
        sorted(targets.statefulsets),
    )
    if sandbox:
        log.info(
            "testing fixes in %s from commit %s; pull requests %s",
            sandbox.namespace,
            sandbox.source_commit or "(unknown)",
            "on" if github else "off (no GitHub token)",
        )
    port = int(os.environ.get("PORT", "9100"))
    uvicorn.run(app, host="0.0.0.0", port=port, log_config=None, access_log=False)  # noqa: S104


if __name__ == "__main__":
    main()
