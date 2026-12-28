"""The Chaos API (Part B §B1's box of that name; step 12.7, ADR 0040): the live lab over HTTP.

    python -m opspilot_chaos.api

GET  /api/chaos        the scenarios a visitor may start, and the run that is going (or the last one). Open to anyone
POST /api/chaos/runs   {"scenario": "C05"} → 202 and the run. Refused with 404 (no such scenario), 403 (not a public
                       one), 409 (another fault is in) or 429 with Retry-After (one start per 10 minutes)
GET  /healthz/live     503 when the look for leftovers has stopped: Kubernetes then restarts the pod

Only the api-gateway can reach it (its NetworkPolicy). The gateway has checked the login by then, and says who is asking
in two headers it always writes itself: X-OpsPilot-User (the token's subject) and X-OpsPilot-Client-Ip.

Settings from the environment:
PROMETHEUS_URL   required: where each scenario's signal is read
FAULT_AT_MOST    seconds a fault nobody repairs stays in (default 1200)
PORT             default 9200
"""

from __future__ import annotations

import json
import logging
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated, Any

import uvicorn
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from opspilot_chaos import scenario
from opspilot_chaos.live import FAULT_AT_MOST, LiveLab, Refused, Run

log = logging.getLogger("chaos-api")


class Offer(BaseModel):
    """A scenario a visitor may start. Without its right answer: that would spoil the diagnosis."""

    id: str
    name: str


class Lab(BaseModel):
    scenarios: list[Offer]
    run: Run | None  # the one going, or the last one; None: nobody broke anything since the lab started


class Start(BaseModel):
    scenario: str = Field(max_length=20)


def create_app(lab: LiveLab) -> FastAPI:
    @asynccontextmanager
    async def life(_app: FastAPI) -> AsyncIterator[None]:
        lab.open()
        yield
        lab.close()  # before the process ends: a fault that is in goes out now

    app = FastAPI(title="OpsPilot Chaos API", lifespan=life)

    @app.exception_handler(Refused)
    async def refused(_request: Request, e: Refused) -> JSONResponse:
        """RFC 9457 Problem Details, as the Java services answer."""
        return JSONResponse(
            {"type": "about:blank", "title": e.title, "status": e.status, "detail": e.detail},
            status_code=e.status,
            headers={"Retry-After": str(e.retry_after)} if e.retry_after else None,
            media_type="application/problem+json",
        )

    @app.get("/api/chaos")
    def look() -> Lab:
        return Lab(scenarios=[Offer(id=s.id, name=s.name) for s in lab.public()], run=lab.current())

    @app.post("/api/chaos/runs", status_code=202)
    def start(
        body: Start,
        x_opspilot_user: Annotated[str, Header()] = "",
        x_opspilot_client_ip: Annotated[str, Header()] = "",
    ) -> Run:
        if not x_opspilot_user or not x_opspilot_client_ip:  # not through the gateway: nobody to count the start for
            raise Refused(401, "Login required", "Log in to break something.")
        return lab.start(body.scenario.upper(), x_opspilot_user, x_opspilot_client_ip)

    @app.get("/healthz/live")
    def live() -> JSONResponse:
        alive = lab.alive()
        return JSONResponse({"status": "alive" if alive else "stopped"}, status_code=200 if alive else 503)

    return app


class JsonLines(logging.Formatter):
    """One JSON object per line (CLAUDE.md §7), as the agent and the executor log."""

    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "service": "chaos-api",
            "message": record.getMessage(),
        }
        if run_id := getattr(record, "run_id", None):
            line["run_id"] = run_id
        return json.dumps(line)


def main() -> None:
    from opspilot_chaos.cluster import KubeCluster  # here: the tests import this module without a cluster
    from opspilot_chaos.prom import HttpPrometheus

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLines())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    lab = LiveLab(
        KubeCluster(),
        HttpPrometheus(os.environ["PROMETHEUS_URL"]),
        scenario.load_all(),
        fault_at_most=float(os.environ.get("FAULT_AT_MOST", FAULT_AT_MOST)),
    )
    log.info("offering %s", ", ".join(s.id for s in lab.public()))
    port = int(os.environ.get("PORT", "9200"))
    uvicorn.run(create_app(lab), host="0.0.0.0", port=port, log_config=None, access_log=False)  # noqa: S104


if __name__ == "__main__":
    main()
