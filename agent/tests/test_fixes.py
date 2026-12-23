"""Fix pull requests (step 10.4, ADR 0033): what a fix may change, the sandbox's Job, its states, the pull request.

The executor's side with a fake Kubernetes API, GitHub as a small local HTTP server, and the sandbox's own script
(deploy/sandbox/run.sh) run for real with a fake Maven. The real sandbox, its network rules and RBAC are proven on the
CI cluster by deploy/k3s/sandbox-check.sh.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import socket
import subprocess
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from executor import fixes
from executor.actions import Refused, Targets
from executor.fixes import FixFile, FixRequest, Sandbox
from executor.github import LABEL, FixFiles, GitHubError, UrlGitHub, github_from_env
from executor.kube import KubeError
from executor.main import create_app

RUN_SH = Path(__file__).resolve().parents[2] / "deploy" / "sandbox" / "run.sh"
TARGETS = Targets("opspilot-apps", frozenset({"order-service", "inventory-service"}), frozenset({"redis"}))
SANDBOX = Sandbox("opspilot-sandbox", "opspilot-sandbox:dev-abc", "c0ffee" * 6 + "c0ff")
PLAN = "0123456789ab"
CACHE = "services/inventory-service/src/main/java/com/opspilot/inventory/service/LocalProductCache.java"
CACHE_TEST = "services/inventory-service/src/test/java/com/opspilot/inventory/service/LocalProductCacheTest.java"
JOB = f"/apis/batch/v1/namespaces/opspilot-sandbox/jobs/fix-{PLAN}"
CONFIG = f"/api/v1/namespaces/opspilot-sandbox/configmaps/fix-{PLAN}"
PODS = "/api/v1/namespaces/opspilot-sandbox/pods"


def fix(**change: Any) -> FixRequest:
    fields: dict[str, Any] = {
        "incident_id": "inc-1",
        "plan_id": PLAN,
        "action": "CODE_FIX_PR",
        "target": "inventory-service",
        "title": "fix(inventory): a bounded product cache keyed by sku",
        "body": "The leak in incident inc-1.",
        "files": [FixFile(path=CACHE, content="class LocalProductCache {}\n")],
    }
    return FixRequest(**{**fields, **change})


class FakeKube:
    """Objects by path; create refuses a name that exists (409), as the API server does; pod logs as text."""

    def __init__(self) -> None:
        self.objects: dict[str, dict[str, Any]] = {}
        self.logs: dict[str, str] = {}
        self.created: list[str] = []

    def get(self, path: str, params: dict[str, str] | None = None) -> dict[str, Any] | None:
        if path == PODS:
            want = (params or {})["labelSelector"].split("=", 1)
            items = [
                o
                for p, o in self.objects.items()
                if p.startswith(PODS + "/") and o["metadata"].get("labels", {}).get(want[0]) == want[1]
            ]
            return {"items": copy.deepcopy(items)}
        obj = self.objects.get(path)
        return copy.deepcopy(obj) if obj is not None else None

    def create(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        full = f"{path}/{body['metadata']['name']}"
        if full in self.objects:
            raise KubeError(409, f"{body['kind']} {body['metadata']['name']} already exists")
        self.objects[full] = copy.deepcopy(body)
        self.created.append(full)
        return body

    def text(self, path: str, params: dict[str, str] | None = None) -> str | None:
        return self.logs.get(path)

    def finish(self, outcome: str, log: str, reason: str = "") -> None:
        """The Job ends as Kubernetes would record it, with one pod whose log is `log`."""
        condition = {"type": outcome, "status": "True", **({"reason": reason} if reason else {})}
        self.objects[JOB]["status"] = {"conditions": [condition], "failed" if outcome == "Failed" else "succeeded": 1}
        pod = f"{PODS}/fix-{PLAN}-x1"
        self.objects[pod] = {
            "metadata": {"name": f"fix-{PLAN}-x1", "labels": {"job-name": f"fix-{PLAN}"}},
            "status": {},
        }
        self.logs[pod + "/log"] = log


PASSED_LOG = (
    "[INFO] BUILD SUCCESS\n== sandbox summary\ninventory-service: 1 file(s) from the fix; 9 test class(es) that need "
    "Docker skipped (no Docker here)\nTests run: 41, Failures: 0, Errors: 0, Skipped: 0\nresult: passed\n"
)
FAILED_LOG = (
    "[ERROR] Tests run: 9, Failures: 1\n== sandbox summary\ninventory-service: 1 file(s) from the fix; 9 test "
    "class(es) that need Docker skipped (no Docker here)\nTests run: 41, Failures: 1, Errors: 0, Skipped: 0\n"
    "LocalProductCacheTest.keepsOnlyWhatIsUsed:88 expected: <150> but was: <131072>\nresult: failed\n"
)


class FakeGitHub:
    def __init__(self, existing: str | None = None, fail: GitHubError | None = None) -> None:
        self.existing = existing
        self.fail = fail
        self.opened: list[tuple[str, str, FixFiles]] = []

    def find(self, branch: str) -> str | None:
        if self.fail:
            raise self.fail
        return self.existing

    def open(self, branch: str, base_commit: str, fix: FixFiles) -> tuple[str, str]:
        self.opened.append((branch, base_commit, fix))
        return "https://github.com/HARITH935/OpsPilot/pull/140", ""


# ── What a fix may change ───────────────────────────────────────────────────────────────────────────────────────────
def test_a_fix_inside_its_service_passes_the_check() -> None:
    fixes.check(fix(files=[FixFile(path=CACHE, content="a"), FixFile(path=CACHE_TEST, content="b")]), TARGETS)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"action": "ROLLBACK_DEPLOYMENT"}, "is not a fix"),
        ({"target": "redis"}, "is not a service"),
        ({"target": "payment-service"}, "is not a service"),
        ({"files": [FixFile(path="services/order-service/src/main/java/A.java", content="")]}, "is not in inventory"),
        ({"files": [FixFile(path="services/inventory-service/pom.xml", content="")]}, "src/main or src/test only"),
        ({"files": [FixFile(path=".github/workflows/ci-java.yml", content="")]}, "src/main or src/test only"),
        ({"files": [FixFile(path="services/inventory-service/src/main/../../../x.sh", content="")]}, "only"),
        ({"files": [FixFile(path="services/inventory-service/src/main/a b.java", content="")]}, "only"),
        ({"files": [FixFile(path="services/inventory-service/src/main//A.java", content="")]}, "only"),
        ({"files": [FixFile(path=CACHE, content="a"), FixFile(path=CACHE, content="b")]}, "twice"),
        ({"files": [FixFile(path=CACHE, content="x" * 100_001)]}, "text file of at most"),
        ({"files": [FixFile(path=CACHE, content="a\x00b")]}, "text file of at most"),
        (
            {"files": [FixFile(path=CACHE.replace(".java", f"{i}.java"), content="x" * 90_000) for i in range(4)]},
            "more than 300000",
        ),
        ({"action": "CONFIG_FIX_PR"}, "src/main/resources only"),
    ],
)
def test_anything_else_is_refused_before_the_cluster_is_asked(change: dict[str, Any], reason: str) -> None:
    kube = FakeKube()
    with pytest.raises(Refused, match=reason) as refused:
        fixes.start(kube, SANDBOX, TARGETS, fix(**change))
    assert refused.value.status == 422 and kube.created == []


def test_a_config_fix_may_change_the_services_resources() -> None:
    path = "services/order-service/src/main/resources/application.yml"
    fixes.check(
        fix(action="CONFIG_FIX_PR", target="order-service", files=[FixFile(path=path, content="a: 1\n")]), TARGETS
    )


# ── The sandbox run ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_fix_starts_one_sandbox_job_with_its_files_in_a_config_map() -> None:
    kube = FakeKube()
    request = fix(files=[FixFile(path=CACHE, content="new cache"), FixFile(path=CACHE_TEST, content="new test")])
    started, new = fixes.start(kube, SANDBOX, TARGETS, request)
    assert (started.state, new) == ("testing", True) and kube.created == [CONFIG, JOB]
    data = kube.objects[CONFIG]["data"]
    assert (data["f0"], data["f1"]) == ("new cache", "new test")
    assert data["paths"] == f"f0 {CACHE}\nf1 {CACHE_TEST}\n"
    assert (data["incident"], data["title"]) == ("inc-1", request.title)


def test_the_sandbox_job_is_locked_down() -> None:
    job = fixes.job(SANDBOX, f"fix-{PLAN}", "inventory-service")
    spec, pod = job["spec"], job["spec"]["template"]["spec"]
    container = pod["containers"][0]
    assert (spec["backoffLimit"], spec["activeDeadlineSeconds"], spec["ttlSecondsAfterFinished"]) == (0, 900, 3600)
    assert pod["automountServiceAccountToken"] is False and pod["restartPolicy"] == "Never"
    assert pod["securityContext"]["runAsNonRoot"] is True
    assert container["securityContext"]["allowPrivilegeEscalation"] is False
    assert container["securityContext"]["capabilities"] == {"drop": ["ALL"]}
    assert (container["image"], container["args"]) == (SANDBOX.image, ["inventory-service"])
    assert container["resources"]["limits"]["memory"] == "2560Mi"
    assert pod["volumes"] == [{"name": "patch", "configMap": {"name": f"fix-{PLAN}"}}]
    assert job["metadata"]["namespace"] == "opspilot-sandbox"


def test_the_same_plan_twice_starts_one_job() -> None:
    kube = FakeKube()
    fixes.start(kube, SANDBOX, TARGETS, fix())
    again, new = fixes.start(kube, SANDBOX, TARGETS, fix())
    assert (again.state, new) == ("testing", False) and kube.created == [CONFIG, JOB]


def test_a_config_map_left_by_an_earlier_try_still_gets_its_job() -> None:
    kube = FakeKube()
    kube.objects[CONFIG] = fixes.config_map(SANDBOX, f"fix-{PLAN}", fix())
    fixes.start(kube, SANDBOX, TARGETS, fix())
    assert kube.created == [JOB]


def test_while_it_runs_the_fix_is_testing() -> None:
    kube = FakeKube()
    fixes.start(kube, SANDBOX, TARGETS, fix())
    assert fixes.state(kube, SANDBOX, PLAN, None).state == "testing"


def test_a_failed_fix_reports_the_sandboxs_summary() -> None:
    kube = FakeKube()
    fixes.start(kube, SANDBOX, TARGETS, fix())
    kube.finish("Failed", FAILED_LOG)
    status = fixes.state(kube, SANDBOX, PLAN, FakeGitHub())
    assert status.state == "failed" and status.pull_request is None
    assert status.summary.startswith("inventory-service: 1 file(s)") and "keepsOnlyWhatIsUsed:88" in status.summary
    assert "[ERROR] Tests run: 9" not in status.summary  # only what follows the marker


def test_a_build_stopped_by_the_deadline_says_so() -> None:
    kube = FakeKube()
    fixes.start(kube, SANDBOX, TARGETS, fix())
    kube.finish("Failed", "[INFO] Building inventory-service\n", reason="DeadlineExceeded")
    kube.objects[f"{PODS}/fix-{PLAN}-x1"]["status"] = {
        "containerStatuses": [{"state": {"terminated": {"reason": "Error", "exitCode": 143}}}]
    }
    status = fixes.state(kube, SANDBOX, PLAN, None)
    assert (
        status.summary
        == "stopped after 15 min without an answer. the sandbox stopped before its summary: Error (exit 143)"
    )


def test_a_passed_fix_without_a_token_is_tested_and_left_to_a_human() -> None:
    kube = FakeKube()
    fixes.start(kube, SANDBOX, TARGETS, fix())
    kube.finish("Complete", PASSED_LOG)
    status = fixes.state(kube, SANDBOX, PLAN, None)
    assert status.state == "passed" and status.summary.endswith("result: passed. No pull request: no GitHub token here")


def test_a_passed_fix_becomes_a_pull_request_from_the_sandboxs_commit() -> None:
    kube = FakeKube()
    fixes.start(kube, SANDBOX, TARGETS, fix(incident_id="inc:7"))
    kube.finish("Complete", PASSED_LOG)
    github = FakeGitHub()
    status = fixes.state(kube, SANDBOX, PLAN, github)
    assert (status.state, status.pull_request) == ("opened", "https://github.com/HARITH935/OpsPilot/pull/140")
    branch, base, opened = github.opened[0]
    assert (branch, base) == ("opspilot/fix-inc-7", SANDBOX.source_commit)  # ":" can't be in a branch name
    assert opened.files == {CACHE: "class LocalProductCache {}\n"} and opened.title == fix().title
    assert "Tested in OpsPilot's sandbox" in opened.body and "Tests run: 41, Failures: 0" in opened.body


def test_a_pull_request_already_open_is_not_opened_again() -> None:
    kube = FakeKube()
    fixes.start(kube, SANDBOX, TARGETS, fix())
    kube.finish("Complete", PASSED_LOG)
    github = FakeGitHub(existing="https://github.com/HARITH935/OpsPilot/pull/140")
    assert fixes.state(kube, SANDBOX, PLAN, github).pull_request == github.existing and github.opened == []


def test_github_refusing_leaves_it_passed_to_try_again() -> None:
    kube = FakeKube()
    fixes.start(kube, SANDBOX, TARGETS, fix())
    kube.finish("Complete", PASSED_LOG)
    status = fixes.state(kube, SANDBOX, PLAN, FakeGitHub(fail=GitHubError(403, "Resource not accessible")))
    assert status.state == "passed" and status.summary.endswith(
        "GitHub refused the pull request (403: Resource not accessible)"
    )


def test_asking_about_a_plan_without_a_fix_is_refused() -> None:
    with pytest.raises(Refused, match="no fix was started"):
        fixes.state(FakeKube(), SANDBOX, PLAN, None)


def test_the_sandbox_comes_from_the_environment() -> None:
    assert Sandbox.from_env({}) is None
    env = {"EXECUTOR_SANDBOX_IMAGE": "img:1", "EXECUTOR_SOURCE_COMMIT": "abc"}
    assert Sandbox.from_env(env) == Sandbox("opspilot-sandbox", "img:1", "abc")
    assert github_from_env({"EXECUTOR_GITHUB_TOKEN": " "}) is None


# ── GitHub, as a local server ───────────────────────────────────────────────────────────────────────────────────────
class GitHubStandIn(BaseHTTPRequestHandler):
    """Answers the calls UrlGitHub makes; `routes` maps "METHOD path" to (status, body); requests are recorded."""

    routes: dict[str, tuple[int, object]] = {}
    seen: list[tuple[str, str, dict[str, Any] | None, str]] = []

    def _answer(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        path = self.path.split("?")[0]
        self.seen.append((self.command, self.path, body, self.headers.get("Authorization", "")))
        status, answer = self.routes.get(f"{self.command} {path}", (404, {"message": "Not Found"}))
        raw = json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST = _answer  # noqa: N815

    def log_message(self, *args: object) -> None:  # quiet
        pass


@pytest.fixture
def github() -> Iterator[tuple[UrlGitHub, type[GitHubStandIn]]]:
    GitHubStandIn.seen = []
    repo = "/repos/HARITH935/OpsPilot"
    GitHubStandIn.routes = {
        f"GET {repo}/pulls": (200, []),
        f"GET {repo}/git/commits/base1": (200, {"sha": "base1", "tree": {"sha": "tree0"}}),
        f"POST {repo}/git/trees": (201, {"sha": "tree1"}),
        f"POST {repo}/git/commits": (201, {"sha": "commit1"}),
        f"POST {repo}/git/refs": (201, {"ref": "refs/heads/opspilot/fix-inc-1"}),
        f"POST {repo}/pulls": (201, {"html_url": "https://github.com/HARITH935/OpsPilot/pull/140", "number": 140}),
        f"POST {repo}/issues/140/labels": (200, [{"name": LABEL}]),
    }
    server = ThreadingHTTPServer(("127.0.0.1", 0), GitHubStandIn)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield (
            UrlGitHub("secret-token", "HARITH935/OpsPilot", api=f"http://127.0.0.1:{server.server_port}"),
            GitHubStandIn,
        )
    finally:
        server.shutdown()


def test_a_pull_request_is_a_commit_of_the_files_on_the_base_a_branch_and_a_label(
    github: tuple[UrlGitHub, type[GitHubStandIn]],
) -> None:
    client, seen = github
    url, note = client.open("opspilot/fix-inc-1", "base1", FixFiles({CACHE: "new"}, "fix(inventory): x", "why"))
    assert (url, note) == ("https://github.com/HARITH935/OpsPilot/pull/140", "")
    calls = [(m, p.split("?")[0].removeprefix("/repos/HARITH935/OpsPilot"), b) for m, p, b, _ in seen.seen]
    assert [c[:2] for c in calls] == [
        ("GET", "/git/commits/base1"),
        ("POST", "/git/trees"),
        ("POST", "/git/commits"),
        ("POST", "/git/refs"),
        ("POST", "/pulls"),
        ("POST", "/issues/140/labels"),
    ]
    assert calls[1][2] == {
        "base_tree": "tree0",
        "tree": [{"path": CACHE, "mode": "100644", "type": "blob", "content": "new"}],
    }
    assert calls[2][2] == {"message": "fix(inventory): x", "tree": "tree1", "parents": ["base1"]}
    assert calls[3][2] == {"ref": "refs/heads/opspilot/fix-inc-1", "sha": "commit1"}
    assert calls[4][2] == {"title": "fix(inventory): x", "head": "opspilot/fix-inc-1", "base": "main", "body": "why"}
    assert calls[5][2] == {"labels": [LABEL]}
    assert {auth for *_, auth in seen.seen} == {"Bearer secret-token"}
    assert not any(m == "PUT" or p.endswith("/merge") for m, p, *_ in seen.seen)  # never merged


def test_a_branch_left_by_an_earlier_try_is_used_and_a_missing_label_only_noted(
    github: tuple[UrlGitHub, type[GitHubStandIn]],
) -> None:
    client, stand_in = github
    repo = "/repos/HARITH935/OpsPilot"
    stand_in.routes[f"POST {repo}/git/refs"] = (422, {"message": "Reference already exists"})
    stand_in.routes[f"POST {repo}/issues/140/labels"] = (403, {"message": "Resource not accessible by integration"})
    url, note = client.open("opspilot/fix-inc-1", "base1", FixFiles({CACHE: "new"}, "t", "b"))
    assert (
        url.endswith("/pull/140")
        and note == f"the label {LABEL} couldn't be added (403: Resource not accessible by integration)"
    )


def test_finding_an_open_pull_request_and_githubs_refusals(github: tuple[UrlGitHub, type[GitHubStandIn]]) -> None:
    client, stand_in = github
    repo = "/repos/HARITH935/OpsPilot"
    assert client.find("opspilot/fix-inc-1") is None
    assert "head=HARITH935%3Aopspilot%2Ffix-inc-1" in stand_in.seen[-1][1] and "state=all" in stand_in.seen[-1][1]
    stand_in.routes[f"GET {repo}/pulls"] = (200, [{"html_url": "https://github.com/HARITH935/OpsPilot/pull/9"}])
    assert client.find("opspilot/fix-inc-1") == "https://github.com/HARITH935/OpsPilot/pull/9"
    stand_in.routes[f"POST {repo}/git/trees"] = (
        422,
        {"message": "Validation Failed", "errors": [{"message": "bad path"}]},
    )
    with pytest.raises(GitHubError, match="Validation Failed: bad path") as refused:
        client.open("b", "base1", FixFiles({CACHE: "x"}, "t", "b"))
    assert refused.value.status == 422 and "secret-token" not in str(refused.value)


def test_a_github_client_needs_a_token_and_an_owner_slash_name() -> None:
    with pytest.raises(ValueError, match="no GitHub token"):
        UrlGitHub("", "HARITH935/OpsPilot")
    for bad in ("../evil", "HARITH935/..", "HARITH935/.", "a/b/c", "HARITH935", "own er/x"):
        with pytest.raises(ValueError, match="owner/name"):
            UrlGitHub("t", bad)
    assert UrlGitHub("t", "HARITH935/OpsPilot.v2_x") is not None


# ── The HTTP endpoints ──────────────────────────────────────────────────────────────────────────────────────────────
TOKEN = "executor-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def endpoints(kube: FakeKube, sandbox: Sandbox | None = SANDBOX, github: FakeGitHub | None = None) -> TestClient:
    return TestClient(create_app(kube, TARGETS, TOKEN, sandbox=sandbox, github=github, sandbox_kube=kube))  # type: ignore[arg-type]


def test_the_fix_endpoints() -> None:
    kube = FakeKube()
    client = endpoints(kube, github=FakeGitHub())
    body = fix().model_dump()
    assert client.post("/fixes", json=body).status_code == 401
    started = client.post("/fixes", json=body, headers=AUTH)
    assert started.status_code == 202 and started.json()["state"] == "testing"
    assert client.get(f"/fixes/{PLAN}", headers=AUTH).json()["state"] == "testing"
    assert client.post("/fixes", json=body, headers=AUTH).json()["state"] == "testing"  # asked again: nothing new
    kube.finish("Complete", PASSED_LOG)
    opened = client.get(f"/fixes/{PLAN}", headers=AUTH).json()
    assert opened["state"] == "opened" and opened["pull_request"].endswith("/pull/140")
    assert client.get("/fixes/ffffffffffff", headers=AUTH).status_code == 404
    assert client.get("/fixes/not-a-plan", headers=AUTH).status_code == 422
    refused = client.post("/fixes", json={**body, "target": "payment-service"}, headers=AUTH)
    assert refused.status_code == 422 and "not a service" in refused.json()["detail"]
    many = {**body, "files": [{"path": CACHE, "content": ""}] * 11}
    assert client.post("/fixes", json=many, headers=AUTH).status_code == 422
    metrics = client.get("/metrics").text
    assert 'executor_actions_total{action="CODE_FIX_PR",result="started"} 1' in metrics
    assert 'executor_actions_total{action="CODE_FIX_PR",result="asked_again"} 1' in metrics
    assert 'executor_actions_total{action="CODE_FIX_PR",result="refused"} 1' in metrics


def test_without_a_sandbox_fixes_are_refused() -> None:
    client = endpoints(FakeKube(), sandbox=None)
    answer = client.post("/fixes", json=fix().model_dump(), headers=AUTH)
    assert answer.status_code == 409 and "no sandbox here" in answer.json()["detail"]


# ── The sandbox's own script, with a fake Maven ──────────────────────────────────────────────────────────────────────
MAVEN_PASSED = """[INFO] Reactor Build Order:
[INFO] Tests run: 3, Failures: 0, Errors: 0, Skipped: 0, Time elapsed: 0.2 s - in com.opspilot.inventory.XTest
[INFO] Tests run: 12, Failures: 0, Errors: 0, Skipped: 0
[INFO] Tests run: 41, Failures: 0, Errors: 0, Skipped: 0
[INFO] BUILD SUCCESS
"""
MAVEN_FAILED = """[ERROR] Tests run: 4, Failures: 2, Errors: 0, Skipped: 0, Time elapsed: 0.06 s <<< FAILURE! -- in X
[ERROR] com.opspilot.inventory.service.LocalProductCacheTest.bug1 -- Time elapsed: 0.028 s <<< FAILURE!
[INFO] Results:
[INFO]
[ERROR] Failures:
[ERROR]   LocalProductCacheTest.bug1EveryKeyHoldsTheTime:62
Expecting an empty Optional but was containing value: ProductResponse[sku=SKU-1]
[ERROR]   LocalProductCacheTest.bug2EachEntryKeepsAWhole128KbBuffer:87
expected: 13107200L
 but was: 131072L
[INFO]
[ERROR] Tests run: 78, Failures: 2, Errors: 0, Skipped: 0
[INFO] Reactor Summary:
[ERROR] Failures:
[ERROR]   LocalProductCacheTest.bug1EveryKeyHoldsTheTime:62
[ERROR] Tests run: 78, Failures: 2, Errors: 0, Skipped: 0
[ERROR] BUILD FAILURE
[ERROR] Failed to execute goal org.apache.maven.plugins:maven-surefire-plugin:3.5.6:test (default-test): failures.
[ERROR] See /src/inventory-service/target/surefire-reports for the individual test results.
[ERROR] -> [Help 1]
[ERROR]
[ERROR] To see the full stack trace of the errors, re-run Maven with the -e switch.
"""
MAVEN_COMPILE_ERROR = """[INFO] Compiling 30 source files
[ERROR] COMPILATION ERROR :
[ERROR] /src/inventory-service/src/main/java/com/opspilot/inventory/LocalProductCache.java:[61,40] cannot find symbol
[INFO] 1 error
[ERROR] Failed to execute goal org.apache.maven.plugins:maven-compiler-plugin:3.14.1:compile (default-compile)
"""


@pytest.fixture
def sandbox_dir(tmp_path: Path) -> Path:
    """A tiny copy of services/: one test that needs Docker, one that doesn't, and a fake mvnw."""
    src = tmp_path / "src"
    tests = src / "inventory-service/src/test/java/com/opspilot/inventory"
    tests.mkdir(parents=True)
    (tests / "ProductCacheTest.java").write_text(
        "@Import(RedisTestcontainersConfiguration.class) class ProductCacheTest {}"
    )
    (tests / "LocalProductCacheTest.java").write_text("class LocalProductCacheTest {}")
    (src / "mvnw").write_text(
        '#!/usr/bin/env bash\necho "$@" > "$TMPDIR/maven-args"\ncat "$FAKE_MAVEN_OUTPUT"\nexit "$FAKE_MAVEN_STATUS"\n'
    )
    (src / "mvnw").chmod(0o755)
    (tmp_path / "patch").mkdir()
    (tmp_path / "tmp").mkdir()
    return tmp_path


def run_sandbox(
    base: Path, service: str, files: dict[str, str] | None, output: str, status: int, api: int | None = None
) -> subprocess.CompletedProcess[str]:
    """run.sh as the Job runs it; `files` None: no list of files at all. `api`: a port on this machine standing in
    for the Kubernetes API's address (as a pod is told it); None: not in a cluster."""
    patch = base / "patch"
    if files is not None:
        lines = []
        for i, (path, content) in enumerate(files.items()):
            (patch / f"f{i}").write_text(content)
            lines.append(f"f{i} {path}\n")
        (patch / "paths").write_text("".join(lines))
    (base / "maven.out").write_text(output)
    env = {
        **os.environ,
        "SANDBOX_SRC": str(base / "src"),
        "SANDBOX_PATCH": str(patch),
        "TMPDIR": str(base / "tmp"),
        "FAKE_MAVEN_OUTPUT": str(base / "maven.out"),
        "FAKE_MAVEN_STATUS": str(status),
        "SANDBOX_CLOSED_WAIT": "2",
    }
    for name in ("KUBERNETES_SERVICE_HOST", "KUBERNETES_SERVICE_PORT"):
        env.pop(name, None)
    if api is not None:
        env |= {"KUBERNETES_SERVICE_HOST": "127.0.0.1", "KUBERNETES_SERVICE_PORT": str(api)}
    return subprocess.run(["bash", str(RUN_SH), service], env=env, capture_output=True, text=True, check=False)  # noqa: S603, S607


def test_the_sandbox_script_puts_the_files_in_place_and_skips_only_the_docker_tests(sandbox_dir: Path) -> None:
    done = run_sandbox(sandbox_dir, "inventory-service", {CACHE: "fixed"}, MAVEN_PASSED, 0)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (sandbox_dir / "src" / CACHE.removeprefix("services/")).read_text() == "fixed"
    excludes = (sandbox_dir / "tmp" / "excludes").read_text()
    assert excludes == "com/opspilot/inventory/ProductCacheTest.java\n"  # LocalProductCacheTest still runs
    args = (sandbox_dir / "tmp" / "maven-args").read_text().split()
    assert args[:3] == ["--batch-mode", "--no-transfer-progress", "--offline"]
    assert args[3:7] == ["-pl", "inventory-service", "-am", "verify"]
    summary = done.stdout.split("== sandbox summary\n", 1)[1]
    assert summary == (
        "inventory-service: 1 file(s) from the fix; 1 test class(es) that need Docker skipped (no Docker here)\n"
        "network: not in a cluster\n"
        "Tests run: 12, Failures: 0, Errors: 0, Skipped: 0\n"
        "Tests run: 41, Failures: 0, Errors: 0, Skipped: 0\n"
        "result: passed\n"
    )


def test_the_sandbox_leaves_out_the_tests_that_keep_a_chaos_fault_but_not_a_fixs_own(sandbox_dir: Path) -> None:
    """A *FaultTest checks that the fault is still there, so a correct fix breaks it (ADR 0033 addendum 3)."""
    tests = "services/inventory-service/src/test/java/com/opspilot/inventory"
    kept = sandbox_dir / "src" / tests.removeprefix("services/")
    (kept / "LeakyCacheFaultTest.java").write_text("class LeakyCacheFaultTest {}")
    done = run_sandbox(sandbox_dir, "inventory-service", {f"{tests}/MyFaultTest.java": "mine"}, MAVEN_PASSED, 0)
    assert done.returncode == 0, done.stdout + done.stderr
    assert not (kept / "LeakyCacheFaultTest.java").exists()
    assert (kept / "MyFaultTest.java").read_text() == "mine"  # the name doesn't get a fix's own test left out
    left_out = "left out, they check that a chaos fault is still there (a real fix deletes them): LeakyCacheFaultTest\n"
    assert left_out in done.stdout.split("== sandbox summary\n", 1)[1]


def test_a_failing_build_ends_with_each_failure_and_its_message_once(sandbox_dir: Path) -> None:
    done = run_sandbox(sandbox_dir, "inventory-service", {CACHE: "broken"}, MAVEN_FAILED, 1)
    assert done.returncode == 1
    summary = done.stdout.split("== sandbox summary\n", 1)[1]
    assert summary == (
        "inventory-service: 1 file(s) from the fix; 1 test class(es) that need Docker skipped (no Docker here)\n"
        "network: not in a cluster\n"
        "Tests run: 78, Failures: 2, Errors: 0, Skipped: 0\n"  # once, though Maven prints it twice
        "[ERROR] Failures:\n"
        "[ERROR]   LocalProductCacheTest.bug1EveryKeyHoldsTheTime:62\n"
        "Expecting an empty Optional but was containing value: ProductResponse[sku=SKU-1]\n"
        "[ERROR]   LocalProductCacheTest.bug2EachEntryKeepsAWhole128KbBuffer:87\n"
        "expected: 13107200L\n"
        " but was: 131072L\n"
        "[ERROR] Failed to execute goal org.apache.maven.plugins:maven-surefire-plugin:3.5.6:test (default-test): "
        "failures.\n"
        "result: failed\n"
    )


def test_a_fix_that_doesnt_compile_says_where(sandbox_dir: Path) -> None:
    done = run_sandbox(sandbox_dir, "inventory-service", {CACHE: "broken"}, MAVEN_COMPILE_ERROR, 1)
    summary = done.stdout.split("== sandbox summary\n", 1)[1]
    assert "no test totals (the build stopped before the tests)" in summary
    assert "LocalProductCache.java:[61,40] cannot find symbol" in summary and summary.endswith("result: failed\n")


@pytest.mark.parametrize(
    "path",
    [
        "services/order-service/src/main/java/A.java",  # another service
        "services/inventory-service/src/main/../../../mvnw",  # climbs out
        "services/inventory-service/pom.xml",  # not under src
    ],
)
def test_the_sandbox_script_refuses_a_file_outside_the_service(sandbox_dir: Path, path: str) -> None:
    before = (sandbox_dir / "src" / "mvnw").read_text()
    done = run_sandbox(sandbox_dir, "inventory-service", {path: "echo pwned"}, MAVEN_PASSED, 0)
    assert done.returncode == 2 and f"sandbox: refused {path}" in done.stdout
    assert (sandbox_dir / "src" / "mvnw").read_text() == before
    assert not (sandbox_dir / "tmp" / "maven-args").exists()


@pytest.mark.parametrize("files", [None, {}], ids=["no list", "an empty list"])
def test_the_sandbox_script_never_builds_without_a_fix(sandbox_dir: Path, files: dict[str, str] | None) -> None:
    """A build without the fix's files would pass, and be taken for the fix passing (found running it on macOS, whose
    bash 3.2 ignores a missing input file for `while ... done < file` even under set -e)."""
    done = run_sandbox(sandbox_dir, "inventory-service", files, MAVEN_PASSED, 0)
    assert done.returncode == 2 and done.stdout.startswith("sandbox: ")
    assert not (sandbox_dir / "tmp" / "maven-args").exists()


def test_the_sandbox_script_builds_only_a_shop_service(sandbox_dir: Path) -> None:
    done = run_sandbox(sandbox_dir, "../etc", {}, MAVEN_PASSED, 0)
    assert done.returncode == 2 and "is not one of the shop's services" in done.stdout


@pytest.mark.skipif(shutil.which("timeout") is None, reason="no timeout command (macOS); the image and CI have it")
def test_nothing_runs_while_the_sandboxs_network_is_open(sandbox_dir: Path) -> None:
    """kind's policy controller lets a new pod through for its first seconds: the API's address must refuse first."""
    with socket.socket() as listening:  # the API's address still answers: the deny-all policy isn't on the pod yet
        listening.bind(("127.0.0.1", 0))
        listening.listen()
        done = run_sandbox(
            sandbox_dir, "inventory-service", {CACHE: "x"}, MAVEN_PASSED, 0, api=listening.getsockname()[1]
        )
    assert done.returncode == 3
    assert done.stdout.endswith(
        "== sandbox summary\nthe sandbox's network was still open after 2 s: the fix wasn't run\nresult: failed\n"
    )
    assert "patched" not in done.stdout and "BUILD" not in done.stdout  # not one file of the fix put in place


@pytest.mark.skipif(shutil.which("timeout") is None, reason="no timeout command (macOS); the image and CI have it")
def test_once_the_network_is_closed_the_fix_runs(sandbox_dir: Path) -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]  # closed again: nothing answers there, as for a pod the policy covers
    done = run_sandbox(sandbox_dir, "inventory-service", {CACHE: "x"}, MAVEN_PASSED, 0, api=port)
    assert done.returncode == 0 and "network: closed after 0 s" in done.stdout
