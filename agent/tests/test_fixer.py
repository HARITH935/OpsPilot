"""Fix pull requests, the agent's side (10.4, ADR 0033): the fixer's two questions and its edits, then the whole path
from an admin's yes to a pull request: `execute` writes the fix and starts the sandbox, `verify_fix` waits for its
tests, one more attempt if they fail. The model is a script, the source and the executor are fakes; our HTTP client
against the real executor app is at the end. The executor's own side is tests/test_fixes.py.
"""

from __future__ import annotations

import base64
import json
import socket
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import uvicorn
from conftest import T0, make_alert
from langgraph.checkpoint.memory import InMemorySaver
from test_consumer import FakePublisher
from test_execution import INC, Bomb, FakeExecutor, approve, check, claim, diagnose, evidence
from test_executor import TOKEN
from test_fixes import CACHE, CACHE_TEST, PASSED_LOG, SANDBOX, TARGETS, FakeGitHub, FakeKube
from test_reasoning import Scripted

from app.consumer import Handler
from app.execution import fix_id
from app.executor_client import ExecutorUnavailable, FixDraft, FixRun, HttpExecutor
from app.fixer import EDIT_TOKENS, Edit, Fixer, FixNotWritten, GitHubSource, apply, fixer_from_env
from app.graph import build_graph, config, current, run_alert, serializer, waiting_at
from app.investigation import Context
from app.llm import Guarded, LlmUnavailable, MemoryLedger
from app.main import metrics_text
from app.recovery import FIX_DEADLINE
from app.remediation import plan_id
from app.state import Hypothesis, IncidentState, RemediationPlan, TimelineEntry
from app.store import MemoryStore
from executor.main import create_app
from mcp_servers.common import Fetched

SERVICE = "inventory-service"
CACHE_TEXT = "class LocalProductCache {\n    private final Map<String, Product> all = new HashMap<>();\n}\n"
TEST_TEXT = "class LocalProductCacheTest {\n}\n"
README = "services/inventory-service/src/main/resources/application.yml"
FILES = {CACHE: CACHE_TEXT, CACHE_TEST: TEST_TEXT, README: "spring:\n  application:\n    name: inventory-service\n"}
PR = "https://github.com/HARITH935/OpsPilot/pull/150"


def fix_plan(action: str = "CODE_FIX_PR") -> RemediationPlan:
    return RemediationPlan(action=action, target=SERVICE, params={}, risk="low", rationale="code_bug: only a fix lasts")  # type: ignore[arg-type]


def root() -> Hypothesis:
    return claim(SERVICE, "code_bug")


def incident(note: str = "", action: str = "CODE_FIX_PR") -> IncidentState:
    item = evidence().model_copy(update={"detail": '{"error": "OutOfMemoryError in LocalProductCache.put"}'})
    return IncidentState(
        incident_id=INC,
        status="diagnosed",
        root_cause=root(),
        evidence=[item],
        plan=fix_plan(action),
        approval="approved",
        fix_note=note,
        timeline=[TimelineEntry(at=T0, step="human_approval", summary="approved by github:alice: CODE_FIX_PR x")],
    )


class FakeSource:
    commit = "c0ffee" * 6 + "c0ff"

    def __init__(self, files: dict[str, str] | None = None) -> None:
        self.files = dict(FILES if files is None else files)
        self.read_paths: list[str] = []

    def paths(self, service: str) -> list[str]:
        return sorted(p for p in self.files if p.startswith(f"services/{service}/src/"))

    def read(self, path: str) -> str:
        self.read_paths.append(path)
        return self.files[path]


def fixer(*script: Any, source: FakeSource | None = None) -> tuple[Fixer, Scripted]:
    model = Scripted(*script)
    return Fixer(Guarded(model, MemoryLedger()), source or FakeSource()), model


PICK = {"files": [CACHE, CACHE_TEST, "services/inventory-service/src/main/java/Nowhere.java"]}
GOOD = {
    "title": "fix(inventory): a bounded product cache",
    "explanation": "The cache kept every product it ever saw.",
    "edits": [
        {"path": CACHE, "search": "new HashMap<>()", "replace": "new BoundedMap<>(1000)"},
        {"path": CACHE_TEST, "search": "{\n}", "replace": "{\n    @Test void keepsOnlyWhatIsUsed() {}\n}"},
    ],
}


# ── The fixer ────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_the_fixer_picks_files_reads_them_and_applies_its_edits() -> None:
    write, model = fixer(PICK, GOOD)
    draft = write.write(incident())
    assert draft.files == {
        CACHE: CACHE_TEXT.replace("new HashMap<>()", "new BoundedMap<>(1000)"),
        CACHE_TEST: "class LocalProductCacheTest {\n    @Test void keepsOnlyWhatIsUsed() {}\n}\n",
    }
    assert draft.title == "fix(inventory): a bounded product cache" and draft.tokens == 2_000
    assert draft.body.startswith("The cache kept every product it ever saw.")
    assert "**Plan:** CODE_FIX_PR on inventory-service, approved by github:alice" in draft.body
    assert "Nothing merges it automatically" in draft.body
    assert "+    private final Map<String, Product> all = new BoundedMap<>(1000);" in draft.diff
    files, edits = model.asked
    assert (files.purpose, edits.purpose, edits.max_output) == ("fix_files", "fix_edits", EDIT_TOKENS)
    assert all(path in files.prompt for path in FILES) and "OutOfMemoryError in LocalProductCache.put" in files.prompt
    assert f"=== {CACHE} ===\n{CACHE_TEXT}" in edits.prompt and README in edits.prompt  # the others: named, not shown
    assert README not in [p for p in FILES if f"=== {p} ===" in edits.prompt]


def test_edits_that_dont_fit_are_sent_back_once_with_the_reason() -> None:
    wrong = {**GOOD, "edits": [{"path": CACHE, "search": "new TreeMap<>()", "replace": "x"}]}
    write, model = fixer(PICK, wrong, GOOD)
    assert write.write(incident()).tokens == 3_000
    assert "Your previous edits didn't apply: the search text of an edit to" in model.asked[2].prompt
    assert "isn't in the file" in model.asked[2].prompt

    write, _ = fixer(PICK, wrong, wrong)
    with pytest.raises(FixNotWritten, match="didn't apply twice") as e:
        write.write(incident())
    assert e.value.tokens == 3_000  # what was spent is still counted


def test_a_second_attempt_is_told_what_the_first_changed_and_what_failed() -> None:
    write, model = fixer(PICK, GOOD)
    write.write(incident(note="--- a/x\n+++ b/x\n\nThe sandbox:\nLocalProductCacheTest.keepsOnlyWhatIsUsed:88 failed"))
    for request in model.asked:
        assert "A first attempt failed in the sandbox" in request.prompt and "keepsOnlyWhatIsUsed:88" in request.prompt


def test_no_answer_or_no_file_is_no_fix() -> None:
    write, _ = fixer(LlmUnavailable("Gemini answered 503: busy"))
    with pytest.raises(FixNotWritten, match="no answer from the model: Gemini answered 503"):
        write.write(incident())
    write, _ = fixer({"files": ["pom.xml"]})
    with pytest.raises(FixNotWritten, match="picked no file of the list") as e:
        write.write(incident())
    assert e.value.tokens == 1_000
    write, _ = fixer(source=FakeSource({}))
    with pytest.raises(FixNotWritten, match="no source files of inventory-service"):
        write.write(incident())


def test_switched_off_the_fixer_asks_nothing() -> None:
    model = Scripted()
    write = Fixer(Guarded(model, MemoryLedger(), kill_switch=True), FakeSource())
    with pytest.raises(FixNotWritten, match="LLM_KILL_SWITCH"):
        write.write(incident())
    assert model.asked == []


NEW = "services/inventory-service/src/main/resources/db/migration/V4__index.sql"


@pytest.mark.parametrize(
    ("edit", "reason"),
    [
        (Edit("services/order-service/src/main/java/A.java", "", "x"), "belongs to another service"),
        (Edit("services/inventory-service/pom.xml", "", "x"), "is not a path under"),
        (Edit("services/inventory-service/src/main/../../../x/A.java", "", "x"), "is not a path under"),
        (Edit(README, "", "x"), "exists already: an edit to it needs a search text"),
        (Edit("services/inventory-service/src/main/java/Other.java", "a", "b"), "wasn't shown to you"),
        (Edit(CACHE, "HashMap", "TreeMap"), "occurs 2 times in the file"),
        (Edit(CACHE, "new HashMap<>()", "new HashMap<>()"), "the edits change nothing"),
        (Edit(NEW, "", "x\0y"), "or not text"),
    ],
)
def test_an_edit_is_checked_as_the_executor_will(edit: Edit, reason: str) -> None:
    with pytest.raises(FixNotWritten, match=reason.replace("(", r"\(")):
        apply([edit], {CACHE: CACHE_TEXT.replace("Map<String", "HashMap<String")}, set(FILES), fix_plan())


def test_a_new_file_and_a_config_fix() -> None:
    made = apply([Edit(NEW, "", "CREATE INDEX x ON t (c);\n")], {}, set(FILES), fix_plan())
    assert made == {NEW: "CREATE INDEX x ON t (c);\n"}
    with pytest.raises(FixNotWritten, match="a configuration fix changes only src/main/resources"):
        apply([Edit(CACHE, "HashMap", "TreeMap")], {CACHE: CACHE_TEXT}, set(FILES), fix_plan("CONFIG_FIX_PR"))
    with pytest.raises(FixNotWritten, match="there are no edits"):
        apply([], {}, set(FILES), fix_plan())


class FakeHttp:
    def __init__(self, answers: dict[str, tuple[int, object]]) -> None:
        self.answers = answers
        self.asked: list[tuple[str, dict[str, str]]] = []

    def get(self, path: str, params: Any = None, *, timeout: float = 8.0) -> Fetched:
        self.asked.append((path, dict(params or {})))
        status, body = self.answers[path]
        return Fetched(status, json.dumps(body))


def test_the_source_is_read_from_github_at_the_sandboxs_commit() -> None:
    commit = FakeSource.commit
    tree = {"tree": [{"path": CACHE, "type": "blob"}, {"path": "services/inventory-service/src", "type": "tree"}]}
    tree["tree"].append({"path": "services/order-service/src/main/java/A.java", "type": "blob"})
    fault = "services/inventory-service/src/test/java/LeakyCacheFaultTest.java"  # names the fault: never shown
    tree["tree"].append({"path": fault, "type": "blob"})
    content = {"type": "file", "encoding": "base64", "content": base64.b64encode(CACHE_TEXT.encode()).decode()}
    binary = {"type": "file", "encoding": "base64", "content": base64.b64encode(b"\x00\x01").decode()}
    http = FakeHttp(
        {
            f"/git/trees/{commit}": (200, tree),
            f"/contents/{CACHE}": (200, content),
            "/contents/b.bin": (200, binary),
            "/contents/gone": (404, {"message": "Not Found"}),
        }
    )
    source = GitHubSource(http, commit)
    assert source.paths(SERVICE) == [CACHE] and source.paths("order-service") == [
        "services/order-service/src/main/java/A.java"
    ]
    assert source.read(CACHE) == CACHE_TEXT
    assert http.asked[:2] == [(f"/git/trees/{commit}", {"recursive": "1"}), (f"/contents/{CACHE}", {"ref": commit})]
    assert len([a for a in http.asked if a[0].startswith("/git/trees")]) == 1  # the tree once, for every service
    with pytest.raises(FixNotWritten, match="binary"):
        source.read("b.bin")
    with pytest.raises(FixNotWritten, match="couldn't be read: GitHub answered 404"):
        source.read("gone")


def test_the_fixer_needs_a_model_the_sandboxs_commit_and_the_repository() -> None:
    llm = Guarded(Scripted(), MemoryLedger())
    env = {"FIX_SOURCE_COMMIT": FakeSource.commit, "GITHUB_REPOSITORY": "HARITH935/OpsPilot"}
    assert isinstance(fixer_from_env(env, llm), Fixer)
    assert fixer_from_env(env, None) is None
    assert fixer_from_env({**env, "FIX_SOURCE_COMMIT": " "}, llm) is None
    assert fixer_from_env({"FIX_SOURCE_COMMIT": FakeSource.commit}, llm) is None


def test_a_retry_has_its_own_id_at_the_executor() -> None:
    plan = fix_plan()
    assert fix_id(plan, 1) == plan_id(plan) and fix_id(plan, 2) != fix_id(plan, 1)
    assert fix_id(plan, 2) == fix_id(plan, 2) and len(fix_id(plan, 2)) == 12 and int(fix_id(plan, 2), 16) >= 0


# ── From an admin's yes to a pull request ────────────────────────────────────────────────────────────────────────────
DRAFT = FixDraft("fix(inventory): a bounded product cache", "body", {CACHE: "fixed"}, 2_000, "--- a/x\n+++ b/x")


class FixExecutor(FakeExecutor):
    def __init__(self) -> None:
        super().__init__()
        self.started: list[tuple[str, str, str, FixDraft]] = []
        self.runs: dict[str, FixRun] = {}
        self.refuse = ""
        self.down = False

    def start_fix(self, incident_id: str, fix_id: str, plan: RemediationPlan, draft: FixDraft) -> FixRun:
        self.started.append((incident_id, fix_id, plan.action, draft))
        if self.refuse:
            return FixRun("refused", self.refuse)
        return self.runs.setdefault(fix_id, FixRun("testing", "the sandbox builds and tests the fix"))

    def fix(self, fix_id: str) -> FixRun:
        if self.down:
            raise ExecutorUnavailable("the executor is unreachable: refused")
        return self.runs[fix_id]


class ScriptedFixer:
    def __init__(self, *outcomes: FixDraft | FixNotWritten) -> None:
        self.outcomes = list(outcomes)
        self.notes: list[str] = []

    def write(self, state: IncidentState) -> FixDraft:
        self.notes.append(state.fix_note)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, FixNotWritten):
            raise outcome
        return outcome


@pytest.fixture
def executor() -> FixExecutor:
    return FixExecutor()


def fix_handler(executor: FixExecutor, *outcomes: FixDraft | FixNotWritten) -> Handler:
    handler = Handler(
        store=MemoryStore(),
        graph=build_graph(InMemorySaver(serde=serializer())),
        publisher=FakePublisher(),
        executor=executor,
        fixer=ScriptedFixer(*outcomes),  # type: ignore[arg-type]
    )
    diagnose(handler, root())
    approve(handler)
    return handler


def steps(handler: Handler) -> list[str]:
    return [e.step for e in current(handler.graph, INC).timeline]


def test_an_approved_fix_is_written_tested_and_opened_as_a_pull_request(executor: FixExecutor) -> None:
    handler = fix_handler(executor, DRAFT)
    assert waiting_at(handler.graph, INC) == ("execute",) and executor.started == []
    now = datetime.now(UTC)
    assert handler.remediate(INC, check(executor), now) is False
    state = current(handler.graph, INC)
    assert state.plan is not None
    first = plan_id(state.plan)
    assert executor.started == [(INC, first, "CODE_FIX_PR", DRAFT)] and waiting_at(handler.graph, INC) == (
        "verify_fix",
    )
    assert (state.fix_attempts, state.fix_id, state.token_usage) == (1, first, 2_000)
    assert state.timeline[-1].summary.startswith(f'fix {first} (attempt 1 of 2): "fix(inventory): a bounded product')
    assert handler.remediate(INC, check(executor), now + timedelta(minutes=5)) is False  # still testing
    executor.runs[first] = FixRun("opened", "Tests run: 41, Failures: 0", PR)
    assert handler.remediate(INC, check(executor), now + timedelta(minutes=6)) is True
    done = current(handler.graph, INC)
    assert (done.status, done.recovered, done.fix_passed, done.pull_request) == ("escalated", False, True, PR)
    assert steps(handler)[-3:] == ["execute", "verify_fix", "postmortem"]
    assert f"**Outcome:** escalated: a tested fix waits for a human's review ({PR})" in done.postmortem
    assert f"- {PR}: Review the pull request" in done.postmortem
    assert handler.counters.remediations["fix_started"] == 1 and handler.counters.remediations["fix_passed"] == 1
    assert 'agent_remediations_total{result="fix_passed"} 1' in metrics_text(handler.counters)


def test_a_fix_that_fails_its_tests_is_written_once_more_then_goes_to_a_human(executor: FixExecutor) -> None:
    second = FixDraft("fix(inventory): bound the cache, and its test", "body", {CACHE: "fixed again"}, 3_000, "d2")
    handler = fix_handler(executor, DRAFT, second)
    now = datetime.now(UTC)
    handler.remediate(INC, check(executor), now)
    first = current(handler.graph, INC).fix_id
    executor.runs[first] = FixRun("failed", "LocalProductCacheTest.keepsOnlyWhatIsUsed:88 expected: <150>")
    assert handler.remediate(INC, check(executor), now) is False  # not done: it waits before execute again
    assert waiting_at(handler.graph, INC) == ("execute",)
    handler.remediate(INC, check(executor), now)
    state = current(handler.graph, INC)
    assert state.plan is not None
    retry = fix_id(state.plan, 2)
    assert [s[1] for s in executor.started] == [first, retry] and state.fix_attempts == 2
    told = handler.fixer.notes[1]  # type: ignore[union-attr]
    assert told.startswith("--- a/x\n+++ b/x") and "keepsOnlyWhatIsUsed:88" in told
    executor.runs[retry] = FixRun("failed", "still failing")
    assert handler.remediate(INC, check(executor), now) is True
    done = current(handler.graph, INC)
    assert (done.status, done.pull_request, done.token_usage) == ("escalated", "", 5_000)
    assert "the fix failed its tests again; a human takes over: still failing" in done.timeline[-2].summary
    assert "**Outcome:** escalated: CODE_FIX_PR inventory-service, no fix passed the sandbox's tests" in done.postmortem
    assert done.postmortem.count("- verify fix:") == 2 and "Write the fix by hand" in done.postmortem
    assert handler.counters.remediations["fix_started"] == 2 and handler.counters.remediations["fix_failed"] == 2


def test_no_fix_written_or_no_sandbox_goes_to_a_human_at_once(executor: FixExecutor) -> None:
    handler = fix_handler(executor, FixNotWritten("no answer from the model: switched off", tokens=500))
    assert handler.remediate(INC, check(executor), datetime.now(UTC)) is True
    done = current(handler.graph, INC)
    assert (done.status, done.token_usage, executor.started) == ("escalated", 500, [])
    assert "not carried out: no fix written (attempt 1 of 2): no answer from the model" in done.timeline[-2].summary
    assert "**Outcome:** CODE_FIX_PR inventory-service was not carried out" in done.postmortem
    assert handler.counters.remediations["not_carried_out"] == 1

    other = FixExecutor()
    other.refuse = "the executor refused (409): no sandbox here"
    handler = fix_handler(other, DRAFT)
    handler.remediate(INC, check(other), datetime.now(UTC))
    done = current(handler.graph, INC)
    assert done.status == "escalated" and "the sandbox wasn't started: the executor refused (409)" in done.postmortem


def test_without_a_fixer_an_approved_fix_goes_to_a_human(executor: FixExecutor) -> None:
    handler = fix_handler(executor)
    handler.fixer = None
    handler.remediate(INC, check(executor), datetime.now(UTC))
    assert "no executor or no fix writer here" in current(handler.graph, INC).timeline[-2].summary


def test_a_passed_fix_without_a_pull_request_says_where_its_files_are(executor: FixExecutor) -> None:
    handler = fix_handler(executor, DRAFT)
    now = datetime.now(UTC)
    handler.remediate(INC, check(executor), now)
    first = current(handler.graph, INC).fix_id
    executor.runs[first] = FixRun("passed", "No pull request: no GitHub token here")
    handler.remediate(INC, check(executor), now)
    done = current(handler.graph, INC)
    assert done.fix_passed and done.pull_request == ""
    assert "the fix passed its tests but no pull request was opened" in done.postmortem
    assert f"ConfigMap fix-{first} in namespace opspilot-sandbox" in done.postmortem


def test_a_sandbox_that_never_answers_fails_after_the_deadline(executor: FixExecutor) -> None:
    handler = fix_handler(executor, DRAFT, FixNotWritten("busy"))
    handler.remediate(INC, check(executor), datetime.now(UTC))
    started = current(handler.graph, INC).executed_at
    assert started is not None
    executor.down = True
    assert handler.remediate(INC, check(executor), started + timedelta(minutes=10)) is False  # unreachable: wait
    executor.down = False
    assert handler.remediate(INC, check(executor), started + FIX_DEADLINE - timedelta(seconds=1)) is False
    handler.remediate(INC, check(executor), started + FIX_DEADLINE)
    state = current(handler.graph, INC)
    assert "failed its tests (attempt 1 of 2), writing it again: still testing 20 min after the start" in "\n".join(
        e.summary for e in state.timeline
    )


def test_alerts_while_the_fix_is_tested_start_no_look(executor: FixExecutor) -> None:
    handler = fix_handler(executor, DRAFT)
    handler.remediate(INC, check(executor), datetime.now(UTC))
    later = make_alert("e2", SERVICE, at=timedelta(minutes=6))
    run_alert(handler.graph, INC, later, tools=Bomb())  # type: ignore[arg-type]
    assert waiting_at(handler.graph, INC) == ("verify_fix",)
    assert handler.waiting_remediations() == [INC]


def test_a_later_look_that_reaches_the_same_fix_hands_it_to_a_human(executor: FixExecutor) -> None:
    handler = fix_handler(executor, DRAFT)
    now = datetime.now(UTC)
    handler.remediate(INC, check(executor), now)
    executor.runs[current(handler.graph, INC).fix_id] = FixRun("opened", "passed", PR)
    handler.remediate(INC, check(executor), now)
    handler.graph.update_state(config(INC), {"status": "diagnosed", "root_cause": root()}, as_node="conclude")
    handler.graph.invoke(None, config(INC), context=Context())
    state = current(handler.graph, INC)
    assert state.status == "escalated" and len(executor.started) == 1
    assert state.timeline[-1].summary == (
        f"plan unchanged: CODE_FIX_PR inventory-service has its pull request already ({PR}); a human takes over"
    )


# ── Our client and the real executor app ─────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def fix_executor_url() -> Iterator[tuple[str, FakeKube]]:
    kube = FakeKube()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = create_app(kube, TARGETS, TOKEN, sandbox=SANDBOX, github=FakeGitHub(), sandbox_kube=kube)  # type: ignore[arg-type]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.01)
    yield f"http://127.0.0.1:{port}", kube
    server.should_exit = True
    thread.join(timeout=5)


def test_our_client_and_the_executor_agree_on_fixes(fix_executor_url: tuple[str, FakeKube]) -> None:
    url, kube = fix_executor_url
    client = HttpExecutor(url, TOKEN)
    plan = fix_plan()
    fid = "0123456789ab"  # the fake Kubernetes knows this plan's Job (test_fixes.JOB)
    draft = FixDraft("fix(inventory): a bounded product cache", "The leak.", {CACHE: CACHE_TEXT})
    assert client.start_fix("inc-1", fid, plan, draft) == FixRun(
        "testing", "building and testing inventory-service with the fix's 1 file(s) in the sandbox"
    )
    assert client.fix(fid).state == "testing"
    kube.finish("Complete", PASSED_LOG)
    opened = client.fix(fid)
    assert opened.state == "opened" and opened.pull_request.endswith("/pull/140")
    other = FixDraft("t", "b", {"services/payment-service/src/main/java/A.java": "x"})
    refused = client.start_fix("inc-1", "ba9876543210", plan, other)
    assert refused.state == "refused" and refused.summary.startswith("the executor refused (422)")
    assert HttpExecutor(url, "wrong").start_fix("inc-1", fid, plan, draft) == FixRun(
        "refused", "the executor refused (401): no valid token"
    )
    with pytest.raises(ExecutorUnavailable, match="answered 404"):
        client.fix("ffffffffffff")
