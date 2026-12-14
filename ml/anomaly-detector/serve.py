"""The anomaly detector as a service (step 8.4, Part B §B4, ADR 0021 decision 9 and addendum 7).

    uv run python serve.py          # the image's command; settings from the environment:

MODEL_DIR                the unpacked release (default /models/model-v1, where the image puts it)
PROMETHEUS_URL           default http://obs-kube-prometheus-stack-prometheus.opspilot-obs.svc:9090
KAFKA_BOOTSTRAP_SERVERS  default kafka-kafka-bootstrap.opspilot-data.svc:9092
KAFKA_TOPIC              default opspilot.incidents
PORT                     default 8090

Every 15 s (2 s after each quarter minute) it polls Prometheus, scores every service and publishes AnomalyDetected
when an alarm switches on (opspilot_detector/serving.py). Endpoints: /healthz/live, /healthz/ready, /metrics
(Prometheus), /status (the same numbers as JSON, for a person).
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Response
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel

from opspilot_detector.prometheus import HttpPrometheus, PrometheusError
from opspilot_detector.serving import Envelope, KafkaPublisher, Watcher, load_release, metrics_text

log = logging.getLogger("anomaly-detector")

OFFSET = 2.0  # seconds after each 15 s mark: Prometheus has evaluated the rules of that moment by then
STUCK = 120.0  # seconds without a finished poll before liveness says the loop is stuck (a poll takes ~1 s)


class Settings(BaseModel):
    model_dir: Path = Path("/models/model-v1")
    prometheus_url: str = "http://obs-kube-prometheus-stack-prometheus.opspilot-obs.svc:9090"
    prometheus_timeout: float = 5.0  # per query: a hung Prometheus fails one poll, not the next 15 minutes
    kafka_bootstrap_servers: str = "kafka-kafka-bootstrap.opspilot-data.svc:9092"
    kafka_topic: str = "opspilot.incidents"
    port: int = 8090

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Settings:
        return cls(**{name: env[name.upper()] for name in cls.model_fields if name.upper() in env})


class Loop:
    """watcher.poll() every step, in its own thread. Prometheus being away is expected (logged, retried next step);
    anything else is a bug: the thread stops, liveness fails and Kubernetes restarts the pod, so it can't hide."""

    def __init__(self, watcher: Watcher, offset: float = OFFSET) -> None:
        self._watcher = watcher
        self._offset = offset
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="poll", daemon=True)
        self.finished = time.monotonic()  # when the last poll ended

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=30)

    @property
    def alive(self) -> bool:
        return self._thread.is_alive() and time.monotonic() - self.finished < STUCK

    def _run(self) -> None:
        step = self._watcher.step
        while not self._stop.is_set():
            try:
                self._watcher.poll()
            except PrometheusError as e:
                log.error("poll failed, next try in %d s: %s", step, e)
            self.finished = time.monotonic()
            self._stop.wait(step - (time.time() - self._offset) % step)  # until the next quarter minute + offset


def create_app(settings: Settings | None = None, watcher: Watcher | None = None) -> FastAPI:
    """The app. Tests hand in a watcher (fake Prometheus and Kafka); in the cluster it is built from the settings."""
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Before the first request is accepted: a pod is ready only with its models loaded and checked
        w = watcher or Watcher(
            release=load_release(settings.model_dir),
            prometheus=HttpPrometheus(settings.prometheus_url, timeout=settings.prometheus_timeout),
            publisher=KafkaPublisher(settings.kafka_bootstrap_servers, settings.kafka_topic),
        )
        loop = Loop(w)
        app.state.watcher, app.state.loop = w, loop
        log.info(
            "watching %s with %s, every %d s; alarms to %s",
            ", ".join(w.release.services),
            w.release.version,
            w.step,
            settings.kafka_topic,
        )
        loop.start()
        yield
        loop.stop()

    app = FastAPI(title="OpsPilot anomaly detector", lifespan=lifespan)

    @app.get("/healthz/live")
    def live() -> Response:
        loop: Loop = app.state.loop
        if loop.alive:
            return JSONResponse({"status": "alive"})
        return JSONResponse({"status": "stuck or stopped"}, status_code=503)

    @app.get("/healthz/ready")
    def ready() -> dict[str, str]:
        return {"status": "ready", "model": app.state.watcher.release.version}

    @app.get("/metrics")
    def metrics() -> Response:
        # Prometheus' text format, version 0.0.4: what every exporter speaks
        return PlainTextResponse(metrics_text(app.state.watcher), media_type="text/plain; version=0.0.4")

    @app.get("/status")
    def status() -> dict[str, object]:
        w: Watcher = app.state.watcher
        return {
            "model": w.release.version,
            "services": {
                service: {
                    "score": state.score,
                    "threshold": w.release.services[service].detector.threshold,
                    "alarm": state.alarm,
                    "seenUntil": None if state.seen_until is None else _iso(state.seen_until),
                    "published": state.published,
                    "emptyInNewestWindow": state.empty,  # column → empty steps of 40: why there is no score
                }
                for service, state in w.states.items()
            },
            "polls": {"ok": w.counters.polls_ok, "failed": w.counters.polls_failed},
            "pending": len(w.pending),
        }

    return app


class JsonLines(logging.Formatter):
    """One JSON object per line (CLAUDE.md §7): timestamp, level, service, message; incident_id and the event on
    an alarm, error with the traceback on a crash."""

    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, object] = {
            "timestamp": _iso(record.created),
            "level": record.levelname,
            "service": "anomaly-detector",
            "logger": record.name,
            "message": record.getMessage(),
        }
        event = getattr(record, "event", None)
        if isinstance(event, Envelope):
            line["incident_id"] = event.aggregate_id
            line["event"] = event.model_dump(mode="json", by_alias=True)
        if record.exc_info:
            line["error"] = self.formatException(record.exc_info)
        return json.dumps(line)


def _iso(unix: float) -> str:
    return datetime.fromtimestamp(unix, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def main() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLines())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    settings = Settings.from_env()
    # log_config=None: uvicorn's own lines go through the JSON handler too; no access log (a scrape every 15 s)
    uvicorn.run(create_app(settings), host="0.0.0.0", port=settings.port, log_config=None, access_log=False)  # noqa: S104 (a pod's port)


if __name__ == "__main__":
    main()
