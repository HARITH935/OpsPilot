"""The agent's side of the five tool servers (step 9.3, ADR 0024 decision 3): one MCP client per server, used by the
investigation's graph nodes.

The nodes are plain functions, and LangGraph runs the five specialists at the same time, each in its own thread. MCP
clients are async. So `McpTools` keeps one event loop of its own in a background thread, and `call()` hands each
request to it and waits for the answer: any thread may call, and calls to different servers run side by side.

A server starts on its first call (an alert that only joins an incident starts none) and every one stops at close().
Each client lives in a task of its own from start to stop, because the MCP library (anyio underneath) requires a
connection to be closed by the same task that opened it.

A failed call (an error answer, a dead server, a timeout) comes back as a ToolAnswer with ok=False and the reason:
one missing answer must not stop the whole investigation.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import logging
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from mcp import Client, StdioServerParameters
from mcp.server import MCPServer

from mcp_servers.common import CALL_TIMEOUT_S, clip
from mcp_servers.launch import SERVERS, parameters

log = logging.getLogger(__name__)

START_TIMEOUT_S = 20.0  # a child process: Python starting and importing the MCP library, ~1-3 s; more on a busy node


@dataclass(frozen=True)
class ToolAnswer:
    server: str
    tool: str
    args: dict[str, Any]
    ok: bool
    text: str  # what the server answered (compact JSON, at most 4 KB), or why the call failed
    data: dict[str, Any] = field(default_factory=dict)  # the same answer, structured; {} when the call failed

    @property
    def query(self) -> str:
        """The exact call, for Evidence.query: anyone can make it again with the same tool."""
        return f"{self.server}.{self.tool}({json.dumps(self.args, sort_keys=True, ensure_ascii=False)})"


@dataclass(frozen=True)
class ToolSpec:
    """One tool as its server declares it (MCP's list_tools): what the probe (9.4) offers the LLM."""

    server: str
    name: str
    description: str
    parameters: dict[str, Any]  # its arguments, as JSON Schema


class Tools(Protocol):
    def call(self, server: str, tool: str, args: Mapping[str, Any]) -> ToolAnswer: ...

    def describe(self) -> list[ToolSpec]:
        """Every tool of every server that answers; a server that can't start is left out."""
        ...


Target = StdioServerParameters | MCPServer  # a child process (the agent), or a server object in-process (tests)


@dataclass
class _Running:
    ready: asyncio.Future[Client]
    stop: asyncio.Event
    task: asyncio.Task[None]


class McpTools:
    def __init__(self, targets: Mapping[str, Target], timeout: float = CALL_TIMEOUT_S) -> None:
        self._targets = dict(targets)
        self._timeout = timeout
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="tools", daemon=True)
        self._thread.start()
        self._running: dict[str, _Running] = {}  # only touched inside the loop's thread
        self.started: list[str] = []  # the servers this session started, in order
        self._specs: list[ToolSpec] | None = None  # describe()'s answer, asked once per session

    def call(self, server: str, tool: str, args: Mapping[str, Any]) -> ToolAnswer:
        arguments = dict(args)
        future = asyncio.run_coroutine_threadsafe(self._call(server, tool, arguments), self._loop)
        try:
            return future.result(timeout=START_TIMEOUT_S + self._timeout + 5)  # _call keeps its own limits; a backstop
        except concurrent.futures.TimeoutError:
            future.cancel()
            return ToolAnswer(server, tool, arguments, ok=False, text="no answer in time")

    def describe(self) -> list[ToolSpec]:
        if self._specs is None:
            future = asyncio.run_coroutine_threadsafe(self._describe(), self._loop)
            self._specs = future.result(timeout=len(self._targets) * (START_TIMEOUT_S + self._timeout) + 5)
        return self._specs

    def close(self) -> None:
        try:
            asyncio.run_coroutine_threadsafe(self._stop_all(), self._loop).result(timeout=15)
        except (concurrent.futures.TimeoutError, RuntimeError) as failure:
            log.warning("tool servers did not stop cleanly: %s", failure)
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=5)
            if not self._thread.is_alive():
                self._loop.close()

    def __enter__(self) -> McpTools:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    # ── inside the loop's thread ──────────────────────────────────────────────────────────────────────────────────────
    async def _call(self, server: str, tool: str, args: dict[str, Any]) -> ToolAnswer:
        try:
            client = await self._client(server)
            result = await client.call_tool(tool, args, read_timeout_seconds=self._timeout)
        except Exception as failure:  # noqa: BLE001 (a dead server, a timeout: reported in the answer, the rest goes on)
            reason = clip(_reason(failure), 300)
            log.warning("tool %s.%s failed: %s", server, tool, reason)
            return ToolAnswer(server, tool, args, ok=False, text=reason)
        text = str(getattr(result.content[0], "text", "")) if result.content else ""
        if result.is_error:
            return ToolAnswer(server, tool, args, ok=False, text=text)
        return ToolAnswer(server, tool, args, ok=True, text=text, data=dict(result.structured_content or {}))

    async def _describe(self) -> list[ToolSpec]:
        specs = []
        for server in self._targets:
            try:
                client = await self._client(server)
                listed = await asyncio.wait_for(client.list_tools(), self._timeout)
            except Exception as failure:  # noqa: BLE001 (its tools are left out; the others are still offered)
                log.warning("tool server %s listed no tools: %s", server, clip(_reason(failure), 300))
                continue
            for tool in listed.tools:
                specs.append(ToolSpec(server, tool.name, tool.description or "", dict(tool.input_schema)))
        return specs

    async def _client(self, server: str) -> Client:
        if server not in self._targets:
            raise KeyError(f"no tool server named {server!r}")
        running = self._running.get(server)
        if running is None:  # the loop runs one coroutine step at a time: no other call can start it meanwhile
            ready: asyncio.Future[Client] = self._loop.create_future()
            stop = asyncio.Event()
            task = self._loop.create_task(self._own(server, ready, stop), name=f"tools-{server}")
            running = self._running[server] = _Running(ready, stop, task)
            self.started.append(server)
        return await asyncio.wait_for(asyncio.shield(running.ready), START_TIMEOUT_S)

    async def _own(self, server: str, ready: asyncio.Future[Client], stop: asyncio.Event) -> None:
        """Opens the server's client, hands it out, and closes it when told to: all in this one task."""
        target = self._targets[server]
        client = (
            Client(target, read_timeout_seconds=self._timeout)
            if isinstance(target, StdioServerParameters)
            else Client(target)
        )
        try:
            async with client:
                ready.set_result(client)
                await stop.wait()
        except Exception as failure:  # noqa: BLE001 (it couldn't start: every caller gets the reason)
            if not ready.done():
                ready.set_exception(failure)
            else:
                log.warning("tool server %s ended with an error: %s", server, failure)

    async def _stop_all(self) -> None:
        for running in self._running.values():
            running.stop.set()
        tasks = [running.task for running in self._running.values()]
        if tasks:
            await asyncio.wait(tasks, timeout=10)


def _reason(failure: BaseException) -> str:
    """The innermost cause: anyio wraps a server that died while starting in an ExceptionGroup, whose own message
    ("unhandled errors in a TaskGroup") says nothing."""
    while isinstance(failure, BaseExceptionGroup) and failure.exceptions:
        failure = failure.exceptions[0]
    return f"{type(failure).__name__}: {failure}" if str(failure) else type(failure).__name__


def stdio_tools(env: Mapping[str, str], record: Path | None = None) -> McpTools:
    """The five servers as child processes of the agent (in its pod), each with only its own settings; with `record`,
    their HTTP answers are saved for replay tests (as check.py does)."""
    return McpTools({server: parameters(server, env, record) for server in SERVERS})
