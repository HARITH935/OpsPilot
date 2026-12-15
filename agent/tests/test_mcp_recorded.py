"""The five tool servers on what the REAL systems answered: the CI cluster's Prometheus, Loki, Jaeger, Kubernetes API
and GitHub, recorded by deploy/k3s/mcp-check.sh (k8s workflow, artifact `mcp-recorded`) and kept in
data/mcp-recorded/ (source.json names the run). Each server runs check.py's own steps, in-process, with its HTTP
answered from the recording: the same expectations as in the cluster, no network. A request that was never recorded
fails ("not recorded"), so a tool that starts asking something new shows up here."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from mcp import Client

from mcp_servers import check, github, jaeger, kubernetes, loki, prometheus
from mcp_servers.common import REDACTED_EMAIL, Replay

DATA = Path(__file__).parent / "data" / "mcp-recorded"
SOURCE = json.loads((DATA / "source.json").read_text(encoding="utf-8"))
MODULES: dict[str, ModuleType] = {
    "prometheus": prometheus,
    "loki": loki,
    "jaeger": jaeger,
    "kubernetes": kubernetes,
    "github": github,
}


def replay(server: str) -> Replay:
    return Replay.from_file(DATA / f"{server}.jsonl", getattr(MODULES[server], "VOLATILE", ()))


@pytest.mark.parametrize("server", list(check.STEPS))
def test_every_check_passes_on_what_the_real_system_answered(server: str) -> None:
    http = replay(server)
    recorded_at = datetime.fromisoformat(http.exchanges[0].at)  # "now" as it was then: windows end where they did
    problems: list[str] = []

    async def go() -> None:
        async with Client(MODULES[server].build(http, clock=lambda: recorded_at)) as client:
            assert {tool.name for tool in (await client.list_tools()).tools} == check.TOOLS[server]
            await check.STEPS[server](check.Session(server, client, problems), SOURCE["planted_trace"])

    asyncio.run(go())
    assert problems == []
    assert [e.path for e in http.unused()] == []  # every recorded answer was asked for: recording and check in step


def _email_fields(node: Any) -> list[Any]:
    if isinstance(node, dict):
        own = [value for key, value in node.items() if key == "email"]
        return own + [found for value in node.values() for found in _email_fields(value)]
    if isinstance(node, list):
        return [found for item in node for found in _email_fields(item)]
    return []


# "author Name <address> 1765000000 +0000": a person in git's own commit text (GitHub's commit.verification.payload)
GIT_PERSON = re.compile(r"^(?:author|committer|tagger) [^<\n]*<([^>\n]+)> \d+ [+-]\d{4}$", re.MULTILINE)


@pytest.mark.parametrize("server", list(check.STEPS))
def test_the_recordings_keep_no_address_and_no_credential(server: str) -> None:
    for exchange in replay(server).exchanges:
        for marker in ("Bearer ", "ghp_", "github_pat_", "ghs_", "eyJhbGci"):  # a token in any form
            assert marker not in exchange.text, f"{server} {exchange.path}: {marker}"
        try:
            body = json.loads(exchange.text)
        except json.JSONDecodeError:
            continue
        assert all(value == REDACTED_EMAIL for value in _email_fields(body)), f"{server} {exchange.path}"
        people = GIT_PERSON.findall(json.dumps(body).replace("\\n", "\n"))  # run 2's leak: the signed commit text
        assert all(address == REDACTED_EMAIL for address in people), f"{server} {exchange.path}"
