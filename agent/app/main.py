"""The agent as a service (step 9.1, ADR 0024).

    uv run uvicorn app.main:app --port 9000      # or: uv run python -m app.main (the image's command)

Settings from the environment:
KAFKA_BOOTSTRAP_SERVERS  default kafka-kafka-bootstrap.opspilot-data.svc:9092
INCIDENTS_TOPIC          default opspilot.incidents (AnomalyDetected in)
TIMELINE_TOPIC           default opspilot.timeline (AgentStepCompleted out)
CONSUMER_GROUP           default opspilot-agent
PORT                     default 9000
PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD   the database, read by libpq itself (never by our code)
GEMINI_API_KEY           the LLM (9.4); without it the investigation stops at the evidence
GEMINI_MODEL             default gemini-3.5-flash-lite
LLM_KILL_SWITCH          true: no model call at all (incidents are escalated, the reason on their timeline)
LLM_LOOK_TOKENS, LLM_DAILY_TOKENS       the token budgets (defaults 200 000 per look, 3 000 000 a day, UTC)
LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY   tracing to Langfuse Cloud (9.5); without them nothing is traced
LANGFUSE_BASE_URL        default https://cloud.langfuse.com (EU); LANGFUSE_TRACING_ENVIRONMENT, LANGFUSE_RELEASE
REDIS_CONTROL_HOST, REDIS_CONTROL_PORT (6379), REDIS_CONTROL_PASSWORD   the control-plane Redis behind GraphQL (12.3,
                         ADR 0027); without a host every GraphQL read goes to its source
MCP_RECORD_DIR           CI only: the tools' HTTP answers and the model's answers saved there (the replay tests)
EXECUTOR_URL, EXECUTOR_TOKEN   the executor pod that carries out approved plans (10.3, ADR 0032); unset: nothing is
                         carried out (approved plans wait)
FIX_SOURCE_COMMIT        the commit the executor's sandbox image was built from (10.4, ADR 0033): an approved fix pull
                         request is written against the files at that commit (read from GITHUB_REPOSITORY); unset, or
                         no GEMINI_API_KEY: such plans go to a human

PROMETHEUS_URL, JAEGER_URL   the tool servers (9.2) and, since 12.2, the live service health in GraphQL

Endpoints: /healthz/live, /healthz/ready, /metrics (Prometheus), /status (the same counters as JSON),
GET /api/incidents/{id} (an incident's whole state, read-only),
POST /api/incidents/{id}/approve and /reject (10.2, ADR 0031: an admin's answer to the plan an incident waits on; the
gateway lets only ADMIN through, this service is reachable only through it); an approved plan is then carried out by
the Remediator thread (10.3 + 10.5, app/recovery.py), which also checks that the shop recovered,
POST /graphql (12.2, ADR 0025: the incident history and the service health, read-only; app/graphql_api.py).
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import os
import re
import sys
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import AbstractContextManager, asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from app.cache import Cache, CacheMetrics, cache_from_env
from app.consumer import ConsumerLoop, Counters, DecisionRefused, Handler, kafka_consumer
from app.executor_client import executor_from_env
from app.fixer import fixer_from_env
from app.graph import build_graph, config, serializer
from app.graphql_api import graphql_router
from app.health import HealthReader, health_from_env
from app.llm import LlmCounters, PostgresLedger, llm_from_env
from app.memory import memory_from_env
from app.recovery import RecoveryCheck, Remediator, lag_from_env
from app.recovery import health_from_env as recovery_health
from app.remediation import plan_id
from app.state import IncidentState
from app.store import PostgresStore, Store
from app.tools import Tools, stdio_tools
from app.tracing import Tracer, tracer_from_env

log = logging.getLogger("agent")


class Settings(BaseModel):
    kafka_bootstrap_servers: str = "kafka-kafka-bootstrap.opspilot-data.svc:9092"
    incidents_topic: str = "opspilot.incidents"
    timeline_topic: str = "opspilot.timeline"
    consumer_group: str = "opspilot-agent"
    port: int = 9000
    # 9.10: the first look waits this long after an incident's first alarm (ADR 0039 addendum 1); 0: no wait,
    # and only alarms start later looks (addendum 4)
    investigate_after_s: int = Field(default=180, ge=0, le=600)

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Settings:
        return cls(**{name: env[name.upper()] for name in cls.model_fields if name.upper() in env})


@dataclass
class Parts:
    store: Store
    graph: Any
    handler: Handler
    loop: ConsumerLoop
    health: HealthReader | None = None  # live service health for GraphQL (12.2); None: serviceHealth says "not here"
    tracer: Tracer = field(default_factory=Tracer)  # Langfuse (9.5); the default traces nothing
    cache: Cache | None = (
        None  # GraphQL's answers in the control-plane Redis (12.3); None: every read goes to its source
    )
    remediator: Remediator | None = None  # carries out approved plans and checks recovery (10.3, 10.5)


def tools_factory(env: Mapping[str, str]) -> Callable[[], AbstractContextManager[Tools]] | None:
    """A fresh session with the five tool servers for each alert (they start on first use), if the pod has their
    settings (PROMETHEUS_URL as the sign; the chart sets all five). MCP_RECORD_DIR: their HTTP answers are saved there,
    for the replay tests (CI only)."""
    if not env.get("PROMETHEUS_URL"):
        return None
    record = Path(env["MCP_RECORD_DIR"]) if env.get("MCP_RECORD_DIR") else None

    def session() -> AbstractContextManager[Tools]:
        if record is not None:
            record.mkdir(parents=True, exist_ok=True)  # the servers append to <record>/<server>.jsonl
        return stdio_tools(env, record)

    return session


def build_parts(settings: Settings) -> tuple[Parts, Any]:
    """The real parts: one connection pool shared by the store and LangGraph's checkpointer, Kafka in and out.
    Returns the pool too, to close it at shutdown."""
    import psycopg
    import psycopg_pool
    from langgraph.checkpoint.postgres import PostgresSaver

    from app.pool import open_pool
    from app.timeline import KafkaPublisher

    pool = open_pool()
    checkpointer = PostgresSaver(pool, serde=serializer())  # type: ignore[arg-type]
    checkpointer.setup()  # its own tables, created or migrated: idempotent
    store = PostgresStore(pool)
    store.setup()
    ledger = PostgresLedger(pool)  # the LLM's cache and the day's tokens
    ledger.setup()
    tracer = tracer_from_env(os.environ)  # Langfuse, or nothing without its keys
    memory = memory_from_env(os.environ, pool)  # 11.1: the model's folder, or no memory
    graph = build_graph(checkpointer, tracer, memory)
    cache = cache_from_env(os.environ)  # REDIS_CONTROL_HOST; the investigation never reads it, only GraphQL does
    executor = executor_from_env(os.environ)  # the executor pod (10.3), or None
    health = health_from_env(os.environ)
    llm = llm_from_env(os.environ, ledger, tracer)
    handler = Handler(
        store=store,
        graph=graph,
        publisher=KafkaPublisher(settings.kafka_bootstrap_servers, settings.timeline_topic),
        transient=(psycopg.OperationalError, psycopg_pool.PoolTimeout),
        tools=tools_factory(os.environ),
        settle=timedelta(seconds=settings.investigate_after_s),
        llm=llm,
        tracer=tracer,
        cache=cache,
        executor=executor,
        fixer=fixer_from_env(os.environ, llm),  # 10.4: writes approved fix pull requests, or None
    )
    consumer = kafka_consumer(settings.kafka_bootstrap_servers, settings.incidents_topic, settings.consumer_group)
    loop = ConsumerLoop(consumer, handler)
    check = RecoveryCheck(executor, recovery_health(os.environ), lag_from_env(os.environ))  # over 2 min, not 5
    remediator = Remediator(handler, check)
    handler.on_approved = remediator.watch
    return Parts(store, graph, handler, loop, health, tracer, cache, remediator), pool


def create_app(settings: Settings | None = None, parts: Parts | None = None) -> FastAPI:
    """The app. Tests hand in the parts (in-memory store and checkpointer, fake Kafka)."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        s = settings or Settings.from_env()
        pool = None
        p = parts
        if p is None:
            p, pool = build_parts(s)
        app.state.parts = p
        log.info("reading %s as group %s; steps to %s", s.incidents_topic, s.consumer_group, s.timeline_topic)
        p.loop.start()
        if p.remediator is not None:
            p.remediator.start()
        yield
        if p.remediator is not None:
            p.remediator.stop()
        p.loop.stop()
        p.tracer.shutdown()  # what is still queued goes to Langfuse before the pod stops
        if pool is not None:
            pool.close()

    app = FastAPI(title="OpsPilot agent", lifespan=lifespan)
    app.include_router(graphql_router(), prefix="/graphql")

    @app.get("/healthz/live")
    def live() -> Response:
        parts = app.state.parts
        if not parts.loop.alive:
            return JSONResponse({"status": "consumer stopped"}, status_code=503)
        if parts.remediator is not None and not parts.remediator.alive:
            return JSONResponse({"status": "remediation loop stopped"}, status_code=503)
        return JSONResponse({"status": "alive"})

    @app.get("/healthz/ready")
    def ready() -> Response:
        try:
            app.state.parts.store.ping()
        except Exception as e:  # any reason the database can't answer: not ready, say why
            return JSONResponse({"status": "database unreachable", "error": str(e)[:200]}, status_code=503)
        return JSONResponse({"status": "ready"})

    @app.get("/metrics")
    def metrics() -> Response:
        handler = app.state.parts.handler
        cache = app.state.parts.cache
        text = metrics_text(
            handler.counters, handler.llm.counters if handler.llm else None, cache.metrics if cache else None
        )
        return PlainTextResponse(text, media_type="text/plain; version=0.0.4")

    @app.get("/status")
    def status() -> dict[str, object]:
        handler = app.state.parts.handler
        c: Counters = handler.counters
        answer: dict[str, object] = {
            "alerts": c.alerts,
            "stepsPublished": c.steps_published,
            "publishFailures": c.publish_failures,
            "retries": c.retries,
            "investigations": c.investigations,
            "remediations": dict(c.remediations),
            "executor": handler.executor is not None,
            "fixer": handler.fixer is not None,
        }
        if handler.llm is not None:
            m = handler.llm.counters
            answer["llm"] = {
                "model": handler.llm.model.name,
                "killSwitch": handler.llm.kill_switch,
                "calls": m.calls,
                "tokens": m.tokens,
                "cacheHits": m.cache_hits,
                "refused": m.refused,
                "failed": m.failed,
            }
        answer["controlCache"] = app.state.parts.cache is not None  # GraphQL's Redis (12.3)
        tracer: Tracer = app.state.parts.tracer
        answer["tracing"] = {"to": tracer.base_url} if tracer.enabled else None
        return answer

    @app.get("/api/incidents/{incident_id}")
    def incident(incident_id: str) -> dict[str, object]:
        values = app.state.parts.graph.get_state(config(incident_id)).values
        if not values:
            raise HTTPException(status_code=404, detail=f"no incident {incident_id}")
        return public(IncidentState.model_validate(values))

    @app.post("/api/incidents/{incident_id}/approve")
    def approve(incident_id: str, body: Decision, request: Request) -> dict[str, object]:
        return decide(incident_id, "approved", body, request)

    @app.post("/api/incidents/{incident_id}/reject")
    def reject(incident_id: str, body: Decision, request: Request) -> dict[str, object]:
        return decide(incident_id, "rejected", body, request)

    def decide(incident_id: str, decision: str, body: Decision, request: Request) -> dict[str, object]:
        by = approver(request.headers.get("authorization"), request.cookies.get(TOKEN_COOKIE))
        try:
            state = app.state.parts.handler.decide(incident_id, decision, body.plan_id, by)
        except DecisionRefused as e:
            raise HTTPException(status_code=404 if e.reason == "not_found" else 409, detail=str(e)) from e
        log.info("%s by %s", decision, by, extra={"incident_id": incident_id})
        return public(state)

    return app


class Decision(BaseModel):
    """What an admin sends with a yes or a no: the plan they looked at, so a newer plan is never approved blind."""

    plan_id: str


def public(state: IncidentState) -> dict[str, object]:
    """An incident as the API shows it. Public through the gateway (12.2b): the tools' raw answers (logs, pod output)
    stay inside, as in GraphQL. With the plan's id: what an approve or reject must name (10.2)."""
    body = state.model_dump(mode="json")
    for item in body["evidence"]:
        item.pop("detail", None)
    body["plan_id"] = plan_id(state.plan) if state.plan else None
    return body


TOKEN_COOKIE = "opspilot_token"  # the gateway's GitHub login cookie (ADR 0022)
WHO = re.compile(r"[\w:.@-]{1,80}")


def approver(authorization: str | None, cookie: str | None) -> str:
    """Who answered, for the timeline: the `sub` of the token the gateway let through (a demo user, `github:<login>`).

    The signature is NOT checked here, on purpose (ADR 0031): the gateway already did, it checked the role too, and
    this service accepts requests only from the gateway (its NetworkPolicy). The name is a record for people to read,
    never what decides whether the answer counts. Anything unreadable is recorded as "admin"."""
    token = authorization[7:] if authorization and authorization.lower().startswith("bearer ") else cookie
    try:
        payload = (token or "").split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        sub = claims.get("sub")
    except (IndexError, ValueError, binascii.Error):  # not a JWT, or not JSON in it
        return "admin"
    return sub if isinstance(sub, str) and WHO.fullmatch(sub) else "admin"


def metrics_text(c: Counters, llm: LlmCounters | None = None, cache: CacheMetrics | None = None) -> str:
    lines = [
        "# HELP agent_alerts_total AnomalyDetected messages read, by what became of them",
        "# TYPE agent_alerts_total counter",
        *(f'agent_alerts_total{{result="{k}"}} {v}' for k, v in c.alerts.items()),
        "# HELP agent_steps_published_total AgentStepCompleted events delivered to the timeline topic",
        "# TYPE agent_steps_published_total counter",
        f"agent_steps_published_total {c.steps_published}",
        "# HELP agent_step_publish_failures_total steps that didn't reach the timeline topic (kept in the checkpoint)",
        "# TYPE agent_step_publish_failures_total counter",
        f"agent_step_publish_failures_total {c.publish_failures}",
        "# HELP agent_retries_total alerts read again because the database couldn't be reached",
        "# TYPE agent_retries_total counter",
        f"agent_retries_total {c.retries}",
        "# HELP agent_investigations_total rounds of evidence gathering: dependency analysis and the five specialists",
        "# TYPE agent_investigations_total counter",
        f"agent_investigations_total {c.investigations}",
        "# HELP agent_remediations_total approved plans carried out (or not) and recovery verdicts (10.3, 10.5)",
        "# TYPE agent_remediations_total counter",
        *(f'agent_remediations_total{{result="{k}"}} {v}' for k, v in c.remediations.items()),
    ]
    if llm is not None:
        lines += [
            "# HELP agent_llm_calls_total questions the model answered (9.4)",
            "# TYPE agent_llm_calls_total counter",
            f"agent_llm_calls_total {llm.calls}",
            "# HELP agent_llm_tokens_total tokens those answers cost",
            "# TYPE agent_llm_tokens_total counter",
            f"agent_llm_tokens_total {llm.tokens}",
            "# HELP agent_llm_cache_hits_total questions answered from the cache, at no cost",
            "# TYPE agent_llm_cache_hits_total counter",
            f"agent_llm_cache_hits_total {llm.cache_hits}",
            "# HELP agent_llm_refused_total questions a guardrail refused: kill switch, look or daily budget",
            "# TYPE agent_llm_refused_total counter",
            *(f'agent_llm_refused_total{{reason="{k}"}} {v}' for k, v in llm.refused.items()),
            "# HELP agent_llm_failures_total questions the model was asked but gave no usable answer to",
            "# TYPE agent_llm_failures_total counter",
            f"agent_llm_failures_total {llm.failed}",
        ]
    if cache is not None:
        requests, errors = cache.snapshot()
        lines += [
            "# HELP cache_requests_total GraphQL lookups in the control-plane cache, by what became of them (12.3)",
            "# TYPE cache_requests_total counter",
            *(f'cache_requests_total{{cache="{c}",result="{r}"}} {n}' for (c, r), n in sorted(requests.items())),
            "# HELP cache_errors_total Redis calls that failed or entries that couldn't be read (the source was read)",
            "# TYPE cache_errors_total counter",
            *(f'cache_errors_total{{cache="{c}",operation="{o}"}} {n}' for (c, o), n in sorted(errors.items())),
        ]
    return "\n".join(lines) + "\n"


class JsonLines(logging.Formatter):
    """One JSON object per line (CLAUDE.md §7), with incident_id when a line is about one."""

    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "service": "agent",
            "logger": record.name,
            "message": record.getMessage(),
        }
        incident_id = getattr(record, "incident_id", None)
        if incident_id:
            line["incident_id"] = incident_id
        if record.exc_info:
            line["error"] = self.formatException(record.exc_info)
        return json.dumps(line)


def setup_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLines())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)


app = create_app()  # for `uvicorn app.main:app`; nothing connects until the app starts


def main() -> None:
    setup_logging()
    settings = Settings.from_env()
    # log_config=None: uvicorn's own lines go through the JSON handler too; no access log (a probe every 10 s)
    uvicorn.run(create_app(settings), host="0.0.0.0", port=settings.port, log_config=None, access_log=False)  # noqa: S104


if __name__ == "__main__":
    main()
