"""What the five tool servers share (step 9.2, ADR 0024): one way to speak HTTP, with a time limit, a size limit and
errors the agent can read; every answer cut to 4 KB; and recording / replaying real answers for the tests.

Each server is read-only: it only ever sends GET requests.
"""

from __future__ import annotations

import json
import logging
import math
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol, TypeVar

from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel, ConfigDict, Field

__all__ = ["ToolError"]  # re-exported: the servers raise it for anything the agent should read

ANSWER_LIMIT = 4096  # bytes of text per tool answer (B5.2: "tool output truncated to 4 KB")
CALL_TIMEOUT_S = 10.0  # the agent stops waiting for a tool after this (B5.2: "10 s tool timeout")
TOOL_DEADLINE_S = 8.0  # a tool's own limit for its HTTP requests: its "timed out" arrives before the agent gives up
BODY_LIMIT = 4 * 1024 * 1024  # never read more than this of one HTTP answer into memory

log = logging.getLogger("mcp_servers")

# ── Arguments ────────────────────────────────────────────────────────────────────────────────────────────────────────
# Names go into URLs and queries (LogQL, label selectors), so they are checked before use: no quotes, braces or
# slashes can sneak a different query in. The pattern also tells the model what a valid name looks like.
Name = Annotated[str, Field(pattern=r"^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$", max_length=253)]
When = Annotated[str, Field(description="ISO 8601 time, e.g. 2026-12-14T10:00:00Z")]


def parse_time(text: str) -> datetime:
    """An ISO 8601 time as given by the agent; without a zone it is taken as UTC."""
    try:
        value = datetime.fromisoformat(text)
    except ValueError:
        raise ToolError(f"{text!r} is not an ISO 8601 time such as 2026-12-14T10:00:00Z") from None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def iso(value: datetime) -> str:
    """2026-12-14T10:03:15Z: UTC, whole seconds; short, and sorts as text."""
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_now() -> datetime:
    return datetime.now(UTC)


def clip(text: str, limit: int) -> str:
    """At most `limit` characters; a cut text ends in "…" so nobody mistakes it for the whole."""
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


# ── The lab's own switches, hidden from the agent (step 9.6, ADR 0027) ───────────────────────────────────────────────
# The chaos lab turns its faults on with names that say so: CHAOS_* environment variables, the "CHAOS: …" warning a
# service logs when one is on, Flyway's "chaos missing index" migration, order-service's InjectedFaultException
# ("Injected fault (CHAOS_ORDER_ERROR_RATE=0.3)"). They are the scenario's answer key, not a symptom: a real incident
# carries no such label, and an agent that read it would be graded on lookup, not diagnosis (Harith's choice,
# 2026-12-16). The same rule as the runbooks (7.6a). So the servers hide them before an answer leaves: a line in which
# the lab speaks (a log line, a changed setting) is left out; a lab name inside a real symptom (an error log's
# exception, a failed span, a metric label) becomes HIDDEN. The symptoms stay: the 500s, the restarts, the slow
# queries, the new revision. Real settings (DB_URL, the pool size, PAYMENT_FAILURE_RATE) are not the lab's: they stay.
LAB = re.compile(r"chaos|injected.?fault", re.IGNORECASE)
HIDDEN = "[hidden]"


def is_lab(text: str | None) -> bool:
    """Does this text name the lab's switches?"""
    return bool(text) and LAB.search(text or "") is not None


def unlabelled(text: str | None) -> str | None:
    """The text, or HIDDEN if it names the lab's switches (all of it: the rest would say what was switched on)."""
    return HIDDEN if is_lab(text) else text


# ── Answers ──────────────────────────────────────────────────────────────────────────────────────────────────────────
class Answer(BaseModel):
    """Every tool answer. `omitted` counts the items left out so the answer stays within 4 KB."""

    model_config = ConfigDict(frozen=True)

    omitted: int = 0


A = TypeVar("A", bound=Answer)


def text_of(answer: Answer) -> str:
    """The answer as a model reads it: compact JSON without the fields that have their default value (no
    "omitted": 0, no empty lists, no nulls)."""
    return answer.model_dump_json(exclude_defaults=True)


def _fits(answer: Answer) -> bool:
    return len(text_of(answer).encode()) <= ANSWER_LIMIT


def fit(answer: A, items: str | None = None, *, drop: Literal["end", "start"] = "end") -> A:
    """The answer, shortened until its JSON is at most 4 KB: items are dropped from one end of the list field `items`
    (each tool lists the most useful first, or for logs the newest last) and counted in `omitted`."""
    if _fits(answer):
        return answer
    if items is None:
        raise ToolError("the answer is larger than 4 KB")  # a tool bug: every tool caps its free text
    whole: list[Any] = list(getattr(answer, items))

    def keep(count: int) -> A:
        kept = whole[:count] if drop == "end" else whole[len(whole) - count :]
        return answer.model_copy(update={items: kept, "omitted": answer.omitted + len(whole) - count})

    low, high = 0, len(whole)  # binary search for the most items that still fit
    while low < high:
        middle = (low + high + 1) // 2
        if _fits(keep(middle)):
            low = middle
        else:
            high = middle - 1
    shortened = keep(low)
    if not _fits(shortened):
        raise ToolError("the answer is larger than 4 KB even without its items")
    return shortened


def reply(answer: A, items: str | None = None, *, drop: Literal["end", "start"] = "end") -> CallToolResult:
    """What a tool returns: compact JSON as the text (what a model reads, at most 4 KB) and the same data structured
    (what code reads, step 9.3)."""
    answer = fit(answer, items, drop=drop)
    return CallToolResult(
        content=[TextContent(type="text", text=text_of(answer))],
        structured_content=answer.model_dump(mode="json"),
    )


# ── Numbers as Prometheus (and Loki) write them ──────────────────────────────────────────────────────────────────────
# A finite number, or the text "NaN" / "+Inf" / "-Inf": JSON has no such numbers, and "+Inf" means something (e.g.
# a latency beyond the histogram's largest bucket), so it is kept rather than turned into null.
Number = float | str


def number(raw: str) -> Number:
    value = float(raw)
    return float(f"{value:.6g}") if math.isfinite(value) else raw  # 6 significant digits: enough, and shorter


# ── HTTP ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Fetched:
    """One HTTP answer: its status and its text (any status; json_of() decides what an error is)."""

    status: int
    text: str


class Http(Protocol):
    """GET on one service (Prometheus, Loki, ...). Real: UrlHttp. In tests: Replay, answering from recordings."""

    def get(
        self, path: str, params: Mapping[str, str] | None = None, *, timeout: float = TOOL_DEADLINE_S
    ) -> Fetched: ...


class UrlHttp:
    """The real thing, on Python's own urllib, as the detector and the chaos runner do (no HTTP library to add)."""

    def __init__(
        self,
        base_url: str,
        source: str,
        *,
        headers: Callable[[], Mapping[str, str]] | None = None,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self.source = source  # "Prometheus", "Loki", ...: how errors name it
        self._headers = headers  # called per request: Kubernetes' token file is renewed while the pod runs
        self._ssl = ssl_context

    def get(self, path: str, params: Mapping[str, str] | None = None, *, timeout: float = TOOL_DEADLINE_S) -> Fetched:
        url = self._base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        request = urllib.request.Request(url, headers=dict(self._headers() if self._headers else {}))  # noqa: S310
        try:
            # urllib's timeout limits each wait (connecting, each read), the deadline in a tool limits the whole
            with urllib.request.urlopen(request, timeout=timeout, context=self._ssl) as response:  # noqa: S310
                return Fetched(response.status, self._read(response))
        except urllib.error.HTTPError as error:  # 4xx / 5xx: the body usually says why, so keep it
            with error:
                return Fetched(error.code, self._read(error))
        except TimeoutError:
            raise ToolError(f"{self.source} did not answer within {timeout:.3g} s") from None
        except urllib.error.URLError as error:  # refused, unknown host, TLS failure, or a timeout while connecting
            if isinstance(error.reason, TimeoutError):
                raise ToolError(f"{self.source} did not answer within {timeout:.3g} s") from None
            raise ToolError(f"{self.source} is unreachable: {error.reason}") from None

    def _read(self, response: Any) -> str:
        body: bytes = response.read(BODY_LIMIT + 1)
        if len(body) > BODY_LIMIT:
            raise ToolError(f"{self.source}'s answer is larger than {BODY_LIMIT // 1024 // 1024} MB: ask for less")
        return body.decode("utf-8", errors="replace")


class Deadline:
    """One clock for a tool that sends several requests: together they may take TOOL_DEADLINE_S, not each."""

    def __init__(self, seconds: float = TOOL_DEADLINE_S, clock: Callable[[], float] = time.monotonic) -> None:
        self._seconds = seconds
        self._clock = clock
        self._end = clock() + seconds

    def left(self) -> float:
        remaining = self._end - self._clock()
        if remaining <= 0:
            raise ToolError(f"no answer within {self._seconds:.3g} s")
        return remaining


def json_of(fetched: Fetched, source: str) -> Any:
    """The answer's JSON; an error status or a non-JSON answer becomes a ToolError with the reason in it, so the
    agent (or a model writing a query) can see what was wrong, e.g. Prometheus' "parse error at char 5"."""
    if fetched.status >= 400:
        raise ToolError(f"{source} answered {fetched.status}: {clip(_reason(fetched.text), 300)}")
    try:
        return json.loads(fetched.text)
    except json.JSONDecodeError:
        raise ToolError(f"{source} answered with something that is not JSON: {clip(fetched.text, 120)}") from None


def _reason(text: str) -> str:
    """The error message inside an error answer: Prometheus, Kubernetes and GitHub each name it differently."""
    try:
        body = json.loads(text)
    except json.JSONDecodeError:
        return text
    if isinstance(body, dict):
        for key in ("error", "message", "reason"):
            if isinstance(body.get(key), str):
                return str(body[key])
        nested = body.get("error")  # Jaeger's API v3: {"error": {"httpCode": 400, "message": "..."}}
        if isinstance(nested, dict) and isinstance(nested.get("message"), str):
            return str(nested["message"])
    return text


# ── Recording and replaying real answers ─────────────────────────────────────────────────────────────────────────────
class Exchange(BaseModel):
    """One recorded request and its answer. Headers are not recorded: they carry the Kubernetes and GitHub tokens."""

    server: str
    at: str  # when it was asked (UTC)
    path: str
    params: dict[str, str]
    status: int
    text: str


REDACTED_EMAIL = "someone@example.com"


def redacted(text: str) -> str:
    """A JSON answer with each e-mail address it gives in a field named "email" replaced, wherever in the answer that
    address appears: in the field, and inside other text such as the signed commit GitHub returns in
    commit.verification.payload ("author Name <address> 1765000000 +0000"). Everything else stays as it was.
    Neither an address-shaped pattern (the first CI recording's: it also hit "n+@pytest.fixture" in a diff, the "n" of
    a "\\n", and broke the JSON) nor the "email" fields alone (the second's: the address stayed in the signed text)."""
    try:
        body = json.loads(text)
    except json.JSONDecodeError:
        return text  # logs and other text: left as they are
    addresses = {address for address in _emails(body) if address and address != REDACTED_EMAIL}
    if not addresses:
        return text
    pattern = re.compile("|".join(re.escape(a) for a in sorted(addresses, key=len, reverse=True)), re.IGNORECASE)
    return json.dumps(_replaced(body, pattern), ensure_ascii=False, separators=(",", ":"))


def _emails(node: Any) -> Iterator[str]:
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "email" and isinstance(value, str):
                yield value
            else:
                yield from _emails(value)
    elif isinstance(node, list):
        for item in node:
            yield from _emails(item)


def _replaced(node: Any, pattern: re.Pattern[str]) -> Any:
    if isinstance(node, str):
        return pattern.sub(REDACTED_EMAIL, node)
    if isinstance(node, dict):
        return {key: _replaced(value, pattern) for key, value in node.items()}
    if isinstance(node, list):
        return [_replaced(item, pattern) for item in node]
    return node


class Recorder:
    """Wraps the real Http and appends every exchange to a JSON-lines file (MCP_RECORD_FILE). Used by check.py in the
    k8s workflow: what the real Prometheus, Loki, ... answered becomes the tests' recorded answers. E-mail fields
    (GitHub's commits carry their authors') are replaced before anything is written: recordings end up in Git. The
    tool itself gets the answer untouched."""

    def __init__(self, inner: Http, file: Path, server: str) -> None:
        self._inner = inner
        self._file = file
        self._server = server

    def get(self, path: str, params: Mapping[str, str] | None = None, *, timeout: float = TOOL_DEADLINE_S) -> Fetched:
        # when the request is sent, not when its answer is back: a replayed tool's clock (Replay.now) is this moment,
        # and the tool read its own clock just before asking (9.7: GitHub answering 1 s later moved its "since")
        sent = iso(utc_now())
        fetched = self._inner.get(path, params, timeout=timeout)
        exchange = Exchange(
            server=self._server,
            at=sent,
            path=path,
            params=dict(params or {}),
            status=fetched.status,
            text=redacted(fetched.text),
        )
        with self._file.open("a", encoding="utf-8") as out:
            out.write(exchange.model_dump_json() + "\n")
        return fetched


class Replay:
    """Answers from recorded exchanges, for tests: no network. A request that was never recorded fails loudly
    ("not recorded") instead of quietly answering something else. Times in a request (the window "now" sets) differ
    from run to run, so the parameters named `volatile` are left out when matching. A request made again gets the
    answer recorded the second time, if there is one (a probe asking what the gather asked minutes earlier)."""

    def __init__(self, exchanges: Iterable[Exchange], volatile: Iterable[str] = ()) -> None:
        self.exchanges = list(exchanges)
        self._volatile = frozenset(volatile)
        self.asked: list[tuple[str, dict[str, str]]] = []  # what the tools requested, for tests to look at
        self._served: set[int] = set()  # the exchanges already answered with
        self._lock = threading.Lock()  # the specialists run in parallel threads

    @classmethod
    def from_file(cls, file: Path, volatile: Iterable[str] = ()) -> Replay:
        lines = file.read_text(encoding="utf-8").splitlines()
        return cls((Exchange.model_validate_json(line) for line in lines if line.strip()), volatile)

    def _key(self, path: str, params: Mapping[str, str]) -> tuple[str, frozenset[tuple[str, str]]]:
        return path, frozenset((k, v) for k, v in params.items() if k not in self._volatile)

    def get(self, path: str, params: Mapping[str, str] | None = None, *, timeout: float = TOOL_DEADLINE_S) -> Fetched:
        params = dict(params or {})
        wanted = self._key(path, params)
        with self._lock:
            self.asked.append((path, params))
            matches = [i for i, e in enumerate(self.exchanges) if self._key(e.path, e.params) == wanted]
            if not matches:
                raise ToolError(f"not recorded: GET {path} {params}")
            fresh = [i for i in matches if i not in self._served]
            i = fresh[0] if fresh else matches[-1]  # the next recorded answer; the last one again after that
            self._served.add(i)
            exchange = self.exchanges[i]
        return Fetched(exchange.status, exchange.text)

    def now(self) -> datetime:
        """A clock for the replayed server: when CI made the next request still to be answered (the last one's time
        once all are). A tool that reads its clock before its request and prints the window (Kubernetes' events
        "since") then prints what it printed in CI, also for a probe made minutes after the gather."""
        with self._lock:
            waiting = [e for i, e in enumerate(self.exchanges) if i not in self._served]
            exchange = waiting[0] if waiting else self.exchanges[-1]
        return datetime.fromisoformat(exchange.at)

    def unused(self) -> list[Exchange]:
        """The recorded exchanges no request has matched yet."""
        asked = {self._key(path, params) for path, params in self.asked}
        return [e for e in self.exchanges if self._key(e.path, e.params) not in asked]


def recording_http(inner: Http, server: str, env: Mapping[str, str]) -> Http:
    """The real Http, recorded if MCP_RECORD_FILE names a file (check.py --record)."""
    file = env.get("MCP_RECORD_FILE")
    return Recorder(inner, Path(file), server) if file else inner


def setup_logging() -> None:
    """Logs to stderr (basicConfig's default): stdout is the MCP channel itself and must carry nothing else. The
    agent's pod log then shows each server's lines next to the agent's own."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
