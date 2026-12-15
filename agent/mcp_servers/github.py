"""The github tool server (Part B §B5.3, step 9.2): recent commits, one commit's diff, and a file. Read-only: B5.3's
open_pull_request is a write and comes with the code fixes in Phase 10.
    GITHUB_REPOSITORY=owner/repo python -m mcp_servers.github
GITHUB_TOKEN is optional (the repository is public), but without one GitHub allows only 60 requests an hour per IP
address, and CI runners share theirs with other people's jobs: the k8s workflow passes the workflow's own token.
"""

from __future__ import annotations

import base64
import binascii
import os
import urllib.parse
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.types import CallToolResult
from pydantic import BaseModel, ConfigDict, Field

from mcp_servers.common import (
    Answer,
    Http,
    ToolError,
    UrlHttp,
    clip,
    iso,
    json_of,
    recording_http,
    reply,
    setup_logging,
    utc_now,
)

VOLATILE = ("since",)
RepoPath = Annotated[str, Field(pattern=r"^[A-Za-z0-9._/-]{1,300}$", description="e.g. services/order-service/pom.xml")]
Ref = Annotated[str, Field(pattern=r"^[A-Za-z0-9._/-]{1,100}$", description="a branch, tag or commit")]
Sha = Annotated[str, Field(pattern=r"^[0-9a-f]{7,40}$")]


class Commit(BaseModel):
    model_config = ConfigDict(frozen=True)

    sha: str
    time: str
    author: str  # the GitHub login (never a name or an e-mail address)
    title: str


class Commits(Answer):
    ref: str
    since: str
    path: str | None
    commits: list[Commit]  # newest first


class FileChange(BaseModel):
    model_config = ConfigDict(frozen=True)

    path: str
    status: str  # added, modified, removed, renamed
    additions: int
    deletions: int
    patch: str | None = None  # the unified diff, cut to 600 characters


class Diff(Answer):
    sha: str
    title: str
    author: str
    time: str
    files: list[FileChange]  # the biggest change first


class File(Answer):
    path: str
    ref: str
    total_lines: int
    lines: list[str] = Field(default_factory=list)  # "12: text", from start_line on
    entries: list[str] = Field(default_factory=list)  # when the path is a folder: its files and folders


def build(http: Http, clock: Callable[[], datetime] = utc_now) -> MCPServer:
    server = MCPServer(
        "github",
        instructions="Read-only access to the shop's source code on GitHub (the OpsPilot repository). Answers are "
        "compact JSON, at most 4 KB.",
    )

    @server.tool()
    def recent_commits(
        hours: Annotated[int, Field(ge=1, le=720)] = 72,
        path: Annotated[RepoPath | None, Field(description="only commits touching this file or folder")] = None,
        ref: Ref = "main",
        limit: Annotated[int, Field(ge=1, le=30)] = 10,
    ) -> CallToolResult:
        """Commits of the last `hours` on `ref`, newest first."""
        since = clock() - timedelta(hours=hours)
        params = {"sha": _safe(ref), "since": iso(since), "per_page": str(limit)}
        if path:
            params["path"] = _safe(path)
        found = json_of(http.get("/commits", params), "GitHub")
        commits = [_commit(c) for c in found] if isinstance(found, list) else []
        return reply(Commits(ref=ref, since=iso(since), path=path, commits=commits), "commits")

    @server.tool()
    def get_diff(sha: Sha) -> CallToolResult:
        """One commit: its title and the files it changed with their diffs, the biggest change first."""
        found = json_of(http.get(f"/commits/{sha}"), "GitHub")
        files = [
            FileChange(
                path=f.get("filename", "?"),
                status=f.get("status", "?"),
                additions=int(f.get("additions", 0)),
                deletions=int(f.get("deletions", 0)),
                patch=clip(f["patch"], 600) if f.get("patch") else None,
            )
            for f in found.get("files") or []
        ]
        files.sort(key=lambda f: f.additions + f.deletions, reverse=True)
        commit = _commit(found)
        diff = Diff(sha=commit.sha, title=commit.title, author=commit.author, time=commit.time, files=files)
        return reply(diff, "files")

    @server.tool()
    def get_file(
        path: RepoPath,
        ref: Ref = "main",
        start_line: Annotated[int, Field(ge=1)] = 1,
        lines: Annotated[int, Field(ge=1, le=200)] = 60,
    ) -> CallToolResult:
        """A file's lines (numbered) from `start_line`, or a folder's entries."""
        found = json_of(http.get(f"/contents/{urllib.parse.quote(_safe(path))}", {"ref": _safe(ref)}), "GitHub")
        if isinstance(found, list):  # a folder
            entries = sorted(e.get("name", "?") + ("/" if e.get("type") == "dir" else "") for e in found)
            return reply(File(path=path, ref=ref, total_lines=0, entries=entries), "entries")
        text = _decoded(found)
        every = text.splitlines()
        window = every[start_line - 1 : start_line - 1 + lines]
        numbered = [f"{start_line + i}: {clip(line, 200)}" for i, line in enumerate(window)]
        return reply(File(path=path, ref=ref, total_lines=len(every), lines=numbered), "lines")

    return server


def _safe(value: str) -> str:
    """A path or ref goes into the URL: no "..", no empty part, so it can't climb out of the repository's API."""
    parts = value.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ToolError(f"{value!r} is not a plain path inside the repository")
    return value


def _commit(raw: dict[str, Any]) -> Commit:
    inner = raw.get("commit") or {}
    when = (inner.get("committer") or {}).get("date") or (inner.get("author") or {}).get("date") or ""
    return Commit(
        sha=str(raw.get("sha", "?"))[:12],
        time=when,
        author=(raw.get("author") or {}).get("login") or "?",
        title=clip((inner.get("message") or "").split("\n", 1)[0], 120),
    )


def _decoded(found: dict[str, Any]) -> str:
    if found.get("encoding") != "base64":
        raise ToolError("the file is too large for GitHub's contents API (over 1 MB)")
    try:
        data = base64.b64decode(found.get("content") or "")
    except binascii.Error:
        raise ToolError("GitHub sent the file in a form that could not be decoded") from None
    if b"\0" in data:
        raise ToolError("a binary file")
    return data.decode("utf-8", errors="replace")


def github_http(env: Mapping[str, str]) -> UrlHttp:
    repository = env["GITHUB_REPOSITORY"]  # owner/name, e.g. HARITH935/OpsPilot
    api = env.get("GITHUB_API_URL", "https://api.github.com")
    token = env.get("GITHUB_TOKEN", "").strip()  # a line break from a file or a Secret would break the header
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "opspilot-agent",  # GitHub refuses requests without one
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return UrlHttp(f"{api}/repos/{repository}", "GitHub", headers=lambda: headers)


def main(env: Mapping[str, str] = os.environ) -> None:
    setup_logging()
    build(recording_http(github_http(env), "github", env)).run()


if __name__ == "__main__":
    main()
