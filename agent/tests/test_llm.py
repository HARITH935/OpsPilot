"""The LLM's guardrails (app/llm.py, step 9.4) and the real google-genai SDK against a local fake Gemini: what the
request looks like on the wire and how each kind of answer is read. No network, no quota."""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterator
from datetime import UTC, date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from app.llm import (
    Function,
    Gemini,
    Guarded,
    Ledger,
    LlmRequest,
    LlmUnavailable,
    MemoryLedger,
    PostgresLedger,
    llm_from_env,
)

NOW = datetime(2026, 12, 15, 9, 0, tzinfo=UTC)
SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}
QUESTION = LlmRequest("hypotheses", "be brief", "why is order-service failing?", schema=SCHEMA)


# ── A fake Gemini: records each request, answers what the test queued ───────────────────────────────────────────────
class FakeGemini:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.answers: list[tuple[int, dict[str, Any]]] = []
        handler = self._handler()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 (http.server's name)
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
                status, answer = fake.answers.pop(0)
                data = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_: object) -> None:
                pass

        return Handler


@pytest.fixture
def fake() -> Iterator[FakeGemini]:
    f = FakeGemini()
    yield f
    f.server.shutdown()


def either(fields: dict[str, Any], camel: str) -> Any:
    """The SDK writes some nested fields in snake_case; Google's API reads both spellings."""
    snake = "".join(f"_{c.lower()}" if c.isupper() else c for c in camel)
    return fields[camel] if camel in fields else fields[snake]


def text_answer(text: str, tokens: int = 321) -> dict[str, Any]:
    return {
        "candidates": [{"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": "STOP"}],
        "usageMetadata": {"promptTokenCount": tokens - 21, "candidatesTokenCount": 21, "totalTokenCount": tokens},
    }


def test_a_structured_question_on_the_wire_and_its_answer(fake: FakeGemini) -> None:
    fake.answers.append((200, text_answer('{"answer": "a bad release"}')))
    gemini = Gemini("test-key", "gemini-test", base_url=fake.url)

    data, tokens = gemini.generate(QUESTION)

    assert data == {"answer": "a bad release"} and tokens == 321
    sent = fake.requests[0]
    assert sent["path"].endswith("/models/gemini-test:generateContent")
    assert sent["headers"]["x-goog-api-key"] == "test-key" and "test-key" not in sent["path"]  # never in the URL
    body = sent["body"]
    assert body["systemInstruction"]["parts"][0]["text"] == "be brief"
    assert body["contents"][0]["parts"][0]["text"] == "why is order-service failing?"
    config = body["generationConfig"]
    assert config["temperature"] == 0 and config["seed"] == 7  # the same question, the same answer
    assert config["responseMimeType"] == "application/json" and config["responseJsonSchema"] == SCHEMA
    assert either(config["thinkingConfig"], "thinkingLevel") == "LOW"
    assert "tools" not in body


def test_a_function_question_must_call_one_and_we_run_it_ourselves(fake: FakeGemini) -> None:
    call = {"functionCall": {"name": "kubernetes__get_pods", "args": {"app": "order-service"}}}
    fake.answers.append((200, {"candidates": [{"content": {"role": "model", "parts": [call]}}]}))
    tools = (
        Function("kubernetes__get_pods", "every pod", {"type": "object", "properties": {"app": {"type": "string"}}}),
    )

    data, tokens = Gemini("k", "gemini-test", base_url=fake.url).generate(
        LlmRequest("probe", "s", "pick one", functions=tools)
    )

    assert data == {"name": "kubernetes__get_pods", "args": {"app": "order-service"}} and tokens == 0
    body = fake.requests[0]["body"]
    declared = body["tools"][0]["functionDeclarations"][0]
    assert declared["name"] == "kubernetes__get_pods" and either(declared, "parametersJsonSchema")["type"] == "object"
    assert body["toolConfig"]["functionCallingConfig"]["mode"] == "ANY"
    assert "responseJsonSchema" not in body.get("generationConfig", {})


@pytest.mark.parametrize(
    ("status", "answer", "says"),
    [
        (429, {"error": {"code": 429, "message": "Quota exceeded", "status": "RESOURCE_EXHAUSTED"}}, "429"),
        (200, text_answer("not json at all"), "not JSON"),
        (200, {"candidates": [{"content": {"parts": []}, "finishReason": "SAFETY"}]}, "not JSON"),
    ],
)
def test_no_usable_answer_says_why(fake: FakeGemini, status: int, answer: dict[str, Any], says: str) -> None:
    fake.answers.append((status, answer))
    with pytest.raises(LlmUnavailable, match=says):
        Gemini("k", "gemini-test", base_url=fake.url, attempts=1).generate(QUESTION)


# ── The guardrails ───────────────────────────────────────────────────────────────────────────────────────────────────
class CountingModel:
    name = "counting"

    def __init__(self, fail: bool = False) -> None:
        self.asked: list[LlmRequest] = []
        self._fail = fail

    def generate(self, request: LlmRequest) -> tuple[dict[str, Any], int]:
        self.asked.append(request)
        if self._fail:
            raise LlmUnavailable("Gemini answered 503: overloaded")
        return {"answer": f"answer {len(self.asked)}"}, 1_000


def guarded(model: CountingModel, ledger: Ledger | None = None, **limits: Any) -> Guarded:
    return Guarded(model, ledger or MemoryLedger(), clock=lambda: NOW, **limits)


def test_the_same_question_twice_costs_once() -> None:
    model, ledger = CountingModel(), MemoryLedger()
    llm = guarded(model, ledger)

    first, again = llm.ask(QUESTION, spent=0), llm.ask(QUESTION, spent=1_000)

    assert len(model.asked) == 1 and first.data == again.data
    assert (first.tokens, first.cached) == (1_000, False) and (again.tokens, again.cached) == (0, True)
    assert ledger.spent(NOW.date()) == 1_000
    assert (llm.counters.calls, llm.counters.cache_hits, llm.counters.tokens) == (1, 1, 1_000)
    other = LlmRequest("hypotheses", "be brief", "why is payment-service failing?", schema=SCHEMA)
    llm.ask(other, spent=0)
    assert len(model.asked) == 2  # another question is asked


def test_the_kill_switch_refuses_before_the_model_is_asked() -> None:
    model = CountingModel()
    llm = guarded(model, kill_switch=True)
    with pytest.raises(LlmUnavailable, match="LLM_KILL_SWITCH"):
        llm.ask(QUESTION, spent=0)
    assert model.asked == [] and llm.counters.refused["kill_switch"] == 1


def test_the_incident_budget_and_the_days_budget() -> None:
    model, ledger = CountingModel(), MemoryLedger()
    need = QUESTION.estimate()
    with pytest.raises(LlmUnavailable, match="incident's token budget"):
        guarded(model, ledger, incident_tokens=10_000).ask(QUESTION, spent=10_000 - need + 1)
    ledger.add(NOW.date(), 50_000 - need + 1)  # earlier incidents today
    llm = guarded(model, ledger, daily_tokens=50_000)
    with pytest.raises(LlmUnavailable, match="day's token budget"):
        llm.ask(QUESTION, spent=0)
    assert model.asked == [] and llm.counters.refused["daily"] == 1
    guarded(model, MemoryLedger(), daily_tokens=50_000).ask(QUESTION, spent=0)  # a new day (an empty ledger): asked
    assert len(model.asked) == 1


def test_a_failed_call_is_counted_and_nothing_is_cached() -> None:
    model, ledger = CountingModel(fail=True), MemoryLedger()
    llm = guarded(model, ledger)
    for _ in range(2):
        with pytest.raises(LlmUnavailable, match="503"):
            llm.ask(QUESTION, spent=0)
    assert len(model.asked) == 2 and llm.counters.failed == 2 and ledger.answers == {}


def test_settings_from_the_environment() -> None:
    assert llm_from_env({}, MemoryLedger()) is None
    assert llm_from_env({"GEMINI_API_KEY": "  \n"}, MemoryLedger()) is None
    llm = llm_from_env(
        {"GEMINI_API_KEY": "k\n", "LLM_KILL_SWITCH": "TRUE", "LLM_INCIDENT_TOKENS": "5000"}, MemoryLedger()
    )
    assert llm is not None and llm.model.name == "gemini-3.5-flash-lite"
    assert llm.kill_switch and llm.incident_tokens == 5_000 and llm.daily_tokens == 3_000_000


# ── The ledger in Postgres (CI) and in memory ────────────────────────────────────────────────────────────────────────
@pytest.fixture(params=["memory", pytest.param("postgres", marks=pytest.mark.postgres)])
def ledger(request: pytest.FixtureRequest) -> Iterator[Ledger]:
    if request.param == "memory":
        yield MemoryLedger()
        return
    if os.environ.get("AGENT_TEST_POSTGRES") != "1":
        pytest.skip("no test database (set AGENT_TEST_POSTGRES=1 and PG*)")
    from app.pool import open_pool

    pool = open_pool(max_size=2)
    with pool.connection() as conn:  # type: ignore[attr-defined]
        conn.execute("DROP TABLE IF EXISTS agent_llm_cache, agent_llm_usage")
    store = PostgresLedger(pool)
    store.setup()
    store.setup()  # every pod start runs it
    yield store
    pool.close()  # type: ignore[attr-defined]


def test_the_ledger_keeps_answers_and_adds_up_each_day(ledger: Ledger) -> None:
    assert ledger.cached("k1") is None and ledger.spent(date(2026, 12, 15)) == 0
    ledger.remember("k1", "m", "verify", {"reviews": [{"id": "h1", "confidence": 0.8}]}, 900)
    ledger.remember("k1", "m", "verify", {"reviews": []}, 900)  # the first answer stays
    assert ledger.cached("k1") == {"reviews": [{"id": "h1", "confidence": 0.8}]}
    ledger.add(date(2026, 12, 15), 900)
    ledger.add(date(2026, 12, 15), 100)
    ledger.add(date(2026, 12, 16), 7)
    assert (ledger.spent(date(2026, 12, 15)), ledger.spent(date(2026, 12, 16))) == (1_000, 7)
