import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from opspilot_evals import orchestrate


class FakeGh:
    """Stands in for the `gh` command: records every call, answers from a table, writes downloaded artifacts."""

    def __init__(self, info=None, names=None, runs=None, incident_timeline=None):
        self.calls: list[list[str]] = []
        self.info = info or {
            "status": "completed",
            "conclusion": "success",
            "headSha": "a" * 40,
            "createdAt": "2026-12-25T10:00:00Z",
        }
        self.names = names or ["grades", "chaos-results-C01-C03"]
        self.runs = runs or []
        self.incident_timeline = incident_timeline or []

    def __call__(self, args: list[str]) -> str:
        self.calls.append(args)
        if args[:2] == ["run", "list"]:
            return json.dumps(self.runs)
        if args[:2] == ["run", "view"]:
            return json.dumps(self.info)
        if args[0] == "api":
            return "\n".join(self.names)
        if args[:2] == ["run", "download"]:
            target = Path(args[args.index("-D") + 1])
            target.mkdir(parents=True)
            name = args[args.index("-n") + 1]
            if name == "grades":
                (target / "grades.json").write_text(json.dumps({"grades": []}))
                (target / "agent-grades.json").write_text(
                    json.dumps({"grades": [{"id": "C01", "incident": "inc-1", "outcome": "wrong"}], "summary": {}})
                )
            else:
                (target / "agent").mkdir()
                (target / "agent" / "incidents.jsonl").write_text(
                    json.dumps(
                        {
                            "incident_id": "inc-1",
                            "timeline": self.incident_timeline,
                            "hypotheses": [{"root_service": "s", "category": "c", "confidence": 0.5}],
                        }
                    )
                    + "\n"
                )
            return ""
        return ""


def test_plan_is_arithmetic_and_calls_nothing():
    p = orchestrate.plan(5, ["memory-on", "memory-off"])
    assert p["runs"] == 10 and p["hours_estimate"] == 15.0 and p["tokens_estimate"] == 21_500_000
    assert "estimates" in p["note"]


def test_plan_refuses_nonsense():
    with pytest.raises(ValueError):
        orchestrate.plan(0, ["memory-on"])
    with pytest.raises(ValueError):
        orchestrate.plan(1, ["memory-maybe"])


def test_dispatch_without_go_runs_nothing():
    gh = FakeGh()
    text = orchestrate.dispatch("memory-off", "main", go=False, gh=gh)
    assert "dry run" in text and "memory=false" in text
    assert gh.calls == []  # not even a read


def test_dispatch_with_go_sets_grade_and_memory():
    gh = FakeGh()
    orchestrate.dispatch("memory-on", "main", go=True, gh=gh)
    assert gh.calls[-1] == ["workflow", "run", "chaos.yml", "--ref", "main", "-f", "grade=true", "-f", "memory=true"]


def test_dispatch_refuses_while_a_dispatched_run_is_going():
    gh = FakeGh(runs=[{"databaseId": 9, "status": "in_progress", "event": "workflow_dispatch"}])
    with pytest.raises(RuntimeError, match="still going"):
        orchestrate.dispatch("memory-on", "main", go=True, gh=gh)
    assert not any(c[:2] == ["workflow", "run"] for c in gh.calls)  # nothing was started


def test_a_pull_request_run_does_not_block_a_dispatch():
    gh = FakeGh(runs=[{"databaseId": 9, "status": "in_progress", "event": "pull_request"}])
    orchestrate.dispatch("memory-on", "main", go=True, gh=gh)
    assert any(c[:2] == ["workflow", "run"] for c in gh.calls)


def test_collect_stores_the_run_with_its_commit_and_hypotheses(results):
    folder = orchestrate.collect("555", "memory-on", "benchmark", results, "first", gh=FakeGh())
    meta = json.loads((folder / "meta.json").read_text())
    assert meta["commit"] == "a" * 40 and meta["date"] == "2026-12-25" and meta["kind"] == "benchmark"
    assert json.loads((folder / "hypotheses.json").read_text())["C01"][0]["service"] == "s"


@pytest.mark.parametrize("status", ["in_progress", "queued"])
def test_collect_refuses_an_unfinished_run(results, status):
    gh = FakeGh(info={"status": status, "conclusion": None, "headSha": "x", "createdAt": "2026-12-25T00:00:00Z"})
    with pytest.raises(ValueError, match="only a finished"):
        orchestrate.collect("555", "memory-on", "benchmark", results, gh=gh)


def test_collect_accepts_a_run_that_failed_a_lab_check_when_grading_ran(results):
    """A lab check that fails (the fault never showed) fails the run, but the grader ran and marked the scenario."""
    gh = FakeGh(
        info={"status": "completed", "conclusion": "failure", "headSha": "x", "createdAt": "2026-12-25T00:00:00Z"}
    )
    folder = orchestrate.collect("555", "memory-on", "benchmark", results, gh=gh)
    assert json.loads((folder / "meta.json").read_text())["conclusion"] == "failure"


def test_collect_counts_the_incidents_where_gemini_said_429(results):
    gh = FakeGh(incident_timeline=[{"step": "hypotheses", "summary": "no hypotheses: Gemini answered 429: quota"}])
    folder = orchestrate.collect("555", "memory-on", "benchmark", results, gh=gh)
    assert json.loads((folder / "meta.json").read_text())["incidents_with_429"] == 1
    clean = orchestrate.collect("556", "memory-on", "benchmark", results, gh=FakeGh())
    assert json.loads((clean / "meta.json").read_text())["incidents_with_429"] == 0


def test_collect_refuses_a_run_without_grades(results):
    with pytest.raises(ValueError, match="no 'grades' artifact"):
        orchestrate.collect("555", "memory-on", "benchmark", results, gh=FakeGh(names=["chaos-results-C01-C03"]))


def test_collect_refuses_a_run_stored_before_even_under_the_other_config(results):
    orchestrate.collect("555", "memory-on", "benchmark", results, gh=FakeGh())
    with pytest.raises(ValueError, match="already stored"):
        orchestrate.collect("555", "memory-off", "benchmark", results, gh=FakeGh())


# ── next: one of the approved runs a day (ADR 0036 addendum 2) ──────────────────────────────────────────────────────

MORNING = datetime(2026, 12, 30, 8, 20, tzinfo=UTC)  # 00:20 in California: a new day of the free quota


class FakeBenchmark(FakeGh):
    """GitHub with the benchmark's two branches: `made` holds each setting's runs, `degraded` the ones with a 429."""

    def __init__(self, on=(), off=(), degraded=(), ungraded=(), **kwargs):
        super().__init__(**kwargs)
        self.made = {"bench/final-memory-on": list(on), "bench/final-memory-off": list(off)}
        self.degraded, self.ungraded = set(degraded), set(ungraded)

    def __call__(self, args: list[str]) -> str:
        if args[:2] == ["run", "list"] and "--branch" in args:
            self.calls.append(args)
            return json.dumps(self.made[args[args.index("--branch") + 1]])
        run_id = next((a.split("/")[-2] for a in args if "/actions/runs/" in a), args[2] if len(args) > 2 else "")
        self.names = ["chaos-results-C01-C03"] if run_id in self.ungraded else ["grades", "chaos-results-C01-C03"]
        self.incident_timeline = [{"summary": "Gemini answered 429"}] if run_id in self.degraded else []
        return super().__call__(args)

    def started(self) -> list[str]:
        """The branches of the runs this fake was asked to start."""
        return [c[c.index("--ref") + 1] for c in self.calls if c[:2] == ["workflow", "run"]]


def made(run_id: int, day: str, status: str = "completed") -> dict:
    return {"databaseId": run_id, "status": status, "createdAt": f"2026-12-{day}T10:00:00Z"}


def test_next_takes_the_setting_with_fewer_clean_runs():
    gh = FakeBenchmark(on=[made(1, "28")])
    text = orchestrate.next_run(go=True, now=MORNING, gh=gh)
    assert gh.started() == ["bench/final-memory-off"] and "memory=false" in gh.calls[-1]
    assert "memory-on 1 clean of 1, memory-off 0 clean of 0" in text


def test_next_repeats_a_setting_whose_run_the_quota_cut_short():
    gh = FakeBenchmark(on=[made(1, "27")], off=[made(2, "28")], degraded={"1"})
    orchestrate.next_run(go=True, now=MORNING, gh=gh)
    assert gh.started() == ["bench/final-memory-on"]


def test_next_does_not_count_a_run_that_broke_before_the_grading():
    gh = FakeBenchmark(on=[made(1, "27")], off=[made(2, "28")], ungraded={"2"})
    orchestrate.next_run(go=True, now=MORNING, gh=gh)
    assert gh.started() == ["bench/final-memory-off"]


def test_next_without_go_starts_nothing():
    gh = FakeBenchmark()
    assert "dry run" in orchestrate.next_run(go=False, now=MORNING, gh=gh)
    assert gh.started() == []


def test_next_makes_one_run_per_day_of_the_free_quota():
    # 07:50 UTC is still the 29th in California, where the run of 10:00 UTC on the 29th was made
    gh = FakeBenchmark(on=[made(1, "29")])
    before_midnight = datetime(2026, 12, 30, 7, 50, tzinfo=UTC)
    assert "today's free quota" in orchestrate.next_run(go=True, now=before_midnight, gh=gh)
    assert gh.started() == []
    orchestrate.next_run(go=True, now=MORNING, gh=gh)  # 30 minutes later it is the 30th there
    assert len(gh.started()) == 1


def by_hand(branch: str, created_at: str) -> dict:
    return {
        "databaseId": 99,
        "status": "completed",
        "event": "workflow_dispatch",
        "headBranch": branch,
        "createdAt": created_at,
    }


def test_next_leaves_a_day_alone_whose_quota_other_runs_took_from():
    """A run cut short by the quota is one of the ten approved, so starting on what is left would waste it."""
    gh = FakeBenchmark(runs=[by_hand("run/remediate-c03", "2026-12-30T08:05:00Z")])
    assert "run/remediate-c03" in orchestrate.next_run(go=True, now=MORNING, gh=gh)
    assert gh.started() == []
    # Yesterday's (07:50 UTC is still the 29th in California), and a run from another kind of branch, hold nothing back
    other = [by_hand("run/remediate-c03", "2026-12-30T07:50:00Z"), by_hand("feat/button", "2026-12-30T08:05:00Z")]
    gh = FakeBenchmark(runs=other)
    orchestrate.next_run(go=True, now=MORNING, gh=gh)
    assert len(gh.started()) == 1


def test_next_waits_for_a_benchmark_run_still_going():
    gh = FakeBenchmark(on=[made(1, "29", status="in_progress")])
    assert "still going" in orchestrate.next_run(go=True, now=MORNING, gh=gh)
    assert gh.started() == []


def test_next_never_starts_more_than_the_ten_approved_runs():
    """Even when the quota cut every one of them short: more than ten needs a new yes."""
    ids = {str(i) for i in range(1, 11)}
    gh = FakeBenchmark(
        on=[made(i, f"{10 + i}") for i in range(1, 6)], off=[made(i, f"{10 + i}") for i in range(6, 11)], degraded=ids
    )
    assert "all 10 approved runs" in orchestrate.next_run(go=True, now=MORNING, gh=gh)
    assert gh.started() == []


def test_next_stops_when_both_settings_have_their_clean_runs(monkeypatch):
    monkeypatch.setattr(orchestrate, "RUNS_PER_CONFIG", 1)
    gh = FakeBenchmark(on=[made(1, "27")], off=[made(2, "28")])
    assert "complete" in orchestrate.next_run(go=True, now=MORNING, gh=gh)
    assert gh.started() == []
