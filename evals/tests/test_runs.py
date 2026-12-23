import json

import pytest
from conftest import make_run

from opspilot_evals.runs import hypotheses_from_incidents, load_all, load_run, read_incidents


def test_load_run_reads_a_stored_run(results):
    folder = make_run(results, "100")
    run = load_run(folder)
    assert (run.run_id, run.config, run.kind, run.commit) == ("100", "memory-on", "benchmark", "abc1234")
    assert run.scenarios == ["C01", "C02", "C03"]
    assert run.hypotheses == {}


@pytest.mark.parametrize(
    ("file", "text", "message"),
    [
        ("meta.json", "not json", "not JSON"),
        ("meta.json", json.dumps({"run_id": "1"}), "needs a text value"),
        ("agent-grades.json", json.dumps({"grades": [], "summary": 5}), "needs a 'summary'"),
        ("grades.json", json.dumps({"rows": []}), "need a 'grades' list"),
    ],
)
def test_a_broken_file_fails_with_its_name(results, file, text, message):
    folder = make_run(results, "100")
    (folder / file).write_text(text)
    with pytest.raises(ValueError, match=message):
        load_run(folder)


def test_a_missing_file_is_named(results):
    folder = make_run(results, "100")
    (folder / "grades.json").unlink()
    with pytest.raises(ValueError, match="grades.json: missing"):
        load_run(folder)


def test_unknown_config_and_kind_are_refused(results):
    folder = make_run(results, "100")
    meta = json.loads((folder / "meta.json").read_text())
    (folder / "meta.json").write_text(json.dumps({**meta, "config": "memory-maybe"}))
    with pytest.raises(ValueError, match="config"):
        load_run(folder)
    (folder / "meta.json").write_text(json.dumps({**meta, "kind": "rehearsal"}))
    with pytest.raises(ValueError, match="kind"):
        load_run(folder)


def test_load_all_sorts_by_date_and_refuses_a_run_stored_twice(results):
    make_run(results, "200", date="2026-12-25")
    make_run(results, "100", date="2026-12-24")
    assert [r.run_id for r in load_all(results)] == ["100", "200"]
    make_run(results, "100", config="memory-off")  # the same run id under another config
    with pytest.raises(ValueError, match="stored twice"):
        load_all(results)


def test_load_all_of_an_empty_folder_is_empty(results):
    assert load_all(results) == []


def test_hypotheses_come_from_the_graded_incident(results):
    run = load_run(make_run(results, "100"))
    incidents = {
        "inc-C01": {
            "incident_id": "inc-C01",
            "hypotheses": [{"root_service": "a", "category": "x", "confidence": 0.9}],
        },
        "inc-C02": {"incident_id": "inc-C02", "hypotheses": []},
    }
    got = hypotheses_from_incidents(run.agent, incidents)
    assert got["C01"] == [{"service": "a", "category": "x", "confidence": 0.9}]
    assert got["C02"] == []
    assert "C03" not in got  # no incident record, no entry (not an empty list: unknown is not "none")


def test_read_incidents_skips_bad_lines_and_missing_files(results):
    good = results / "res-1" / "agent"
    good.mkdir(parents=True)
    (good / "incidents.jsonl").write_text('{"incident_id": "a"}\nnot json\n{"no_id": 1}\n')
    assert set(read_incidents([results / "res-1", results / "res-2"])) == {"a"}


def test_incidents_with_429_is_read_and_checked(results):
    assert load_run(make_run(results, "1", incidents_with_429=3)).incidents_with_429 == 3
    folder = make_run(results, "2")
    meta = json.loads((folder / "meta.json").read_text())
    (folder / "meta.json").write_text(json.dumps({**meta, "incidents_with_429": -1}))
    with pytest.raises(ValueError, match="incidents_with_429"):
        load_run(folder)
    (folder / "meta.json").write_text(json.dumps({k: v for k, v in meta.items() if k != "incidents_with_429"}))
    assert load_run(folder).incidents_with_429 == 0  # older runs without the field
