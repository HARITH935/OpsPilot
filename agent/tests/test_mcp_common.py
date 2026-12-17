"""What every tool server relies on (mcp_servers/common.py): the 4 KB rule, time limits, errors that say why, and
recording / replaying answers. HTTP is tested against a real HTTP server on this machine, not a fake."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from pydantic import BaseModel

from mcp_servers import common
from mcp_servers.common import (
    ANSWER_LIMIT,
    Answer,
    Deadline,
    Exchange,
    Fetched,
    Recorder,
    Replay,
    ToolError,
    UrlHttp,
    clip,
    fit,
    json_of,
    number,
    parse_time,
    reply,
)


class Item(BaseModel):
    text: str


class Items(Answer):
    title: str = ""
    items: list[Item] = []


def many(count: int, size: int = 100) -> Items:
    return Items(items=[Item(text=f"{i:04d}" + "x" * size) for i in range(count)])


# ── the 4 KB rule ────────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_small_answer_is_left_whole() -> None:
    answer = many(3)
    assert fit(answer, "items") == answer


def test_a_big_answer_loses_items_from_the_end_and_says_how_many() -> None:
    fitted = fit(many(100), "items")
    assert len(fitted.model_dump_json(exclude_defaults=True).encode()) <= ANSWER_LIMIT
    assert fitted.items[0].text.startswith("0000")  # the first (most useful) kept
    assert fitted.omitted == 100 - len(fitted.items) > 0
    one_more = fitted.model_copy(update={"items": many(len(fitted.items) + 1).items})
    assert len(one_more.model_dump_json(exclude_defaults=True).encode()) > ANSWER_LIMIT  # as many as fit, not fewer


def test_logs_lose_their_oldest_lines_instead() -> None:
    fitted = fit(many(100), "items", drop="start")
    assert fitted.items[-1].text.startswith("0099")  # the newest (last) kept
    assert fitted.omitted == 100 - len(fitted.items)


def test_an_answer_that_cannot_fit_is_a_tool_error() -> None:
    with pytest.raises(ToolError, match="larger than 4 KB"):
        fit(Items(title="x" * 5000), "items")
    with pytest.raises(ToolError, match="larger than 4 KB"):
        fit(Items(title="x" * 5000))


def test_reply_gives_compact_text_and_the_full_structure() -> None:
    result = reply(many(2, 5), "items")
    text = result.content[0].text  # type: ignore[union-attr]
    assert "omitted" not in text and " " not in text  # defaults left out, no indentation
    assert json.loads(text)["items"][0] == {"text": "0000xxxxx"}
    assert result.structured_content == {
        "omitted": 0,
        "title": "",
        "items": [{"text": "0000xxxxx"}, {"text": "0001xxxxx"}],
    }


# ── small helpers ────────────────────────────────────────────────────────────────────────────────────────────────────
def test_numbers_as_prometheus_writes_them() -> None:
    assert number("0.123456789") == 0.123457
    assert number("12") == 12.0
    assert [number(x) for x in ("NaN", "+Inf", "-Inf")] == ["NaN", "+Inf", "-Inf"]


def test_times() -> None:
    assert parse_time("2026-12-14T10:00:00Z") == datetime(2026, 12, 14, 10, tzinfo=UTC)
    assert parse_time("2026-12-14T10:00:00") == datetime(2026, 12, 14, 10, tzinfo=UTC)  # no zone: UTC
    with pytest.raises(ToolError, match="ISO 8601"):
        parse_time("yesterday")


def test_clip() -> None:
    assert clip("  short  ", 10) == "short"
    assert clip("x" * 20, 10) == "x" * 9 + "…"


def test_errors_say_why() -> None:
    prometheus = '{"status":"error","errorType":"bad_data","error":"1:5: parse error"}'
    with pytest.raises(ToolError, match="Prometheus answered 400: 1:5: parse error"):
        json_of(Fetched(400, prometheus), "Prometheus")
    kubernetes = '{"kind":"Status","status":"Failure","message":"pods \\"x\\" not found","reason":"NotFound"}'
    with pytest.raises(ToolError, match='Kubernetes answered 404: pods "x" not found'):
        json_of(Fetched(404, kubernetes), "Kubernetes")
    with pytest.raises(ToolError, match="answered 502: <html>bad gateway"):
        json_of(Fetched(502, "<html>bad gateway</html>"), "Loki")
    with pytest.raises(ToolError, match="not JSON"):
        json_of(Fetched(200, "<html>"), "Loki")


def test_a_deadline_is_shared_by_the_requests_of_one_tool() -> None:
    now = [100.0]
    deadline = Deadline(8.0, clock=lambda: now[0])
    assert deadline.left() == 8.0
    now[0] += 5
    assert deadline.left() == 3.0
    now[0] += 3
    with pytest.raises(ToolError, match="no answer within 8 s"):
        deadline.left()


# ── HTTP, against a real server on this machine ─────────────────────────────────────────────────────────────────────
class Handler(BaseHTTPRequestHandler):
    seen: list[tuple[str, str | None]] = []

    def do_GET(self) -> None:  # noqa: N802 (the name http.server calls)
        Handler.seen.append((self.path, self.headers.get("Authorization")))
        if self.path.startswith("/slow"):
            time.sleep(1.5)
        if self.path.startswith("/big"):
            body = b"x" * 2000
        elif self.path.startswith("/bad"):
            self.send_response(400)
            body = b'{"error":"bad query"}'
        else:
            body = b'{"ok":true}'
        if not self.path.startswith("/bad"):
            self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:  # quiet
        pass


@pytest.fixture
def local() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    Handler.seen.clear()
    yield f"http://127.0.0.1:{server.server_address[1]}/"
    server.shutdown()
    server.server_close()


def test_http_answers_with_status_and_text(local: str) -> None:
    tokens = iter(["one", "two"])
    http = UrlHttp(local, "Test", headers=lambda: {"Authorization": f"Bearer {next(tokens)}"})
    assert http.get("/api", {"query": 'up{job="x"}', "n": "1"}) == Fetched(200, '{"ok":true}')
    assert http.get("/bad") == Fetched(400, '{"error":"bad query"}')  # an error status is an answer, not an exception
    assert Handler.seen == [("/api?query=up%7Bjob%3D%22x%22%7D&n=1", "Bearer one"), ("/bad", "Bearer two")]


def test_a_slow_answer_is_a_tool_error(local: str) -> None:
    started = time.monotonic()
    with pytest.raises(ToolError, match="Test did not answer within 0.5 s"):
        UrlHttp(local, "Test").get("/slow", timeout=0.5)
    assert time.monotonic() - started < 1.4


def test_an_unreachable_service_is_a_tool_error() -> None:
    with pytest.raises(ToolError, match="Test is unreachable"):
        UrlHttp("http://127.0.0.1:9", "Test").get("/")  # port 9 (discard): nothing listens


def test_a_huge_answer_is_refused_without_reading_it_all(local: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(common, "BODY_LIMIT", 1000)
    with pytest.raises(ToolError, match="larger than"):
        UrlHttp(local, "Test").get("/big")


# ── recording and replaying ──────────────────────────────────────────────────────────────────────────────────────────
def test_recorded_answers_replay_without_their_headers(local: str, tmp_path: Path) -> None:
    file = tmp_path / "test.jsonl"
    http = UrlHttp(local, "Test", headers=lambda: {"Authorization": "Bearer secret-token"})
    recorder = Recorder(http, file, "test")
    recorder.get("/api", {"query": "up", "time": "1.0"})
    recorder.get("/bad")
    text = file.read_text()
    assert "secret-token" not in text
    exchanges = [Exchange.model_validate_json(line) for line in text.splitlines()]
    assert [(e.path, e.status) for e in exchanges] == [("/api", 200), ("/bad", 400)]

    replay = Replay.from_file(file, volatile=["time"])
    assert replay.get("/api", {"query": "up", "time": "999.0"}) == Fetched(200, '{"ok":true}')  # another "now"
    assert replay.get("/bad").status == 400
    with pytest.raises(ToolError, match="not recorded: GET /api {'query': 'down'"):
        replay.get("/api", {"query": "down", "time": "1.0"})
    assert replay.asked[0] == ("/api", {"query": "up", "time": "999.0"})


def test_an_exchange_is_stamped_when_its_request_was_sent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # a tool reads its clock, then asks; a replay gives it the stamp as its clock: an answer that took a second must
    # not move the window the tool printed (CI run 49971249568: GitHub's "since" 1 s off, the prompt not recorded)
    times = iter(["2026-12-17T04:16:37.900000+00:00", "2026-12-17T04:16:38.400000+00:00"])
    monkeypatch.setattr(common, "utc_now", lambda: datetime.fromisoformat(next(times)))

    class Slow:
        def get(self, path: str, params: Mapping[str, str] | None = None, *, timeout: float = 0) -> Fetched:
            next(times)  # the answer arrives in the next second
            return Fetched(200, "{}")

    file = tmp_path / "github.jsonl"
    Recorder(Slow(), file, "github").get("/commits", {"since": "2026-12-16T04:16:37Z"})
    assert Exchange.model_validate_json(file.read_text()).at == "2026-12-17T04:16:37Z"


def test_a_request_made_again_gets_what_ci_got_the_second_time_and_the_clock_follows() -> None:
    # The gather asks for the pods at 10:00:05; a probe asks the same at 10:01:40, when they had changed (9.5)
    def at(when: str, path: str, text: str) -> Exchange:
        return Exchange(server="k", at=when, path=path, params={"limit": "50"}, status=200, text=text)

    replay = Replay(
        [
            at("2026-12-15T10:00:05Z", "/pods", "2 ready"),
            at("2026-12-15T10:00:06Z", "/events", "killed"),
            at("2026-12-15T10:01:40Z", "/pods", "3 ready"),
        ]
    )
    assert replay.now() == datetime(2026, 12, 15, 10, 0, 5, tzinfo=UTC)  # before anything: the first request's time
    assert replay.get("/pods", {"limit": "50"}).text == "2 ready"
    assert replay.now() == datetime(2026, 12, 15, 10, 0, 6, tzinfo=UTC)  # the next one still to be answered
    assert replay.get("/events", {"limit": "50"}).text == "killed"
    assert replay.now() == datetime(2026, 12, 15, 10, 1, 40, tzinfo=UTC)
    assert replay.get("/pods", {"limit": "50"}).text == "3 ready"  # asked again: the later answer
    assert replay.get("/pods", {"limit": "50"}).text == "3 ready"  # more often than CI asked: the last again
    assert replay.now() == datetime(2026, 12, 15, 10, 1, 40, tzinfo=UTC)  # all answered: the last time
    assert replay.unused() == []


def test_recordings_never_keep_an_email_address(tmp_path: Path) -> None:
    # Both CI recordings' mistakes, kept as a test. Run 1: an address-shaped pattern took "\n+@pytest.fixture" in a
    # diff for an address and broke the JSON. Run 2: replacing only the "email" fields left the address in the
    # commit's signed text. Now: the addresses of the "email" fields, wherever they appear; nothing else.
    address = "First.Last+tag@mail.example.org"
    signed = f"tree 4b82\nauthor First Last <{address.lower()}> 1765000000 +0000\ncommitter GitHub <noreply@github.com>"
    commit = {
        "commit": {
            "author": {"name": "First Last", "email": address},
            "message": f"fix: it\n\nCo-Authored-By: First Last <{address}>",
            "verification": {"verified": True, "payload": signed},
        },
        "files": [{"patch": "+\n+@pytest.fixture\n+def running(): ...  # write to dev@team.example.org"}],
    }
    texts = [json.dumps(commit), "2026-12-14 INFO mail from ops@shop.example.com\n"]
    replay = Replay(
        [Exchange(server="t", at="", path=f"/{i}", params={}, status=200, text=t) for i, t in enumerate(texts)]
    )
    file = tmp_path / "github.jsonl"
    recorder = Recorder(replay, file, "github")
    assert recorder.get("/0").text == texts[0]  # the tool itself gets the answer untouched
    recorder.get("/1")
    first, second = Replay.from_file(file).exchanges
    assert address.lower() not in first.text.lower()
    body = json.loads(first.text)["commit"]
    assert body["author"]["email"] == "someone@example.com"
    assert body["message"].endswith("<someone@example.com>")
    assert "author First Last <someone@example.com> 1765000000" in body["verification"]["payload"]
    assert "<noreply@github.com>" in body["verification"]["payload"]  # not in an "email" field: kept
    assert json.loads(first.text)["files"] == commit["files"]  # the decorator, and an address inside code, left alone
    assert second.text == texts[1]  # not JSON: left alone


def test_jaeger_v3_errors_are_read_from_their_nested_message() -> None:
    v3 = '{"error":{"httpCode":400,"message":"malformed parameter query.startTimeMin"}}'
    with pytest.raises(ToolError, match="Jaeger answered 400: malformed parameter query.startTimeMin"):
        json_of(Fetched(400, v3), "Jaeger")
