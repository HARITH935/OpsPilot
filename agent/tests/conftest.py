"""Shared test helpers: alerts made up to order, and the real ones from 8.5's graded run."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.state import Alert

GRADED = Path(__file__).parent / "data" / "graded-2026-12-14"  # the detector's events of chaos run 49250332712
T0 = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)


def make_alert(
    event_id: str,
    service: str = "order-service",
    features: tuple[str, ...] = ("cpu_cores",),
    at: datetime | timedelta = T0,
) -> Alert:
    """An AnomalyDetected envelope as the detector writes it (camelCase JSON). `at` may be an offset from T0."""
    when = T0 + at if isinstance(at, timedelta) else at
    return Alert.model_validate_json(json.dumps(raw_alert(event_id, service, features, when)))


def raw_alert(event_id: str, service: str, features: tuple[str, ...], when: datetime) -> dict[str, object]:
    return {
        "eventId": event_id,
        "eventType": "AnomalyDetected",
        "aggregateId": f"det-{event_id}",
        "occurredAt": when.isoformat().replace("+00:00", "Z"),
        "traceId": None,
        "version": 1,
        "payload": {
            "incidentId": f"det-{event_id}",
            "service": service,
            "score": 1.0,
            "threshold": 0.1,
            "topSignals": [
                {"column": f"{service}.{f}", "error": 1.0, "normal": 0.01, "ratio": 100.0} for f in features
            ],
            "windowStart": (when - timedelta(minutes=10)).isoformat().replace("+00:00", "Z"),
            "windowEnd": when.isoformat().replace("+00:00", "Z"),
            "modelVersion": "model-v1",
        },
    }


def graded_lines(cluster: str) -> list[bytes]:
    """One cluster's AnomalyDetected messages, as they were read back from Kafka (in Kafka's order, not time order)."""
    return [line.encode() for line in (GRADED / f"{cluster}.jsonl").read_text().splitlines() if line.strip()]
