import json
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
