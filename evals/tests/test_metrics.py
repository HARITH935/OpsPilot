import json

import pytest
from conftest import make_run

from opspilot_evals.metrics import aggregate, config_stats, model_was_used
from opspilot_evals.runs import load_all, load_run


def runs_of(results):
    return load_all(results)


def test_per_scenario_counts_over_runs(results):
    make_run(results, "1", correct=("C01",))
    make_run(results, "2", correct=("C01", "C02"))
    make_run(results, "3", correct=())
    stats = config_stats(runs_of(results))["agent"]
    assert stats["scenarios"]["C01"]["correct"]["k"] == 2 and stats["scenarios"]["C01"]["correct"]["n"] == 3
    assert stats["scenarios"]["C02"]["correct"]["k"] == 1
    assert stats["scenarios"]["C03"]["correct"]["k"] == 0
    assert stats["correct"]["k"] == 3 and stats["correct"]["n"] == 9  # pooled: 3 scenarios x 3 runs
    assert stats["correct_per_run"] == [1, 2, 0]
    assert stats["correct_per_run_mean"] == pytest.approx(1.0)


def test_target_is_counted_per_run(results):
    scenarios = tuple(f"C{i:02d}" for i in range(1, 13))
    make_run(results, "1", scenarios=scenarios, correct=scenarios[:8])  # exactly the target
    make_run(results, "2", scenarios=scenarios, correct=scenarios[:7])  # one short
    assert config_stats(runs_of(results))["agent"]["runs_meeting_target"] == 1


def test_top3_counts_a_truth_among_the_first_three_hypotheses(results):
    folder = make_run(results, "1", correct=("C01",))
    (folder / "hypotheses.json").write_text(
        json.dumps(
            {
                "C02": [  # the truth (svc-C02, config_error) is second
                    {"service": "x", "category": "transient", "confidence": 0.9},
                    {"service": "svc-C02", "category": "config_error", "confidence": 0.4},
                ],
                "C03": [  # the truth is fourth: outside the first three
                    {"service": "a", "category": "a", "confidence": 0.9},
                    {"service": "b", "category": "b", "confidence": 0.8},
                    {"service": "c", "category": "c", "confidence": 0.7},
                    {"service": "svc-C03", "category": "config_error", "confidence": 0.1},
                ],
            }
        )
    )
    agent = config_stats(runs_of(results))["agent"]
    assert agent["scenarios"]["C01"]["top3"]["k"] == 1  # correct implies top-3
    assert agent["scenarios"]["C02"]["top3"]["k"] == 1
    assert agent["scenarios"]["C03"]["top3"]["k"] == 0
    assert agent["top3"]["k"] == 2


def test_detector_ml_against_static_rules(results):
    make_run(results, "1", detected=("C01", "C02"), rules=("C01",))
    detector = config_stats(runs_of(results))["detector"]
    assert detector["ml"]["k"] == 2 and detector["rules"]["k"] == 1
    assert detector["scenarios"]["C02"]["ml"]["k"] == 1 and detector["scenarios"]["C02"]["rules"]["k"] == 0
    assert detector["ml_median_seconds"] == 70.0 and detector["rules_median_seconds"] == 300.0


def test_a_run_without_model_calls_leaves_the_agent_numbers_but_not_the_detector(results):
    make_run(results, "1", tokens=3000)
    bad = make_run(results, "2", correct=("C01", "C02", "C03"))
    summary = json.loads((bad / "agent-grades.json").read_text())
    summary["summary"]["model_calls"] = 0
    summary["summary"]["tokens"] = 0
    (bad / "agent-grades.json").write_text(json.dumps(summary))
    result = aggregate(runs_of(results))
    stats = result["benchmark"]["memory-on"]
    assert not model_was_used(load_run(bad))
    assert stats["runs"] == 2 and stats["runs_with_model"] == 1
    assert stats["agent"]["correct"]["n"] == 3  # only the run with the model
    assert stats["detector"]["ml"]["n"] == 6  # both runs
    assert any("the model made no call" in w for w in result["warnings"])


def test_pilot_runs_are_kept_apart_from_the_benchmark(results):
    make_run(results, "1", kind="pilot")
    result = aggregate(runs_of(results))
    assert result["benchmark"] == {} and "memory-on" in result["pilot"]
    assert any("no benchmark run yet" in w for w in result["warnings"])


def test_runs_on_two_commits_are_flagged(results):
    make_run(results, "1", commit="aaa")
    make_run(results, "2", commit="bbb")
    result = aggregate(runs_of(results))
    assert any("span 2 commits" in w for w in result["warnings"])


def test_memory_ablation_says_when_it_cannot_tell(results):
    make_run(results, "1", config="memory-on", correct=("C01", "C02"))
    make_run(results, "2", config="memory-off", correct=("C01",))
    ablation = aggregate(runs_of(results))["memory_ablation"]
    assert "cannot tell" in ablation["verdict"]


def test_memory_ablation_names_a_clear_difference(results):
    scenarios = tuple(f"C{i:02d}" for i in range(1, 13))
    for i in range(5):  # 60 answers each: all right against none right
        make_run(results, f"on{i}", config="memory-on", scenarios=scenarios, correct=scenarios)
        make_run(results, f"off{i}", config="memory-off", scenarios=scenarios, correct=())
    ablation = aggregate(runs_of(results))["memory_ablation"]
    assert "more often with memory" in ablation["verdict"]


def test_unequal_run_counts_are_flagged(results):
    make_run(results, "1", config="memory-on")
    make_run(results, "2", config="memory-on")
    make_run(results, "3", config="memory-off")
    assert any("unequal runs" in w for w in aggregate(runs_of(results))["warnings"])


def test_no_price_no_cost_and_a_stated_price_is_applied(results):
    make_run(results, "1", tokens=2_000_000)
    assert aggregate(runs_of(results))["benchmark"]["memory-on"]["cost"]["cost"] is None
    priced = aggregate(runs_of(results), price_per_mtok=0.5)["benchmark"]["memory-on"]["cost"]
    assert priced["cost"] == pytest.approx(1.0)  # 2 M tokens at 0.5 per M


def test_grounding_and_tokens_per_incident(results):
    make_run(results, "1", tokens=3000)
    cost = config_stats(runs_of(results))["cost"]
    assert cost["tokens_per_incident"] == 1000  # 3000 tokens over 3 incidents
    assert cost["grounding"]["k"] == 20 and cost["grounding"]["n"] == 20


def test_a_scenario_whose_lab_check_failed_is_not_counted(results):
    make_run(results, "1", correct=("C01",), lab_failed=("C02",))
    stats = config_stats(runs_of(results))
    assert stats["agent"]["scenarios"]["C02"]["correct"]["n"] == 0  # not an agent test: the fault never showed
    assert stats["agent"]["correct"]["n"] == 2  # C01 and C03 only
    assert stats["detector"]["scenarios"]["C02"]["ml"]["n"] == 0
    assert stats["detector"]["ml"]["n"] == 2


def test_a_run_with_a_429_incident_is_degraded_not_headline(results):
    make_run(results, "1", incidents_with_429=0)
    make_run(results, "2", incidents_with_429=3)
    result = aggregate(runs_of(results))
    assert result["benchmark"]["memory-on"]["run_ids"] == ["1"]  # only the clean run
    assert result["degraded"]["memory-on"]["run_ids"] == ["2"]
    assert any("answered 429 in 3 incident" in w for w in result["warnings"])


def test_a_pilot_run_with_429_stays_pilot(results):
    make_run(results, "1", kind="pilot", incidents_with_429=2)
    result = aggregate(runs_of(results))
    assert result["degraded"] == {} and "memory-on" in result["pilot"]
