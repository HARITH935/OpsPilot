"""The agent's LLM (step 9.4, ADR 0024 decisions 2 and 5): Gemini through Google's own SDK, behind guardrails.

    a reasoning node → Guarded.ask(request, spent) → cache? → kill switch? → budgets? → Gemini → ledger

- `LlmRequest`: one question. A system instruction, the prompt, and the shape the answer must have: a JSON schema
  (structured output: the model can only answer in that shape) or a list of functions it must call one of
  (function calling: the targeted probe picks a tool).
- `Gemini`: the google-genai client. Temperature 0 and a fixed seed, so the same question gets the same answer as
  far as the model allows. Thinking level LOW (thinking tokens count against the budgets). 5 attempts on 429 / 5xx,
  waiting about 5, 10, 20 and 40 s between them (9.7: in the first graded run 5 of 48 calls still failed with 503
  "high demand" after 3 attempts ~7 s apart in all), 60 s per attempt.
- `Guarded`: the guardrails, in this order: a question answered before comes from the cache (no quota spent);
  LLM_KILL_SWITCH=true refuses every call; the look's token budget (9.8: per look, as the steps) and the day's; then
  the model. Every call's tokens go into the ledger, so the day's budget holds across incidents and pod restarts.
- `Ledger`: the cache and the day's tokens. Postgres in the cluster (tables agent_llm_cache, agent_llm_usage), in
  memory for tests and the laptop.

A refusal or a failed call raises `LlmUnavailable` with the reason: the reasoning nodes then escalate instead of
guessing.

The cassette's model half (9.5, ADR 0024 decision 6): in CI `LlmRecorder` appends every answer the agent got to
<recording folder>/gemini.jsonl; in tests `ReplayModel` answers from that file by the question's key and raises
`NotRecorded` (with what changed) for a question CI never asked. Each question is also a Langfuse generation (9.5).
"""

from __future__ import annotations

import difflib
import hashlib
import json
import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal, Protocol

from app.tracing import Tracer

log = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-3.5-flash-lite"  # Harith's choice, 2026-12-15: the most free requests a day (ADR 0024)
LOOK_TOKENS = 200_000  # per look (9.8, ADR 0030; per incident until then): ~25-30 pieces of evidence (≤ 4 KB each)
#                        read ~4 times, ~50-80k tokens; at most 3 looks, so ≤ 600k for an incident
DAILY_TOKENS = 3_000_000  # per day (UTC), all incidents together
MAX_OUTPUT_TOKENS = 4_096  # an answer is a few hypotheses or one tool call: far below this
CALL_TIMEOUT_S = 60  # per attempt; a long prompt can take Gemini 10-30 s
ATTEMPTS = 5  # 9.7: a busy free tier ("503 high demand") gets ~75 s to recover instead of ~7 s
RETRY_FIRST_S, RETRY_MAX_S = 5.0, 60.0  # the SDK's wait doubles from the first (+ up to 1 s jitter): 5, 10, 20, 40 s;
#                                         inside the Kafka loop, whose max.poll.interval.ms is 30 min
SEED = 7  # any fixed number: the same question, the same sampling
RECORD_FILE = "gemini.jsonl"  # the model's answers in a recording folder, beside <server>.jsonl


class LlmUnavailable(Exception):
    """No answer from the model: refused by a guardrail or the call failed. The message says which."""


class LlmRefused(LlmUnavailable):
    """A guardrail said no (kill switch, a token budget): the model wasn't asked."""


@dataclass(frozen=True)
class Function:
    """One tool the model may call (the probe): name, what it does, its arguments as JSON Schema."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class LlmRequest:
    # fix_files, fix_edits: the fix pull request's two questions (10.4, app/fixer.py)
    purpose: Literal["hypotheses", "verify", "probe", "fix_files", "fix_edits"]
    system: str
    prompt: str
    schema: dict[str, Any] | None = None  # the answer as JSON in this shape
    functions: tuple[Function, ...] = ()  # or: exactly one call of one of these
    max_output: int = MAX_OUTPUT_TOKENS  # a fix's edits are longer than a diagnosis (10.4)

    def key(self, model: str) -> str:
        """The cache key: everything that decides the answer. Not `max_output`: it only cuts an answer short, and
        leaving it out keeps the keys of the answers CI recorded before it existed."""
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
        return size // 4 + self.max_output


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
        self, api_key: str, model: str = DEFAULT_MODEL, base_url: str | None = None, attempts: int = ATTEMPTS
    ) -> None:
        from google import genai
        from google.genai import types

        self.name = model
        self._types = types
        options = types.HttpOptions(
            timeout=CALL_TIMEOUT_S * 1000,  # milliseconds
            base_url=base_url,  # None: Google's own; tests point it at a local fake
            retry_options=types.HttpRetryOptions(
                attempts=attempts, initial_delay=RETRY_FIRST_S, max_delay=RETRY_MAX_S, exp_base=2
            ),
        )
        self._client = genai.Client(api_key=api_key, http_options=options)

    def generate(self, request: LlmRequest) -> tuple[dict[str, Any], int]:
        from google.genai import errors

        t = self._types
        config = t.GenerateContentConfig(
            system_instruction=request.system,
            temperature=0,
            seed=SEED,
            max_output_tokens=request.max_output,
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


# ── The cassette: answers recorded in CI, replayed in tests ──────────────────────────────────────────────────────────
class NotRecorded(Exception):
    """A replay was asked something CI never asked. Deliberately not LlmUnavailable: a replay test must fail, not
    escalate quietly."""


class LlmRecorder:
    """Appends each answer (from the model or the cache) as one JSON line: the question's key, purpose and prompt (for
    a readable difference when a replay fails), the answer and its tokens. Never the key to Gemini: it is in no
    request."""

    def __init__(self, file: Path, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.file = file
        self._clock = clock
        self._lock = threading.Lock()

    def record(self, request: LlmRequest, model: str, answer: LlmAnswer) -> None:
        line = {
            "at": self._clock().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "purpose": request.purpose,
            "model": model,
            "key": request.key(model),
            "cached": answer.cached,
            "tokens": answer.tokens,
            "answer": answer.data,
            "prompt": request.prompt,
        }
        with self._lock:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            with self.file.open("a", encoding="utf-8") as out:
                out.write(json.dumps(line, ensure_ascii=False) + "\n")


class ReplayModel:
    """A Model that answers from a recorded gemini.jsonl. The key covers the system instruction, the prompt, the
    schema and the tools: any change to what would be sent is a question not recorded."""

    def __init__(self, lines: list[dict[str, Any]]) -> None:
        self.lines = lines
        self.name = str(lines[0]["model"]) if lines else DEFAULT_MODEL
        self._by_key: dict[str, dict[str, Any]] = {}
        for line in lines:
            self._by_key.setdefault(str(line["key"]), line)
        self.asked: list[LlmRequest] = []

    @classmethod
    def from_file(cls, file: Path) -> ReplayModel:
        text = file.read_text(encoding="utf-8")
        return cls([json.loads(line) for line in text.splitlines() if line.strip()])

    def generate(self, request: LlmRequest) -> tuple[dict[str, Any], int]:
        self.asked.append(request)
        line = self._by_key.get(request.key(self.name))
        if line is None:
            raise NotRecorded(self._why(request))
        return dict(line["answer"]), int(line["tokens"])

    def unused(self) -> list[dict[str, Any]]:
        """Recorded answers no question asked for: CI asked something this run didn't."""
        asked = {r.key(self.name) for r in self.asked}
        return [line for line in self.lines if line["key"] not in asked]

    def _why(self, request: LlmRequest) -> str:
        n = sum(1 for r in self.asked if r.purpose == request.purpose)  # this is the n-th question of its purpose
        same = [line for line in self.lines if line["purpose"] == request.purpose]
        head = f"not recorded: {request.purpose} question {n} (the recording has {len(same)})"
        if n > len(same):
            return head
        recorded = str(same[n - 1]["prompt"])
        if recorded == request.prompt:
            return f"{head}; the prompt is the same, so the system instruction, the schema or the tools changed"
        diff = difflib.unified_diff(
            recorded.splitlines(), request.prompt.splitlines(), "recorded", "asked now", n=0, lineterm=""
        )
        return head + "; the prompt differs:\n" + "\n".join(list(diff)[:30])


# ── The guardrails ───────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class LlmCounters:
    calls: int = 0  # answered by the model
    tokens: int = 0
    cache_hits: int = 0
    refused: dict[str, int] = field(default_factory=lambda: dict.fromkeys(("kill_switch", "look", "daily"), 0))
    failed: int = 0  # the model was asked but gave no usable answer


class Guarded:
    def __init__(
        self,
        model: Model,
        ledger: Ledger,
        kill_switch: bool = False,
        look_tokens: int = LOOK_TOKENS,
        daily_tokens: int = DAILY_TOKENS,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        tracer: Tracer | None = None,
        recorder: LlmRecorder | None = None,
    ) -> None:
        self.model = model
        self.ledger = ledger
        self.kill_switch = kill_switch
        self.look_tokens = look_tokens
        self.daily_tokens = daily_tokens
        self._clock = clock
        self.tracer = tracer or Tracer()  # Langfuse, or nothing (9.5)
        self.recorder = recorder  # CI: the cassette's model half (9.5)
        self.counters = LlmCounters()
        self._lock = threading.Lock()

    def ask(self, request: LlmRequest, spent: int) -> LlmAnswer:
        """`spent`: what this look has used so far (reasoning.look_tokens). One Langfuse generation per
        question: the prompt in, the answer out, its tokens; a refusal a WARNING, a failure an ERROR, each with why."""
        with self.tracer.observe(
            f"llm {request.purpose}",
            "generation",
            model=self.model.name,
            model_parameters={"temperature": 0, "seed": SEED, "thinking": "low"},
            input=[{"role": "system", "content": request.system}, {"role": "user", "content": request.prompt}],
        ) as generation:
            try:
                answer = self._ask(request, spent)
            except LlmUnavailable as e:
                level = "WARNING" if isinstance(e, LlmRefused) else "ERROR"
                generation.update(level=level, status_message=str(e)[:500])
                raise
            generation.update(
                output=answer.data,
                usage_details={"total": answer.tokens},
                metadata={"purpose": request.purpose, "cached": answer.cached},
            )
        if self.recorder is not None:
            self.recorder.record(request, self.model.name, answer)
        return answer

    def _ask(self, request: LlmRequest, spent: int) -> LlmAnswer:
        key = request.key(self.model.name)
        hit = self.ledger.cached(key)
        if hit is not None:  # asked before: no quota, and even with the switch off (nothing goes to the model)
            self._count(cache_hits=1)
            return LlmAnswer(hit, 0, cached=True)
        if self.kill_switch:
            self._refuse("kill_switch")
            raise LlmRefused("the LLM is switched off (LLM_KILL_SWITCH=true)")
        need = request.estimate()
        if spent + need > self.look_tokens:
            self._refuse("look")
            raise LlmRefused(f"the look's token budget: {spent} used + ~{need} > {self.look_tokens}")
        day = self._clock().astimezone(UTC).date()
        today = self.ledger.spent(day)
        if today + need > self.daily_tokens:
            self._refuse("daily")
            raise LlmRefused(f"the day's token budget: {today} used + ~{need} > {self.daily_tokens}")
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


def llm_from_env(env: Mapping[str, str], ledger: Ledger, tracer: Tracer | None = None) -> Guarded | None:
    """The guarded model if the pod has a key (GEMINI_API_KEY), else None: the investigation then stops at the
    evidence, as in 9.3. GEMINI_MODEL, LLM_KILL_SWITCH, LLM_LOOK_TOKENS, LLM_DAILY_TOKENS as in the chart.
    MCP_RECORD_DIR (CI): the answers are recorded there too, as gemini.jsonl beside the tools' recordings."""
    key = env.get("GEMINI_API_KEY", "").strip()
    if not key:
        return None
    record = env.get("MCP_RECORD_DIR", "").strip()
    return Guarded(
        Gemini(key, env.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL),
        ledger,
        kill_switch=env.get("LLM_KILL_SWITCH", "").strip().lower() == "true",
        look_tokens=int(env.get("LLM_LOOK_TOKENS") or LOOK_TOKENS),
        daily_tokens=int(env.get("LLM_DAILY_TOKENS") or DAILY_TOKENS),
        tracer=tracer,
        recorder=LlmRecorder(Path(record) / RECORD_FILE) if record else None,
    )
