"""How the agent starts a tool server: as a child process of its own Python, spoken to over stdin/stdout (MCP's stdio
transport, ADR 0024 decision 3). Each child gets only its own settings: the github server sees GITHUB_TOKEN, the
others don't; none sees the agent's database login (PGPASSWORD) or anything else of the parent's environment.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from pathlib import Path

from mcp.client.stdio import StdioServerParameters

# server → the environment variables it may see (besides the few safe ones MCP always passes, such as PATH and HOME)
SERVERS: dict[str, tuple[str, ...]] = {
    "prometheus": ("PROMETHEUS_URL",),
    "loki": ("LOKI_URL",),
    "jaeger": ("JAEGER_URL",),
    "kubernetes": ("KUBERNETES_SERVICE_HOST", "KUBERNETES_SERVICE_PORT", "K8S_NAMESPACES"),
    "github": ("GITHUB_REPOSITORY", "GITHUB_API_URL", "GITHUB_TOKEN"),
}
HOME = Path(__file__).resolve().parent.parent  # agent/ (in the image /srv): where `python -m mcp_servers.x` works


def parameters(server: str, env: Mapping[str, str], record: Path | None = None) -> StdioServerParameters:
    """The command and environment that start one server. With `record`, every HTTP answer it gets is appended to
    <record>/<server>.jsonl (common.Recorder)."""
    own = {name: env[name] for name in SERVERS[server] if env.get(name)}
    if record is not None:
        own["MCP_RECORD_FILE"] = str(record / f"{server}.jsonl")
    return StdioServerParameters(command=sys.executable, args=["-m", f"mcp_servers.{server}"], env=own, cwd=HOME)
