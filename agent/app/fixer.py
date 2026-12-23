"""Writing a fix pull request (10.4, ADR 0033): from an approved CODE_FIX_PR or CONFIG_FIX_PR plan to the files of a
fix, which the executor then tests in its sandbox (agent/executor/fixes.py) before it opens the pull request.

    the service's file list ─→ model: which files to read (at most 4) ─→ read them ─→ model: the edits ─→ apply
                                                                                         ↑  (an edit that
                                                                                         └── doesn't apply, once)

The source is read at the commit the sandbox's image was built from (FIX_SOURCE_COMMIT): the edits must fit the very
files the tests run against. It is read straight from GitHub's API, read-only, not through the github tool server,
whose answers stop at 4 KB: a fix needs whole files.

An edit is search and replace: an exact passage of a file as the model saw it (once in that file) and what takes its
place, or an empty search for a new file. The model never sends whole files back, so it can't drop a line by
accident, and an edit that doesn't match fails here, not in a review. Everything is checked as the executor checks it
again: only the target service's src/main or src/test (a config fix: src/main/resources), at most 10 files.
"""

from __future__ import annotations

import base64
import binascii
import difflib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from app.executor_client import FixDraft
from app.llm import Guarded, LlmRequest, LlmUnavailable
from app.state import IncidentState, RemediationPlan
from mcp_servers.common import Http, ToolError, clip, json_of

ATTEMPTS = 2  # sandbox runs per plan: the first, and one more told why the first failed
LISTED = 400  # paths shown to the model (a service has ~50)
PICKED = 4  # files it may read
READ_BYTES = 120_000  # all of them together (~30k tokens)
MAX_FILES = 10  # as the executor (agent/executor/fixes.py)
MAX_FILE_BYTES = 100_000
EDIT_TOKENS = 8_192  # the edits' answer: a few passages of code, longer than a diagnosis
NOTE_CHARS = 8_000  # what a second attempt is told about the first
EVIDENCE_ITEMS = 6
EVIDENCE_CHARS = 1_500
SOURCE_TIMEOUT_S = 15.0
TEXT = (".java", ".yml", ".yaml", ".properties", ".sql", ".xml", ".json")
# As the executor's check: services/<service>/src/main/... or src/test/..., letters, digits and ._/- only
PATH = re.compile(r"^services/(?P<service>[a-z][a-z-]*)/src/(?P<part>main|test)/(?P<rest>[A-Za-z0-9_./-]+)$")

FILES_SYSTEM = """You fix a defect in one Java 21 / Spring Boot service of a microservice shop. An investigation \
diagnosed the defect; you get the diagnosis, the evidence it rests on, and the paths of the service's files.
Pick the files you need to read to write the smallest fix that removes the cause, and the unit or web test that \
should show the fix works: at most 4, only paths from the list. A configuration fix changes only files under \
src/main/resources."""

EDITS_SYSTEM = """You write the fix for a diagnosed defect in one Java 21 / Spring Boot service, as edits to the files \
shown.
- An edit is a path, a search text and a replace text. The search text is an exact passage of the file as shown \
(every space and line break), long enough to occur exactly once in it; the replace text takes its place. For a new \
file the search text is empty and the replace text is the whole file.
- Edit only the files shown, or create new ones next to them in the same service. A configuration fix changes only \
files under src/main/resources.
- Remove the cause, not the symptom, with as small a change as you can; keep the code's style. A new Flyway \
migration takes the next free version number.
- The fix is tested by the service's unit and web tests (tests that need Docker containers are skipped): keep them \
passing, and add or change a test that shows the fix when you can.
- The title is a Conventional Commit, e.g. "fix(payment): close the provider's response stream". The explanation \
tells a reviewer in a few sentences what was wrong and what the change does."""

FILES_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"files": {"type": "array", "items": {"type": "string"}, "maxItems": PICKED}},
    "required": ["files"],
}
EDITS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "explanation": {"type": "string"},
        "edits": {
            "type": "array",
            "maxItems": MAX_FILES,
            "items": {
                "type": "object",
                "properties": {"path": {"type": "string"}, "search": {"type": "string"}, "replace": {"type": "string"}},
                "required": ["path", "search", "replace"],
            },
        },
    },
    "required": ["title", "explanation", "edits"],
}


class FixNotWritten(Exception):
    """No fix: the model couldn't be asked, or its edits didn't fit the files. `tokens`: what was spent on the way."""

    def __init__(self, reason: str, tokens: int = 0) -> None:
        super().__init__(reason)
        self.tokens = tokens


class Source(Protocol):
    def paths(self, service: str) -> list[str]:
        """Every file under services/<service>/src/, sorted."""
        ...

    def read(self, path: str) -> str: ...


class GitHubSource:
    """The repository at one commit, through GitHub's REST API (read-only: GETs only)."""

    def __init__(self, http: Http, commit: str) -> None:
        self._http = http
        self.commit = commit
        self._tree: list[str] | None = None

    def paths(self, service: str) -> list[str]:
        if self._tree is None:  # the whole repository's tree once (~1000 files), then filtered per service
            body = self._json(f"/git/trees/{self.commit}", {"recursive": "1"})
            self._tree = sorted(str(e["path"]) for e in body.get("tree", []) if e.get("type") == "blob")
        prefix = f"services/{service}/src/"
        # Without the *FaultTest classes: they check that a chaos fault is still there and say what it is. The sandbox
        # leaves them out too (deploy/sandbox/run.sh, ADR 0033 addendum 3)
        return [p for p in self._tree if p.startswith(prefix) and not p.endswith("FaultTest.java")]

    def read(self, path: str) -> str:
        found = self._json(f"/contents/{path}", {"ref": self.commit})
        if found.get("type") != "file" or found.get("encoding") != "base64":
            raise FixNotWritten(f"{path} is not a file GitHub sends whole (over 1 MB, or a folder)")
        try:
            data = base64.b64decode(found.get("content") or "")
        except binascii.Error:
            raise FixNotWritten(f"GitHub sent {path} in a form that could not be decoded") from None
        if b"\0" in data:
            raise FixNotWritten(f"{path} is a binary file")
        return data.decode("utf-8", errors="replace")

    def _json(self, path: str, params: Mapping[str, str]) -> dict[str, Any]:
        try:
            body = json_of(self._http.get(path, params, timeout=SOURCE_TIMEOUT_S), "GitHub")
        except ToolError as e:
            raise FixNotWritten(f"the source at {self.commit[:12]} couldn't be read: {e}") from None
        if not isinstance(body, dict):
            raise FixNotWritten("GitHub answered with something that is not a JSON object")
        return body


@dataclass(frozen=True)
class Edit:
    path: str
    search: str
    replace: str


class Fixer:
    def __init__(self, llm: Guarded, source: Source) -> None:
        self._llm = llm
        self._source = source

    def write(self, state: IncidentState) -> FixDraft:
        """The fix for the incident's approved plan; `state.fix_note` (a failed first attempt) goes into both questions.
        At most 3 model calls: the files, the edits, and the edits once more if the first ones didn't fit."""
        plan, root = state.plan, state.root_cause
        if plan is None or root is None:
            raise FixNotWritten("no plan or no diagnosis to write a fix for")
        service = plan.target
        listed = [p for p in self._source.paths(service) if p.endswith(TEXT)][:LISTED]
        if not listed:
            raise FixNotWritten(f"no source files of {service} at {getattr(self._source, 'commit', 'this commit')}")
        brief = _brief(state, plan)
        spent = 0
        files = f"{brief}\n\nThe files of services/{service}/src ({len(listed)}):\n" + "\n".join(listed)
        answer = self._ask(LlmRequest("fix_files", FILES_SYSTEM, files, FILES_SCHEMA), spent)
        spent += answer.tokens
        picked = [p for p in dict.fromkeys(answer.data.get("files") or []) if isinstance(p, str) and p in listed]
        read: dict[str, str] = {}
        size = 0
        for path in picked[:PICKED]:
            try:
                text = self._source.read(path)
            except FixNotWritten as e:
                raise FixNotWritten(str(e), spent) from None  # the tokens spent so far still count
            size += len(text.encode())
            if size > READ_BYTES:
                break  # the files read so far are what the fix gets
            read[path] = text
        if not read:
            raise FixNotWritten(f"the model picked no file of the list under {READ_BYTES // 1000} KB", spent)
        shown = "\n\n".join(f"=== {path} ===\n{text}" for path, text in read.items())
        others = clip(", ".join(p for p in listed if p not in read), 3000)  # where a new file goes, the next version
        prompt = f"{brief}\n\nThe service's other files: {others}\n\nThe files to edit:\n\n{shown}"
        problem = ""
        for _ in range(2):
            ask = prompt + (
                f"\n\nYour previous edits didn't apply: {problem}. Send them again, corrected." if problem else ""
            )
            answer = self._ask(LlmRequest("fix_edits", EDITS_SYSTEM, ask, EDITS_SCHEMA, max_output=EDIT_TOKENS), spent)
            spent += answer.tokens
            try:
                edits = [Edit(str(e["path"]), str(e["search"]), str(e["replace"])) for e in answer.data["edits"]]
                changed = apply(edits, read, set(listed), plan)
            except (FixNotWritten, KeyError, TypeError) as e:
                problem = clip(str(e), 500)
                continue
            title = clip(" ".join(str(answer.data.get("title", "")).split()), 120) or f"fix({service}): {root.category}"
            return FixDraft(
                title, _body(state, plan, str(answer.data.get("explanation", ""))), changed, spent, _diff(read, changed)
            )
        raise FixNotWritten(f"the model's edits didn't apply twice: {problem}", spent)

    def _ask(self, request: LlmRequest, spent: int) -> Any:
        try:
            return self._llm.ask(request, spent)
        except LlmUnavailable as e:
            raise FixNotWritten(f"no answer from the model: {e}", spent) from None


def apply(edits: list[Edit], read: Mapping[str, str], listed: set[str], plan: RemediationPlan) -> dict[str, str]:
    """The files the edits make (path → whole new content), checked as the executor will; FixNotWritten says which
    edit is wrong and why, in words the model can act on."""
    if not edits:
        raise FixNotWritten("there are no edits")
    out: dict[str, str] = {}
    for edit in edits:
        path = edit.path
        match = PATH.match(path)
        if match is None or ".." in path.split("/"):
            raise FixNotWritten(f"{path!r} is not a path under services/{plan.target}/src/main or src/test")
        if match["service"] != plan.target:
            raise FixNotWritten(f"{path} belongs to another service than {plan.target}")
        if plan.action == "CONFIG_FIX_PR" and not (match["part"] == "main" and match["rest"].startswith("resources/")):
            raise FixNotWritten(f"{path}: a configuration fix changes only src/main/resources")
        current = out.get(path, read.get(path))
        if edit.search == "":
            if path in listed and path not in out:
                raise FixNotWritten(f"{path} exists already: an edit to it needs a search text")
            content = edit.replace
        else:
            if current is None:
                raise FixNotWritten(f"{path} wasn't shown to you: only the files shown can be edited")
            found = current.count(edit.search)
            if found != 1:
                where = "isn't in" if found == 0 else f"occurs {found} times in"
                raise FixNotWritten(
                    f"the search text of an edit to {path} {where} the file: {clip(edit.search, 120)!r}"
                )
            content = current.replace(edit.search, edit.replace, 1)
        if len(content.encode()) > MAX_FILE_BYTES or "\0" in content:
            raise FixNotWritten(f"{path} would be over {MAX_FILE_BYTES // 1000} KB, or not text")
        out[path] = content
    changed = {path: text for path, text in out.items() if text != read.get(path)}
    if not changed:
        raise FixNotWritten("the edits change nothing")
    if len(changed) > MAX_FILES:
        raise FixNotWritten(f"{len(changed)} files: at most {MAX_FILES}")
    return changed


def _brief(state: IncidentState, plan: RemediationPlan) -> str:
    root = state.root_cause
    assert root is not None  # write() checked
    cited = {e.data_ref: e for e in state.evidence}
    lines = [
        f"Incident {state.incident_id}. Diagnosis: {root.statement}",
        f"Service: {root.root_service}; category: {root.category}; confidence {root.confidence:.2f}.",
        f"Approved plan: {plan.action} on {plan.target}. {plan.rationale}",
        "Evidence it rests on:",
    ]
    for ref in root.supporting[:EVIDENCE_ITEMS]:
        item = cited.get(ref)
        if item is not None:
            lines.append(f"- {ref} ({item.source}): {item.summary}")
            if item.detail:
                lines.append(f"  {clip(item.detail, EVIDENCE_CHARS)}")
    if state.fix_note:
        lines += [
            "",
            f"A first attempt failed in the sandbox. What it changed and what the tests said:\n{state.fix_note}",
        ]
    return "\n".join(lines)


def _body(state: IncidentState, plan: RemediationPlan, explanation: str) -> str:
    root = state.root_cause
    assert root is not None
    approval = next((e.summary for e in reversed(state.timeline) if e.step == "human_approval"), "")
    who = approval.split(": ", 1)[0] if approval.startswith("approved by ") else "approved"
    return clip(
        f"{clip(explanation.strip(), 4000)}\n\n"
        f"**Incident:** `{state.incident_id}`\n"
        f"**Diagnosis:** {root.statement} ({root.category}, confidence {root.confidence:.2f})\n"
        f"**Plan:** {plan.action} on {plan.target}, {who}\n\n"
        "Written by OpsPilot's agent from its diagnosis: review it as you would a stranger's change. Nothing merges it "
        "automatically.",
        19_000,  # the executor allows 20 000 and adds the sandbox's summary below
    )


def _diff(read: Mapping[str, str], changed: Mapping[str, str]) -> str:
    """What an attempt changed, as a unified diff (clipped): what a second attempt is shown of the first."""
    lines: list[str] = []
    for path, text in sorted(changed.items()):
        before = read.get(path, "")
        lines += difflib.unified_diff(
            before.splitlines(), text.splitlines(), f"a/{path}", f"b/{path}", n=2, lineterm=""
        )
    return clip("\n".join(lines), NOTE_CHARS // 2)


def fixer_from_env(env: Mapping[str, str], llm: Guarded | None) -> Fixer | None:
    """With a model, the sandbox's commit (FIX_SOURCE_COMMIT; the chart sets the executor's) and the repository;
    else None, and an approved fix plan goes to a human."""
    commit = env.get("FIX_SOURCE_COMMIT", "").strip()
    if llm is None or not commit or not env.get("GITHUB_REPOSITORY"):
        return None
    from mcp_servers.github import github_http

    return Fixer(llm, GitHubSource(github_http(env), commit))


def note(draft_diff: str, summary: str) -> str:
    """What a second attempt is told: the first one's diff and the sandbox's words about it."""
    return clip(f"{draft_diff}\n\nThe sandbox:\n{summary}", NOTE_CHARS)
