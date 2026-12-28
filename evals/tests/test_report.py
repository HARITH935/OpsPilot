from conftest import make_run

from opspilot_evals.metrics import aggregate
from opspilot_evals.report import ci, num, pct, render, secs
from opspilot_evals.runs import load_all


def test_formatting_helpers():
    assert pct(None) == "n/a" and pct(0.25) == "25 %"
    assert secs(None) == "-" and secs(164.6) == "165 s"
    assert num(None) == "n/a" and num(3.0) == "3.0"
    assert ci({"k": 3, "n": 12, "rate": 0.25, "low": 0.0891, "high": 0.5323}) == "3/12 = 25 % (9–53 %)"
    assert ci({"k": 0, "n": 0, "rate": None, "low": 0.0, "high": 1.0}) == "no data"


def test_no_benchmark_says_so_and_pilot_is_labelled(results):
    make_run(results, "1", kind="pilot")
    runs = load_all(results)
    text = render(aggregate(runs), runs)
    assert "No benchmark run has been made yet." in text
    assert "Pilot runs (not the benchmark)" in text
    assert "no benchmark run yet" in text  # the warning, at the top


def test_the_count_is_always_printed_beside_a_percentage(results):
    make_run(results, "1", correct=("C01", "C02"))
    runs = load_all(results)
    assert "2/3 = 67 %" in render(aggregate(runs), runs)


def test_ablation_section_appears_with_both_configs(results):
    make_run(results, "1", config="memory-on")
    make_run(results, "2", config="memory-off")
    runs = load_all(results)
    text = render(aggregate(runs), runs)
    assert "## Memory ablation" in text and "cannot tell" in text
    assert "includes that effect" in text  # the confound is stated beside the result


def test_a_stated_price_is_shown_and_none_is_not_invented(results):
    make_run(results, "1", tokens=1_000_000)
    runs = load_all(results)
    assert "nothing paid (no price was given)" in render(aggregate(runs), runs)
    assert "at 0.5 per million = 0.50" in render(aggregate(runs, 0.5), runs)


def test_every_run_is_listed_with_its_commit(results):
    make_run(results, "777", commit="deadbeefcafe")
    runs = load_all(results)
    text = render(aggregate(runs), runs)
    assert "actions/runs/777" in text and "deadbee" in text


def test_degraded_runs_get_their_own_section_apart_from_the_headline(results):
    make_run(results, "1", incidents_with_429=4)
    runs = load_all(results)
    text = render(aggregate(runs), runs)
    assert "## Degraded runs (kept, not in the headline)" in text
    assert text.index("## Benchmark") < text.index("## Degraded runs")
    assert "No benchmark run has been made yet." in text  # the only run is degraded: the headline stays empty


def test_runs_of_an_earlier_version_are_shown_apart_and_say_when_the_quota_ran_out(results):
    make_run(results, "1", kind="earlier", commit="old", config="memory-off")
    make_run(results, "2", kind="earlier", commit="old", config="memory-on", incidents_with_429=6)
    make_run(results, "3", commit="new")
    runs = load_all(results)
    aggregated = aggregate(runs)
    text = render(aggregated, runs)
    assert aggregated["benchmark"]["memory-on"]["run_ids"] == ["3"]  # the headline is the final version only
    assert aggregated["memory_ablation"] is None  # no comparison across versions
    earlier = text[text.index("## Runs of an earlier version") :]
    assert "during 2, so these numbers measure the quota" in earlier
    assert not any("needs another run" in w for w in aggregated["warnings"])  # nothing is owed for an old version
