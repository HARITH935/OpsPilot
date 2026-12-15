"""Every tool of the five servers, called the way the agent will call them: each server started as a child process,
spoken to over MCP (stdio), against the real Prometheus, Loki, Jaeger, Kubernetes API and GitHub. Run in the agent's
pod by deploy/k3s/mcp-check.sh (k8s workflow):
    python -m mcp_servers.check --record /tmp/mcp-recorded --planted-trace <32 hex>

--planted-trace: a failing trace and an error log the script sent beforehand as the service "mcp-check", so the
error tools have something certain to find. --record: every HTTP answer is saved, for the tests to replay.
Exit 0 only if every call answered as expected, each within 4 KB and 10 s.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from mcp import Client

from mcp_servers.common import ANSWER_LIMIT, CALL_TIMEOUT_S, clip
from mcp_servers.launch import parameters

PLANTED = "mcp-check"  # the service name of the planted trace and log
TOOLS = {  # exactly these, and nothing that writes
    "prometheus": {"query_promql", "query_range", "list_alerts"},
    "loki": {"query_logql", "top_errors"},
    "jaeger": {"find_error_traces", "get_trace", "service_dependencies"},
    "kubernetes": {"get_pods", "get_events", "get_logs", "rollout_history"},
    "github": {"recent_commits", "get_diff", "get_file"},
}
Check = Callable[[dict[str, Any]], bool]


class Session:
    """One server's client, plus the record of what went wrong."""

    def __init__(self, server: str, client: Client, problems: list[str]) -> None:
        self.server = server
        self._client = client
        self._problems = problems

    async def call(self, tool: str, args: dict[str, Any], expect: Check, *, error: bool = False) -> dict[str, Any]:
        """Calls one tool and prints one line. `expect` must hold for the structured answer; with error=True the
        call must fail (a refused namespace, a bad query) and `expect` sees {"text": the error message}."""
        label = f"{self.server}.{tool}({', '.join(f'{k}={v!r}' for k, v in args.items())})"
        started = time.monotonic()
        try:
            result = await self._client.call_tool(tool, args, read_timeout_seconds=CALL_TIMEOUT_S)
        except Exception as failure:  # noqa: BLE001 (a timeout or a dead child: reported, and the check goes on)
            self._problems.append(f"{label}: {type(failure).__name__}: {failure}")
            print(f"FAIL {label}: {type(failure).__name__}: {failure}")
            return {}
        took = time.monotonic() - started
        text = result.content[0].text if result.content else ""  # type: ignore[union-attr]
        size = len(text.encode())
        answer = {"text": text} if result.is_error else dict(result.structured_content or {})
        try:
            met = expect(answer)
        except (KeyError, TypeError, AttributeError):  # an answer of another shape than expected: a failure, reported
            met = False
        good = result.is_error == error and size <= ANSWER_LIMIT and met
        if not good:
            self._problems.append(f"{label}: unexpected answer ({size} B): {clip(text, 300)}")
        print(
            f"{'ok  ' if good else 'FAIL'} {label} → {'error' if result.is_error else 'answer'} {size} B "
            f"{took:.1f} s: {clip(text, 200)}"
        )
        return answer


async def check(env: Mapping[str, str], record: Path | None, trace_id: str) -> list[str]:
    problems: list[str] = []
    for server, steps in STEPS.items():
        async with Client(parameters(server, env, record), read_timeout_seconds=CALL_TIMEOUT_S) as client:
            tools = {tool.name for tool in (await client.list_tools()).tools}
            if tools != TOOLS[server]:
                problems.append(f"{server} offers {sorted(tools)}, expected {sorted(TOOLS[server])}")
            print(f"── {server}: {', '.join(sorted(tools))}")
            await steps(Session(server, client, problems), trace_id)
    return problems


def has(field: str, least: int = 1) -> Check:
    return lambda answer: len(answer.get(field) or []) >= least


async def _prometheus(s: Session, _: str) -> None:
    await s.call("query_promql", {"query": "up"}, has("series"))
    rate = "sum by (job) (rate(http_server_requests_seconds_count[1m]))"
    await s.call("query_range", {"query": rate, "minutes": 10}, lambda a: any(x["points"] > 1 for x in a["series"]))
    await s.call("list_alerts", {}, lambda a: "alerts" in a)
    await s.call("query_promql", {"query": "sum("}, lambda a: "parse error" in a["text"], error=True)


async def _loki(s: Session, trace_id: str) -> None:
    await s.call("query_logql", {"query": '{service_name="order-service"}', "minutes": 60, "limit": 5}, has("lines"))
    count = 'sum by (service_name) (count_over_time({service_name=~".+"}[5m]))'
    await s.call("query_logql", {"query": count, "minutes": 30}, has("series"))
    await s.call(
        "top_errors",
        {"service": PLANTED, "minutes": 30},
        lambda a: any(
            g.get("trace_id") == trace_id and "PlantedFailure" in (g.get("exception") or "") for g in a["groups"]
        ),
    )
    await s.call("query_logql", {"query": "{service_name="}, lambda a: "Loki answered 400" in a["text"], error=True)


async def _jaeger(s: Session, trace_id: str) -> None:
    await s.call(
        "service_dependencies",
        {"minutes": 60},
        lambda a: any(e["caller"] == "api-gateway" and e["callee"] == "order-service" for e in a["edges"]),
    )
    await s.call(
        "find_error_traces",
        {"service": PLANTED, "minutes": 30},
        lambda a: any(t["trace_id"] == trace_id and t["failures"] for t in a["traces"]),
    )
    await s.call("get_trace", {"trace_id": trace_id}, lambda a: any(span.get("error") for span in a["spans"]))
    await s.call("find_error_traces", {"service": "order-service", "minutes": 60}, lambda a: "traces" in a)
    await s.call("get_trace", {"trace_id": "0" * 32}, lambda a: "no trace" in a["text"], error=True)


async def _kubernetes(s: Session, _: str) -> None:
    await s.call("get_pods", {}, has("pods", least=4))  # the gateway, the three services, Redis: some may be cut
    only_order = await s.call(
        "get_pods",
        {"app": "order-service"},
        lambda a: has("pods")(a) and all(p["app"] == "order-service" for p in a["pods"]),
    )
    await s.call("get_events", {"minutes": 120}, lambda a: "events" in a)
    await s.call("rollout_history", {"deployment": "order-service"}, has("revisions"))
    order = next((p["name"] for p in only_order.get("pods", [])), "none")
    await s.call("get_logs", {"pod": order, "tail": 20}, has("lines"))
    await s.call("get_pods", {"namespace": "opspilot-data"}, lambda a: "not open" in a["text"], error=True)


async def _github(s: Session, _: str) -> None:
    commits = await s.call("recent_commits", {"hours": 720, "limit": 5}, has("commits"))
    sha = next((c["sha"] for c in commits.get("commits", [])), "0000000")
    await s.call("get_diff", {"sha": sha}, lambda a: a.get("sha", "").startswith(sha[:7]))
    await s.call("get_file", {"path": "agent/README.md", "lines": 10}, has("lines"))
    await s.call("get_file", {"path": "agent/../.env"}, lambda a: "not a plain path" in a["text"], error=True)


STEPS = {"prometheus": _prometheus, "loki": _loki, "jaeger": _jaeger, "kubernetes": _kubernetes, "github": _github}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--record", type=Path, help="save every HTTP answer to <dir>/<server>.jsonl")
    parser.add_argument("--planted-trace", required=True, help="the trace id mcp-check.sh planted (32 hex)")
    args = parser.parse_args(argv)
    if args.record:
        args.record.mkdir(parents=True, exist_ok=True)
    problems = asyncio.run(check(os.environ, args.record, args.planted_trace.lower()))
    print(json.dumps({"problems": problems}, indent=1) if problems else "every tool answered as expected")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
