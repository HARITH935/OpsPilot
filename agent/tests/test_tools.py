"""The agent's tool sessions (app/tools.py): servers in-process answering from the CI cluster's recordings, a
server that never starts, a tool that hangs, calls from several threads at once, and one real child process."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from mcp import StdioServerParameters
from mcp.server import MCPServer

from app.tools import McpTools
from mcp_servers import loki, prometheus
from mcp_servers.common import Replay
from mcp_servers.launch import parameters

DATA = Path(__file__).parent / "data" / "mcp-recorded"


def recorded(module: object, server: str) -> MCPServer:
    http = Replay.from_file(DATA / f"{server}.jsonl", module.VOLATILE)  # type: ignore[attr-defined]
    at = datetime.fromisoformat(http.exchanges[0].at)
    return module.build(http, clock=lambda: at)  # type: ignore[attr-defined, no-any-return]


@pytest.fixture
def tools() -> Iterator[McpTools]:
    with McpTools({"prometheus": recorded(prometheus, "prometheus"), "loki": recorded(loki, "loki")}) as session:
        yield session


def test_a_call_answers_with_text_structure_and_the_exact_query(tools: McpTools) -> None:
    got = tools.call("prometheus", "query_promql", {"query": "up"})
    assert got.ok and got.data["series"] and json.loads(got.text)["series"]
    assert got.query == 'prometheus.query_promql({"query": "up"})'
    assert tools.started == ["prometheus"]  # loki not asked for: not started


def test_describe_lists_each_servers_tools_as_it_declares_them() -> None:
    """What the probe (9.4) offers the LLM; a server that can't start is left out instead of failing the list."""
    broken = StdioServerParameters(command=sys.executable, args=["-c", "raise SystemExit(3)"])
    targets = {"prometheus": recorded(prometheus, "prometheus"), "loki": recorded(loki, "loki"), "gone": broken}
    with McpTools(targets) as session:
        specs = session.describe()
        assert session.describe() is specs  # asked once per session
    by_name = {(s.server, s.name): s for s in specs}
    assert set(by_name) == {
        ("prometheus", "query_promql"),
        ("prometheus", "query_range"),
        ("prometheus", "list_alerts"),
        ("loki", "query_logql"),
        ("loki", "top_errors"),
    }
    promql = by_name[("prometheus", "query_promql")]
    assert "PromQL" in promql.description and promql.parameters["required"] == ["query"]
    assert promql.parameters["properties"]["query"]["maxLength"] == 2000  # the server's own argument rules


def test_failures_come_back_as_answers_not_exceptions(tools: McpTools) -> None:
    bad_query = tools.call("prometheus", "query_promql", {"query": "sum("})
    assert not bad_query.ok and "parse error" in bad_query.text and bad_query.data == {}
    unknown = tools.call("nagios", "status", {})
    assert not unknown.ok and "no tool server named 'nagios'" in unknown.text


def test_calls_from_many_threads_at_once(tools: McpTools) -> None:
    calls = [
        ("prometheus", "query_promql", {"query": "up"}),
        ("loki", "top_errors", {"service": "mcp-check", "minutes": 30}),
    ]
    with ThreadPoolExecutor(max_workers=8) as pool:
        answers = list(pool.map(lambda i: tools.call(*calls[i % 2]), range(16)))
    assert all(a.ok for a in answers)
    assert sorted(tools.started) == ["loki", "prometheus"]  # each started once


def test_a_server_that_cannot_start_and_a_tool_that_hangs() -> None:
    slow = MCPServer("slow")

    @slow.tool()
    async def wait(seconds: float) -> str:  # async: in-process it shares the client's loop (a real server is a process)
        await asyncio.sleep(seconds)
        return "done"

    missing = StdioServerParameters(command="/nonexistent/python", args=[])
    with McpTools({"missing": missing, "slow": slow}, timeout=0.5) as tools:
        started = time.monotonic()
        dead = tools.call("missing", "query_promql", {"query": "up"})
        assert not dead.ok and dead.text and time.monotonic() - started < 10
        assert tools.call("slow", "wait", {"seconds": 0.01}).ok
        hung = tools.call("slow", "wait", {"seconds": 3})
        assert not hung.ok and time.monotonic() - started < 10


class _Prometheus(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 (the name http.server calls)
        body = json.dumps(
            {
                "status": "success",
                "data": {
                    "resultType": "vector",
                    "result": [{"metric": {"job": "order-service"}, "value": [1765000000, "1"]}],
                },
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: object) -> None:  # quiet
        pass


def test_a_real_child_process_over_stdio(tmp_path: Path) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Prometheus)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        env = {"PROMETHEUS_URL": f"http://127.0.0.1:{server.server_port}", "PATH": "/usr/bin:/bin"}
        target = parameters("prometheus", env, tmp_path)
        assert target.command == sys.executable
        with McpTools({"prometheus": target}) as tools:
            got = tools.call("prometheus", "query_promql", {"query": "up"})
        assert got.ok and got.data["series"][0]["labels"] == {"job": "order-service"}
        assert (tmp_path / "prometheus.jsonl").read_text().count("\n") == 1  # recorded, as in CI
    finally:
        server.shutdown()
