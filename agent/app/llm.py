"""The agent's LLM (step 9.4, ADR 0024 decisions 2 and 5): Gemini through Google's own SDK, behind guardrails.

    a reasoning node → Guarded.ask(request, spent) → cache? → kill switch? → budgets? → Gemini → ledger

- `LlmRequest`: one question. A system instruction, the prompt, and the shape the answer must have: a JSON schema
  (structured output: the model can only answer in that shape) or a list of functions it must call one of
  (function calling: the targeted probe picks a tool).
- `Gemini`: the google-genai client. Temperature 0 and a fixed seed, so the same question gets the same answer as
  far as the model allows. Thinking level LOW (thinking tokens count against the budgets). 3 attempts on 429 / 5xx
  with backoff, 60 s per attempt.
- `Guarded`: the guardrails, in this order: a question answered before comes from the cache (no quota spent);
  LLM_KILL_SWITCH=true refuses every call; the incident's token budget and the day's; then the model. Every call's
  tokens go into the ledger, so the day's budget holds across incidents and pod restarts.
- `Ledger`: the cache and the day's tokens. Postgres in the cluster (tables agent_llm_cache, agent_llm_usage), in
  memory for tests and the laptop.

A refusal or a failed call raises `LlmUnavailable` with the reason: the reasoning nodes then escalate instead of
guessing.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Literal, Protocol

log = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-3.5-flash-lite"  # Harith's choice, 2026-12-15: the most free requests a day (ADR 0024)
INCIDENT_TOKENS = 200_000  # per incident: ~25 pieces of evidence (≤ 4 KB each) read 2-8 times
DAILY_TOKENS = 3_000_000  # per day (UTC), all incidents together
MAX_OUTPUT_TOKENS = 4_096  # an answer is a few hypotheses or one tool call: far below this
CALL_TIMEOUT_S = 60  # per attempt; a long prompt can take Gemini 10-30 s
SEED = 7  # any fixed number: the same question, the same sampling


class LlmUnavailable(Exception):
    """No answer from the model: refused by a guardrail or the call failed. The message says which."""


@dataclass(frozen=True)
class Function:
    """One tool the model may call (the probe): name, what it does, its arguments as JSON Schema."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class LlmRequest:
    purpose: Literal["hypotheses", "verify", "probe"]
    system: str
    prompt: str
    schema: dict[str, Any] | None = None  # the answer as JSON in this shape
    functions: tuple[Function, ...] = ()  # or: exactly one call of one of these

    def key(self, model: str) -> str:
        """The cache key: everything that decides the answer."""
        whole = {
            "model": model,
            "system": self.system,
            "prompt": self.prompt,
            "schema": self.schema,
            "functions": [(f.name, f.description, f.parameters) for f in self.functions],
        }
        return hashlib.sha256(json.dumps(whole, sort_keys=True).encode()).hexdigest()

    def estimate(self) -> int:
        """Tokens it may cost, before asking: ~4 characters a token, plus the longest answer."""
        size = len(self.system) + len(self.prompt) + len(json.dumps(self.schema or {}))
        size += sum(len(f.description) + len(json.dumps(f.parameters)) for f in self.functions)
        return size // 4 + MAX_OUTPUT_TOKENS


@dataclass(frozen=True)
class LlmAnswer:
    data: dict[str, Any]  # the JSON answer, or {"name": ..., "args": {...}} for a function call
    tokens: int  # spent by this call (0 when it came from the cache)
    cached: bool = False


class Model(Protocol):
    name: str

    def generate(self, request: LlmRequest) -> tuple[dict[str, Any], int]:
        """The answer and the tokens it cost; LlmUnavailable if there is none."""
        ...


# ── Gemini ───────────────────────────────────────────────────────────────────────────────────────────────────────────
class Gemini:
    def __init__(
        self, api_key: str, model: str = DEFAULT_MODEL, base_url: str | None = None, attempts: int = 3
    ) -> None:
        from google import genai
        from google.genai import types

        self.name = model
        self._types = types
        options = types.HttpOptions(
            timeout=CALL_TIMEOUT_S * 1000,  # milliseconds
            base_url=base_url,  # None: Google's own; tests point it at a local fake
            retry_options=types.HttpRetryOptions(attempts=attempts, initial_delay=2.0, max_delay=30.0),
        )
        self._client = genai.Client(api_key=api_key, http_options=options)

    def generate(self, request: LlmRequest) -> tuple[dict[str, Any], int]:
        from google.genai import errors

        t = self._types
        config = t.GenerateContentConfig(
            system_instruction=request.system,
            temperature=0,
            seed=SEED,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            thinking_config=t.ThinkingConfig(thinking_level=t.ThinkingLevel.LOW),
            # The SDK would run Python functions it is given; we never give it any, and run the probe's call ourselves
            automatic_function_calling=t.AutomaticFunctionCallingConfig(disable=True),
        )
        if request.functions:
            config.tools = [
                t.Tool(
                    function_declarations=[
                        t.FunctionDeclaration(
                            name=f.name, description=f.description, parameters_json_schema=f.parameters
                        )
                        for f in request.functions
                    ]
                )
            ]
            # ANY: it must call one of them (and the call comes back to us to run)
            config.tool_config = t.ToolConfig(function_calling_config=t.FunctionCallingConfig(mode="ANY"))
        else:
            config.response_mime_type = "application/json"
            config.response_json_schema = request.schema
        try:
            response = self._client.models.generate_content(model=self.name, contents=request.prompt, config=config)
        except errors.APIError as e:
            raise LlmUnavailable(f"Gemini answered {e.code}: {str(e.message or e)[:200]}") from e
        except Exception as e:  # noqa: BLE001 (a timeout, no network: the investigation escalates and says why)
            raise LlmUnavailable(f"no answer from Gemini: {type(e).__name__}: {str(e)[:200]}") from e
        usage = response.usage_metadata
        tokens = int((usage.total_token_count if usage else None) or 0)
        if request.functions:
            calls = response.function_calls or []
            if not calls:
                raise LlmUnavailable(f"Gemini called no tool ({_finish(response)})")
            return {"name": calls[0].name, "args": dict(calls[0].args or {})}, tokens
        try:
            data = json.loads(response.text or "")
        except json.JSONDecodeError as e:
            raise LlmUnavailable(f"Gemini's answer is not JSON ({_finish(response)})") from e
        if not isinstance(data, dict):
            raise LlmUnavailable("Gemini's answer is not a JSON object")
        return data, tokens


def _finish(response: Any) -> str:
    candidates = getattr(response, "candidates", None) or []
    reason = getattr(candidates[0], "finish_reason", None) if candidates else None
    return f"finish reason {reason}" if reason else "no candidate"


# ── The ledger: cache + the day's tokens ─────────────────────────────────────────────────────────────────────────────
class Ledger(Protocol):
    def setup(self) -> None: ...
    def cached(self, key: str) -> dict[str, Any] | None: ...
    def remember(self, key: str, model: str, purpose: str, data: dict[str, Any], tokens: int) -> None: ...
    def spent(self, day: date) -> int: ...
    def add(self, day: date, tokens: int) -> None: ...


LEDGER_SCHEMA = (  # one statement per string (app/store.py says why)
    """CREATE TABLE IF NOT EXISTS agent_llm_cache (
        key        text PRIMARY KEY,
        model      text NOT NULL,
        purpose    text NOT NULL,
        answer     jsonb NOT NULL,
        tokens     integer NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now()
    )""",
    """CREATE TABLE IF NOT EXISTS agent_llm_usage (
        day    date PRIMARY KEY,
        tokens bigint NOT NULL,
        calls  integer NOT NULL
    )""",
)


class PostgresLedger:
    def __init__(self, pool: object) -> None:
        self._pool = pool  # the agent's one connection pool (app/pool.py)

    def setup(self) -> None:
        with self._pool.connection() as conn:  # type: ignore[attr-defined]
            for statement in LEDGER_SCHEMA:
                conn.execute(statement)

    def cached(self, key: str) -> dict[str, Any] | None:
        with self._pool.connection() as conn:  # type: ignore[attr-defined]
            row = conn.execute("SELECT answer FROM agent_llm_cache WHERE key = %s", (key,)).fetchone()
        if row is None:
            return None
        answer = row["answer"] if isinstance(row, dict) else row[0]
        return dict(answer)

    def remember(self, key: str, model: str, purpose: str, data: dict[str, Any], tokens: int) -> None:
        from psycopg.types.json import Jsonb

        with self._pool.connection() as conn:  # type: ignore[attr-defined]
            conn.execute(
                """INSERT INTO agent_llm_cache (key, model, purpose, answer, tokens) VALUES (%s, %s, %s, %s, %s)
                   ON CONFLICT (key) DO NOTHING""",
                (key, model, purpose, Jsonb(data), tokens),
            )

    def spent(self, day: date) -> int:
        with self._pool.connection() as conn:  # type: ignore[attr-defined]
            row = conn.execute("SELECT tokens FROM agent_llm_usage WHERE day = %s", (day,)).fetchone()
        if row is None:
            return 0
        return int(row["tokens"] if isinstance(row, dict) else row[0])

    def add(self, day: date, tokens: int) -> None:
        with self._pool.connection() as conn:  # type: ignore[attr-defined]
            conn.execute(
                """INSERT INTO agent_llm_usage (day, tokens, calls) VALUES (%s, %s, 1)
                   ON CONFLICT (day) DO UPDATE SET tokens = agent_llm_usage.tokens + EXCLUDED.tokens,
                                                   calls = agent_llm_usage.calls + 1""",
                (day, tokens),
            )


@dataclass
class MemoryLedger:
    answers: dict[str, dict[str, Any]] = field(default_factory=dict)
    days: dict[date, int] = field(default_factory=dict)

    def setup(self) -> None:
        pass

    def cached(self, key: str) -> dict[str, Any] | None:
        return self.answers.get(key)

    def remember(self, key: str, model: str, purpose: str, data: dict[str, Any], tokens: int) -> None:
        self.answers.setdefault(key, data)

    def spent(self, day: date) -> int:
        return self.days.get(day, 0)

    def add(self, day: date, tokens: int) -> None:
        self.days[day] = self.days.get(day, 0) + tokens


# ── The guardrails ───────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class LlmCounters:
    calls: int = 0  # answered by the model
    tokens: int = 0
    cache_hits: int = 0
    refused: dict[str, int] = field(default_factory=lambda: dict.fromkeys(("kill_switch", "incident", "daily"), 0))
    failed: int = 0  # the model was asked but gave no usable answer


class Guarded:
    def __init__(
        self,
        model: Model,
        ledger: Ledger,
        kill_switch: bool = False,
        incident_tokens: int = INCIDENT_TOKENS,
        daily_tokens: int = DAILY_TOKENS,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.model = model
        self.ledger = ledger
        self.kill_switch = kill_switch
        self.incident_tokens = incident_tokens
        self.daily_tokens = daily_tokens
        self._clock = clock
        self.counters = LlmCounters()
        self._lock = threading.Lock()

    def ask(self, request: LlmRequest, spent: int) -> LlmAnswer:
        """`spent`: what this incident has used so far (IncidentState.token_usage)."""
        key = request.key(self.model.name)
        hit = self.ledger.cached(key)
        if hit is not None:  # asked before: no quota, and even with the switch off (nothing goes to the model)
            self._count(cache_hits=1)
            return LlmAnswer(hit, 0, cached=True)
        if self.kill_switch:
            self._refuse("kill_switch")
            raise LlmUnavailable("the LLM is switched off (LLM_KILL_SWITCH=true)")
        need = request.estimate()
        if spent + need > self.incident_tokens:
            self._refuse("incident")
            raise LlmUnavailable(f"the incident's token budget: {spent} used + ~{need} > {self.incident_tokens}")
        day = self._clock().astimezone(UTC).date()
        today = self.ledger.spent(day)
        if today + need > self.daily_tokens:
            self._refuse("daily")
            raise LlmUnavailable(f"the day's token budget: {today} used + ~{need} > {self.daily_tokens}")
        try:
            data, tokens = self.model.generate(request)
        except LlmUnavailable:
            self._count(failed=1)
            raise
        self.ledger.add(day, tokens)
        self.ledger.remember(key, self.model.name, request.purpose, data, tokens)
        self._count(calls=1, tokens=tokens)
        log.info("%s: %s answered, %d tokens", request.purpose, self.model.name, tokens)
        return LlmAnswer(data, tokens)

    def _count(self, calls: int = 0, tokens: int = 0, cache_hits: int = 0, failed: int = 0) -> None:
        with self._lock:
            self.counters.calls += calls
            self.counters.tokens += tokens
            self.counters.cache_hits += cache_hits
            self.counters.failed += failed

    def _refuse(self, why: str) -> None:
        with self._lock:
            self.counters.refused[why] += 1


def llm_from_env(env: Mapping[str, str], ledger: Ledger) -> Guarded | None:
    """The guarded model if the pod has a key (GEMINI_API_KEY), else None: the investigation then stops at the
    evidence, as in 9.3. GEMINI_MODEL, LLM_KILL_SWITCH, LLM_INCIDENT_TOKENS, LLM_DAILY_TOKENS as in the chart."""
    key = env.get("GEMINI_API_KEY", "").strip()
    if not key:
        return None
    return Guarded(
        Gemini(key, env.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL),
        ledger,
        kill_switch=env.get("LLM_KILL_SWITCH", "").strip().lower() == "true",
        incident_tokens=int(env.get("LLM_INCIDENT_TOKENS") or INCIDENT_TOKENS),
        daily_tokens=int(env.get("LLM_DAILY_TOKENS") or DAILY_TOKENS),
    )
