"""Serving: the release checked on load, every score exactly evaluate.py's, one event per alarm, nothing lost."""

import json
import logging
import math
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import numpy as np
import pytest
import torch
import uvicorn
from days import HISTORY

import serve
from opspilot_detector import dataset
from opspilot_detector import serving as serving_module
from opspilot_detector.evaluation import evaluate
from opspilot_detector.model import WINDOW, feature_errors
from opspilot_detector.prometheus import PrometheusError
from opspilot_detector.release import ReleaseError
from opspilot_detector.serving import (
    CATCH_UP,
    DELAY,
    Envelope,
    KafkaPublisher,
    OncePerMinute,
    PublishError,
    Release,
    Watcher,
    load_release,
    metrics_text,
)

STEP = 15
FAULTY = "inventory-service"
# Rows of the made-up segment (HISTORY + 250 rows) where inventory's numbers go wild: after the rows that are only
# history (8.7), as before
FAULTS = ((HISTORY + 100, HISTORY + 110), (HISTORY + 200, HISTORY + 215))
FIRST = HISTORY + WINDOW - 1 + 3 + CATCH_UP  # the first row a poll can look at with all its history inside the segment


class SegmentPrometheus:
    """Prometheus answering from a segment's numbers: each query looked up in features.yaml."""

    def __init__(self, segment: dataset.Segment, release: Release) -> None:
        self.values = {
            f.query: {
                int(t): float(v)
                for t, v in zip(segment.times, segment.values[:, segment.columns.index(f.column)], strict=True)
                if not math.isnan(v)
            }
            for f in release.features.items
        }
        self.down = False

    def range(self, query: str, start: int, end: int, step: int) -> dict[int, float]:
        if self.down:
            raise PrometheusError("URLError: connection refused")
        known = self.values[query]
        return {t: known[t] for t in range(start, end + 1, step) if t in known}


class FakeKafka:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict]] = []
        self.down = False
        self.served = 0

    def publish(self, key: str, value: bytes) -> None:
        if self.down:
            raise PublishError("Local: Broker transport failure")
        self.sent.append((key, json.loads(value)))

    def serve(self) -> None:
        self.served += 1


class Clock:
    def __init__(self, at: float = 0.0) -> None:
        self.at = at

    def __call__(self) -> float:
        return self.at


@pytest.fixture(scope="module")
def noisy(released: Path) -> Release:
    """The release as trained: its low lines switch alarms on and off often, plenty to compare with evaluate.py."""
    return load_release(released)


@pytest.fixture(scope="module")
def release(quiet_released: Path) -> Release:
    """Lines above anything on the normal segment: only the injected faults alarm."""
    return load_release(quiet_released)


@pytest.fixture(scope="module")
def segment(day: Path, release: Release) -> dataset.Segment:
    """Day1's first made-up segment (its times on the 15 s grid), inventory's numbers +3 during the two faults: far
    outside anything in training (the made-up values stay within 0.2-0.8)."""
    plain = dataset.load(day / "day1-segment1.csv.gz")
    values = plain.values.copy()
    columns = [plain.columns.index(c) for c in release.services[FAULTY].detector.columns]
    for first, last in FAULTS:
        values[first:last, columns] += 3.0
    return dataset.Segment("faulty", plain.times, plain.columns, values)


def watcher_for(segment: dataset.Segment, release: Release) -> tuple[Watcher, SegmentPrometheus, FakeKafka, Clock]:
    prometheus, kafka, clock = SegmentPrometheus(segment, release), FakeKafka(), Clock()
    return Watcher(release, prometheus, kafka, clock=clock), prometheus, kafka, clock


def poll_at(watcher: Watcher, clock: Clock, step_time: int) -> list[Envelope]:
    clock.at = step_time + DELAY + 2  # a poll 2 s after the quarter minute: the newest step looked at is step_time
    return watcher.poll()


def offline(release: Release, segment: dataset.Segment, service: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """evaluate.py's recipe on the whole segment at once: each window's newest step, score and alarm."""
    served = release.services[service]
    segment = dataset.judged_against_recent(segment, release.features)  # as evaluate.py does first
    cut, complete = dataset.scaled_windows(segment, served.scaler, release.features.zero_when_empty)
    scores = np.full(len(complete), np.nan)
    found = feature_errors(served.model, torch.from_numpy(cut), newest=served.detector.newest_steps).numpy()
    scores[complete] = found.mean(axis=1)
    return segment.times[WINDOW - 1 :], scores, served.detector.alarms(scores)


def switched_on(ends: np.ndarray, on: np.ndarray, first: int) -> list[int]:
    """The steps from `first` on where the alarm switches on (at `first` itself: on counts as switching on)."""
    start = int(np.flatnonzero(ends == first)[0])
    return [int(ends[i]) for i in range(start, len(on)) if on[i] and (i == start or not on[i - 1])]


def test_the_release_is_loaded_with_its_own_features(release: Release, released: Path) -> None:
    assert release.version == "model-v1"
    assert list(release.services) == ["api-gateway", "inventory-service", "order-service", "payment-service"]
    assert release.features.step_seconds == STEP
    assert (released / "features.yaml").read_bytes() == Path(serving_module.feature_file.FILE).read_bytes()


def test_a_changed_or_missing_file_is_refused(released: Path, tmp_path: Path) -> None:
    copy = tmp_path / "model-v1"
    shutil.copytree(released, copy)
    detector = copy / "payment-service" / "detector.json"
    spec = json.loads(detector.read_text())
    spec["threshold"] *= 10  # a quieter alarm, slipped in after the release
    detector.write_text(json.dumps(spec))
    with pytest.raises(ReleaseError, match="payment-service/detector.json is missing or not the file model-v1"):
        load_release(copy)
    detector.unlink()
    with pytest.raises(ReleaseError, match="missing"):
        load_release(copy)


def test_the_offline_recipe_is_evaluate_pys(noisy: Release, released: Path, segment: dataset.Segment) -> None:
    release = noisy
    report = {s.service: s for s in evaluate([segment], released, release.features).services}
    for service in release.services:
        ends, scores, on = offline(release, segment, service)
        assert report[service].over_line == int((scores > release.services[service].detector.threshold).sum())
        assert report[service].alarm_steps == int(on.sum())


def test_every_score_and_alarm_is_exactly_evaluate_pys(noisy: Release, segment: dataset.Segment) -> None:
    release = noisy
    watcher, _, kafka, clock = watcher_for(segment, release)
    first = int(segment.times[FIRST])
    served: dict[str, list[float | None]] = {s: [] for s in release.services}
    for t in segment.times[FIRST:]:
        poll_at(watcher, clock, int(t))
        for service, state in watcher.states.items():
            served[service].append(state.score)
            assert state.seen_until == int(t)
    for service in release.services:
        ends, scores, on = offline(release, segment, service)
        expected = scores[np.flatnonzero(ends == first)[0] :]
        got = np.array([np.nan if s is None else s for s in served[service]])
        np.testing.assert_allclose(got, expected, rtol=1e-5, equal_nan=True)
        published = [e["payload"]["windowEnd"] for k, e in kafka.sent if e["payload"]["service"] == service]
        assert published == [_iso(t) for t in switched_on(ends, on, first)], service
    assert len(kafka.sent) >= 5  # alarms switched on and off along the way (9 here): a real comparison


def test_each_fault_raises_one_alarm_30_s_after_it_starts(release: Release, segment: dataset.Segment) -> None:
    watcher, _, kafka, clock = watcher_for(segment, release)
    for t in segment.times[FIRST:]:
        poll_at(watcher, clock, int(t))
    # The fault's first step and the next two: three breaches in a row, the alarm is on at the third
    expected = [(FAULTY, _iso(int(segment.times[first_row + 2]))) for first_row, _ in FAULTS]
    assert [(e["payload"]["service"], e["payload"]["windowEnd"]) for _, e in kafka.sent] == expected
    assert watcher.states[FAULTY].published == 2


def test_the_event_is_the_envelope_with_the_alarm_inside(release: Release, segment: dataset.Segment) -> None:
    watcher, _, kafka, clock = watcher_for(segment, release)
    for t in segment.times[FIRST : FAULTS[0][1]]:
        poll_at(watcher, clock, int(t))
    key, event = next((k, e) for k, e in kafka.sent if e["payload"]["service"] == FAULTY)
    payload = event["payload"]
    assert set(event) == {"eventId", "eventType", "aggregateId", "occurredAt", "traceId", "version", "payload"}
    assert event["eventType"] == "AnomalyDetected" and event["version"] == 1 and event["traceId"] is None
    assert key == event["aggregateId"] == payload["incidentId"] != event["eventId"]  # keyed by incident (B2.2)
    detector = release.services[FAULTY].detector
    assert payload["threshold"] == detector.threshold and payload["score"] > detector.threshold
    assert payload["modelVersion"] == "model-v1"
    assert _unix(payload["windowEnd"]) - _unix(payload["windowStart"]) == (WINDOW - 1) * STEP
    assert _unix(event["occurredAt"]) == _unix(payload["windowEnd"]) + DELAY + 2
    signals = payload["topSignals"]
    assert len(signals) == 3 and all(s["column"].startswith(f"{FAULTY}.") for s in signals)
    assert [s["ratio"] for s in signals] == sorted((s["ratio"] for s in signals), reverse=True)
    assert Envelope.model_validate(event).payload.service == FAULTY  # reads back from the wire format


def test_a_slow_poll_misses_nothing(release: Release, segment: dataset.Segment) -> None:
    every_step, _, kafka1, clock1 = watcher_for(segment, release)
    every_minute, _, kafka4, clock4 = watcher_for(segment, release)
    for t in segment.times[FIRST:]:
        poll_at(every_step, clock1, int(t))
    for t in segment.times[FIRST::4]:  # a poll every minute: 3 steps missed each time
        poll_at(every_minute, clock4, int(t))

    assert len(found(kafka1)) == 2 and found(kafka4) == found(kafka1)


def test_an_outage_within_the_catch_up_loses_nothing(release: Release, segment: dataset.Segment) -> None:
    ends, _, on = offline(release, segment, FAULTY)
    alarm_at = switched_on(ends, on, int(segment.times[FIRST]))[0]
    every_step, _, kafka1, clock1 = watcher_for(segment, release)
    for t in segment.times[FIRST:]:
        poll_at(every_step, clock1, int(t))
    watcher, prometheus, kafka, clock = watcher_for(segment, release)
    poll_at(watcher, clock, alarm_at - STEP)
    # Prometheus away for the next CATCH_UP - 1 polls; the first one back reaches back exactly to the alarm's start
    poll_at(watcher, clock, alarm_at + (CATCH_UP - 1) * STEP)
    assert found(kafka) == [a for a in found(kafka1) if a[1] == _iso(alarm_at)]  # the same alarm, as if never away


def found(kafka: FakeKafka) -> list[tuple]:
    """Each alarm sent: its service, window, score and blamed signals (with how far above normal), in order."""
    alarms = [e["payload"] for _, e in kafka.sent]
    return sorted(
        (
            a["service"],
            a["windowEnd"],
            f"{a['score']:.6g}",
            [(s["column"], f"{s['ratio']:.6g}") for s in a["topSignals"]],
        )
        for a in alarms
    )


def test_started_during_an_alarm_it_is_reported_once(release: Release, segment: dataset.Segment) -> None:
    ends, _, on = offline(release, segment, FAULTY)
    during = [int(t) for t, alarm in zip(ends, on, strict=True) if alarm and t >= segment.times[FIRST]]
    watcher, _, kafka, clock = watcher_for(segment, release)
    start = during[1]  # the alarm has been on for a step already
    poll_at(watcher, clock, start)
    poll_at(watcher, clock, start + STEP)
    assert [e["payload"]["windowEnd"] for _, e in kafka.sent if e["payload"]["service"] == FAULTY] == [_iso(start)]


def test_prometheus_away_fails_the_poll_and_the_next_one_catches_up(release: Release, segment: dataset.Segment) -> None:
    ends, _, on = offline(release, segment, FAULTY)
    alarm_at = switched_on(ends, on, int(segment.times[FIRST]))[0]
    watcher, prometheus, kafka, clock = watcher_for(segment, release)
    poll_at(watcher, clock, alarm_at - 3 * STEP)
    prometheus.down = True
    for t in (alarm_at - 2 * STEP, alarm_at, alarm_at + STEP):  # away while the alarm switches on
        with pytest.raises(PrometheusError):
            poll_at(watcher, clock, t)
    assert watcher.counters.polls_failed == 3 and watcher.states[FAULTY].seen_until == alarm_at - 3 * STEP
    prometheus.down = False
    poll_at(watcher, clock, alarm_at + 2 * STEP)
    assert [e["payload"]["windowEnd"] for _, e in kafka.sent if e["payload"]["service"] == FAULTY] == [_iso(alarm_at)]


def test_kafka_away_keeps_the_event_until_it_is_delivered(release: Release, segment: dataset.Segment) -> None:
    ends, _, on = offline(release, segment, FAULTY)
    alarm_at = switched_on(ends, on, int(segment.times[FIRST]))[0]
    watcher, _, kafka, clock = watcher_for(segment, release)
    kafka.down = True
    new = poll_at(watcher, clock, alarm_at)
    assert [e.payload.service for e in new] == [FAULTY] and not kafka.sent
    assert len(watcher.pending) == 1 and watcher.counters.publish_failures == 1
    assert watcher.states[FAULTY].published == 0
    kafka.down = False
    assert poll_at(watcher, clock, alarm_at + STEP) == []  # no new alarm: the old one goes out
    assert [e["aggregateId"] for _, e in kafka.sent] == [new[0].aggregate_id]
    assert not watcher.pending and watcher.states[FAULTY].published == 1
    poll_at(watcher, clock, alarm_at + 2 * STEP)
    assert len(kafka.sent) == 1  # delivered once


def test_too_many_waiting_drops_the_oldest(
    release: Release, segment: dataset.Segment, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(serving_module, "MAX_PENDING", 1)
    watcher, _, kafka, clock = watcher_for(segment, release)
    kafka.down = True
    for t in segment.times[FIRST:]:
        poll_at(watcher, clock, int(t))
    first = int(segment.times[FIRST])
    made = sum(len(switched_on(*offline(release, segment, s)[::2], first)) for s in release.services)
    assert made >= 2 and watcher.counters.dropped == made - 1  # every alarm but the newest given up on
    assert len(watcher.pending) == 1 and not kafka.sent


def test_a_gap_in_the_newest_window_means_no_score(release: Release, segment: dataset.Segment) -> None:
    values = segment.values.copy()
    row = FIRST + 5
    values[row, segment.columns.index("api-gateway.requests_per_s")] = np.nan  # not one that reads empty as 0
    zero = next(c for c in sorted(release.features.zero_when_empty) if c.startswith("api-gateway."))
    values[row, segment.columns.index(zero)] = np.nan  # read as 0, as in training: not a gap
    gappy = dataset.Segment("gappy", segment.times, segment.columns, values)
    watcher, _, _, clock = watcher_for(gappy, release)
    poll_at(watcher, clock, int(segment.times[row]))
    assert watcher.states["api-gateway"].score is None and not watcher.states["api-gateway"].alarm
    assert watcher.states["api-gateway"].empty == {"api-gateway.requests_per_s": 1}  # /status says why
    assert watcher.states["payment-service"].score is not None  # the other services are scored as usual
    assert watcher.states["payment-service"].empty == {}
    poll_at(watcher, clock, int(segment.times[row + WINDOW]))  # the gap has left the newest window
    assert watcher.states["api-gateway"].score is not None and watcher.states["api-gateway"].empty == {}


def test_metrics_are_prometheus_text(release: Release, segment: dataset.Segment) -> None:
    watcher, prometheus, _, clock = watcher_for(segment, release)
    for t in segment.times[FIRST : FAULTS[0][1]]:
        poll_at(watcher, clock, int(t))
    prometheus.down = True
    with pytest.raises(PrometheusError):
        poll_at(watcher, clock, int(segment.times[FAULTS[0][1]]))
    text = metrics_text(watcher)
    samples = [line for line in text.splitlines() if not line.startswith("#")]
    sample = re.compile(r'[a-z_]+(\{[a-z]+="[a-z0-9.-]+"\})? (NaN|-?[0-9.]+(e[-+][0-9]+)?)')
    assert all(sample.fullmatch(line) for line in samples), [line for line in samples if not sample.fullmatch(line)]
    assert f'anomaly_detector_alarms_total{{service="{FAULTY}"}} 1.0' in samples
    assert f'anomaly_detector_alarm{{service="{FAULTY}"}} 1.0' in samples
    assert 'anomaly_detector_polls_total{result="failed"} 1.0' in samples
    assert 'anomaly_detector_model_info{version="model-v1"} 1.0' in samples
    assert text.count("# TYPE ") == 11 and text.endswith("\n")
    assert float(next(x for x in samples if x.startswith("anomaly_detector_last_poll_duration_seconds")).split()[1]) > 0


def test_kafka_publisher_without_a_broker_says_so(caplog: pytest.LogCaptureFixture) -> None:
    publisher = KafkaPublisher("127.0.0.1:1", "opspilot.incidents", timeout_seconds=1)  # nothing listens on port 1
    started = time.monotonic()
    with caplog.at_level(logging.INFO, logger="anomaly-detector.kafka"), pytest.raises(PublishError):
        publisher.publish("key", b"{}")
    assert time.monotonic() - started < 10
    # librdkafka's own complaint came through Python's logging (so the JSON handler), not on stderr
    assert any("127.0.0.1:1" in r.getMessage() for r in caplog.records if r.name == "anomaly-detector.kafka")


def test_a_repeated_complaint_goes_out_once_a_minute_with_a_count() -> None:
    clock = Clock(1000.0)
    quiet = OncePerMinute(every=60, clock=clock)

    def passes(message: str) -> str | None:
        record = logging.LogRecord("anomaly-detector.kafka", logging.ERROR, __file__, 1, message, (), None)
        return record.getMessage() if quiet.filter(record) else None

    refused = "Connect to ipv4#127.0.0.1:9092 failed: Connection refused (after {}ms in state CONNECT)"
    assert passes(refused.format(0)) == refused.format(0)
    clock.at += 1
    assert passes(refused.format(1)) is None  # the same complaint, other numbers: held back
    assert passes("Broker transport failure") == "Broker transport failure"  # another kind goes through at once
    clock.at += 30
    assert passes(refused.format(0)) is None
    clock.at += 30  # a minute after the first one went through
    assert passes(refused.format(2)) == refused.format(2) + " (and 2 like it in the last 60 s)"
    assert passes(refused.format(2)) is None  # and the next minute starts
    clock.at += 60
    assert passes(refused.format(3)) == refused.format(3) + " (and 1 like it in the last 60 s)"  # counted afresh


def test_every_poll_lets_kafka_hand_over_its_log(release: Release, segment: dataset.Segment) -> None:
    watcher, _, kafka, clock = watcher_for(segment, release)
    for t in segment.times[FIRST : FIRST + 3]:
        poll_at(watcher, clock, int(t))
    assert kafka.served == 3  # also when there was nothing to send


class Crashing:
    """A watcher whose poll fails: with Prometheus away, then with a bug."""

    step = 1

    def __init__(self, error: Exception) -> None:
        self.error = error
        self.polls = 0

    def poll(self) -> None:
        self.polls += 1
        raise self.error


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")  # the crash is the point
def test_the_loop_rides_out_prometheus_but_not_a_bug() -> None:
    away = serve.Loop(Crashing(PrometheusError("down")), offset=0)  # type: ignore[arg-type]
    away.start()
    time.sleep(1.5)
    assert away.alive and away._watcher.polls >= 2  # type: ignore[attr-defined]
    away.stop()
    bug = serve.Loop(Crashing(ValueError("a bug")), offset=0)  # type: ignore[arg-type]
    bug.start()
    time.sleep(0.5)
    assert not bug.alive  # liveness fails: Kubernetes restarts the pod


def test_settings_come_from_the_environment() -> None:
    settings = serve.Settings.from_env({"MODEL_DIR": "/m/model-v2", "KAFKA_TOPIC": "t", "PORT": "9000", "HOME": "/x"})
    assert settings.model_dir == Path("/m/model-v2") and settings.kafka_topic == "t" and settings.port == 9000
    assert settings.prometheus_url.endswith("opspilot-obs.svc:9090")  # the cluster's defaults otherwise


def test_an_alarm_is_logged_as_one_json_line_with_its_incident(release: Release, segment: dataset.Segment) -> None:
    watcher, _, _, clock = watcher_for(segment, release)
    records: list[logging.LogRecord] = []
    handler = logging.Handler()
    handler.emit = records.append  # type: ignore[method-assign]
    logging.getLogger("anomaly-detector").addHandler(handler)
    try:
        for t in segment.times[FIRST : FAULTS[0][1]]:
            poll_at(watcher, clock, int(t))
    finally:
        logging.getLogger("anomaly-detector").removeHandler(handler)
    alarm = next(r for r in records if r.getMessage().startswith(f"anomaly in {FAULTY}"))
    line = json.loads(serve.JsonLines().format(alarm))
    assert line["level"] == "WARNING" and line["service"] == "anomaly-detector"
    assert line["incident_id"] == line["event"]["aggregateId"] and line["timestamp"].endswith("Z")


def test_the_app_serves_health_metrics_and_status(release: Release, segment: dataset.Segment) -> None:
    watcher, _, _, clock = watcher_for(segment, release)
    clock.at = int(segment.times[FAULTS[0][1] - 1]) + DELAY + 2  # inside the first fault: the alarm is on
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(serve.create_app(watcher=watcher), port=port, log_config=None))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        # Until it answers and its first poll is done. "polls ok" is not enough: it counts the fetch, before the
        # scoring, so on a slow machine the alarm isn't set yet. Publishing the alarm is a poll's last step.
        for _ in range(200):
            try:
                if json.loads(_get(f"{base}/status")[1])["services"][FAULTY]["published"] >= 1:
                    break
            except OSError:
                pass
            time.sleep(0.05)
        assert _get(f"{base}/healthz/live") == (200, '{"status":"alive"}')
        assert json.loads(_get(f"{base}/healthz/ready")[1]) == {"status": "ready", "model": "model-v1"}
        status = json.loads(_get(f"{base}/status")[1])
        assert status["services"][FAULTY]["alarm"] is True and status["model"] == "model-v1"
        assert status["services"][FAULTY]["emptyInNewestWindow"] == {}  # nothing missing: it has a score
        with urllib.request.urlopen(f"{base}/metrics", timeout=5) as answer:
            assert answer.headers["Content-Type"].startswith("text/plain; version=0.0.4")
            assert 'anomaly_detector_model_info{version="model-v1"} 1.0' in answer.read().decode()
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def _get(url: str) -> tuple[int, str]:
    with urllib.request.urlopen(url, timeout=5) as answer:
        return answer.status, answer.read().decode()


def _iso(unix: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(unix))


def _unix(iso: str) -> int:
    from datetime import datetime

    return int(datetime.fromisoformat(iso).timestamp())


def test_serving_imports_without_mlflow() -> None:
    """The image has only the "serve" packages: serve.py and everything it loads must not need MLflow (training's)."""
    blocked = "import sys; sys.modules['mlflow'] = None; import serve; import opspilot_detector.release"
    root = Path(__file__).resolve().parent.parent
    result = subprocess.run([sys.executable, "-c", blocked], cwd=root, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    assert "mlflow" not in result.stderr
