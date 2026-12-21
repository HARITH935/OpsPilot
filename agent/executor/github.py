"""Opening a fix's pull request on GitHub (step 10.4, ADR 0033): the executor's only write outside the cluster.

No clone and no git: GitHub's API builds the commit from the files themselves.

    1. the base commit's tree          GET  /git/commits/{base}
    2. a new tree: base + the files     POST /git/trees      (each file's text inline)
    3. a commit of that tree on base    POST /git/commits
    4. the branch opspilot/fix-<...>    POST /git/refs       (there already: a run before stopped after it; reused)
    5. the pull request into main       POST /pulls
    6. the label opspilot-autofix       POST /issues/{n}/labels   (GitHub creates the label if the repo lacks it)

Never merged: there is no merge call here, and the token can't approve its own pull request anyway. Asked again for
the same branch, it finds the pull request already open (any state) and opens nothing (`find`).

The token is the chaos workflow's own (Harith's choice, 2026-12-20): write access to this repository's contents and
pull requests, only in "remediate" runs, gone when the job ends. It is sent in the Authorization header, never logged.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

API = "https://api.github.com"
TIMEOUT_S = 10.0
BODY_LIMIT = 1024 * 1024
LABEL = "opspilot-autofix"  # B5.4
REPO = re.compile(r"^[A-Za-z0-9-]+/(?!\.\.?$)[A-Za-z0-9_.-]+$")  # GitHub's own rules; never "." or ".."


class GitHubError(Exception):
    """GitHub refused or couldn't be reached. `status` is the HTTP status (0: no answer)."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class FixFiles:
    """What becomes the pull request: the files (path → whole new text), its title and body."""

    files: Mapping[str, str]
    title: str
    body: str


class GitHub(Protocol):
    def find(self, branch: str) -> str | None:
        """The pull request from this branch (any state), as its web address, or None."""
        ...

    def open(self, branch: str, base_commit: str, fix: FixFiles) -> tuple[str, str]:
        """Opens it; returns its web address and a note ("" or what went wrong with the label)."""
        ...


class UrlGitHub:
    def __init__(self, token: str, repo: str, base_branch: str = "main", api: str = API) -> None:
        if not token:
            raise ValueError("no GitHub token")
        if not REPO.match(repo):
            raise ValueError(f"{repo!r} is not owner/name")
        self._token = token
        self._repo = repo
        self._owner = repo.split("/")[0]
        self._base_branch = base_branch
        self._api = api.rstrip("/")

    def find(self, branch: str) -> str | None:
        found = self._call("GET", "/pulls", params={"head": f"{self._owner}:{branch}", "state": "all", "per_page": "1"})
        return str(found[0]["html_url"]) if isinstance(found, list) and found else None

    def open(self, branch: str, base_commit: str, fix: FixFiles) -> tuple[str, str]:
        base_tree = self._call("GET", f"/git/commits/{base_commit}")["tree"]["sha"]
        entries = [{"path": p, "mode": "100644", "type": "blob", "content": c} for p, c in sorted(fix.files.items())]
        tree = self._call("POST", "/git/trees", {"base_tree": base_tree, "tree": entries})["sha"]
        commit = self._call("POST", "/git/commits", {"message": fix.title, "tree": tree, "parents": [base_commit]})
        try:
            self._call("POST", "/git/refs", {"ref": f"refs/heads/{branch}", "sha": commit["sha"]})
        except GitHubError as e:
            # 422 "Reference already exists": an earlier try made the branch and stopped before the pull request.
            # Only the executor writes opspilot/fix-* branches, so that one holds the same fix: open it from there.
            if e.status != 422:
                raise
        pull = self._call(
            "POST",
            "/pulls",
            {"title": fix.title, "head": branch, "base": self._base_branch, "body": fix.body},
        )
        url, number = str(pull["html_url"]), int(pull["number"])
        try:
            self._call("POST", f"/issues/{number}/labels", {"labels": [LABEL]})
        except GitHubError as e:  # the pull request stands without it: say so, don't fail
            return url, f"the label {LABEL} couldn't be added ({e.status}: {e})"
        return url, ""

    def _call(self, method: str, path: str, body: object = None, params: Mapping[str, str] | None = None) -> Any:
        url = f"{self._api}/repos/{self._repo}{path}" + ("?" + urllib.parse.urlencode(params) if params else "")
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "opspilot-executor",
        }
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)  # noqa: S310
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310
                return json.loads(response.read(BODY_LIMIT) or b"null")
        except urllib.error.HTTPError as error:
            with error:
                raise GitHubError(error.code, _reason(error.read(BODY_LIMIT))) from None
        except (TimeoutError, urllib.error.URLError) as error:
            raise GitHubError(0, f"GitHub didn't answer: {error}") from None
        except ValueError as error:
            raise GitHubError(0, "GitHub answered something that isn't JSON") from error


def _reason(raw: bytes) -> str:
    """GitHub's own message ("Reference already exists", "Validation Failed: ..."), short, never the request."""
    try:
        answer = json.loads(raw)
        message = str(answer.get("message", ""))
        errors: Sequence[Any] = answer.get("errors") or []
        details = "; ".join(str(e.get("message", e)) if isinstance(e, dict) else str(e) for e in errors)
    except (ValueError, AttributeError):
        message, details = raw.decode("utf-8", errors="replace"), ""
    return (f"{message}: {details}" if details else message)[:300] or "no reason given"


def github_from_env(env: Mapping[str, str]) -> UrlGitHub | None:
    """None without a token: fixes are then tested, and the pull request is left to a human."""
    token = env.get("EXECUTOR_GITHUB_TOKEN", "").strip()
    if not token:
        return None
    return UrlGitHub(
        token, env.get("EXECUTOR_GITHUB_REPO", "HARITH935/OpsPilot"), env.get("EXECUTOR_GITHUB_BASE", "main")
    )
