"""The detector over a whole day, as serving would run it: in time order, the saved scaler, 3 in a row, per segment."""

import json
import re
import shutil
from pathlib import Path

import numpy as np
import pytest
import torch
from days import HISTORY, Change, write_day

import evaluate as evaluate_cli
from opspilot_detector import dataset, evaluation
from opspilot_detector import features as feature_file
from opspilot_detector.evaluation import DayReport, evaluate, runs, services_in
from opspilot_detector.training import Settings, dataset_hash, load_segments, train_service

SERVICE = "payment-service"
SPIKED = "payment-service.consumer_lag"
# Rows below are counted after a segment's history (8.7): the first HISTORY rows are only the past of the others
H = HISTORY


@pytest.fixture(scope="module")
def models(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A payment-service model trained (briefly) on a made-up day1."""
    day = tmp_path_factory.mktemp("day1")
    write_day(day)
    out = tmp_path_factory.mktemp("models")
    segments, paths = load_segments(day, 15)
    train_service(segments, feature_file.load(), SERVICE, Settings(epochs=3, batch_size=32), out, dataset_hash(paths))
    return out


def day2(folder: Path, change: Change | None = None) -> list[dataset.Segment]:
    write_day(folder, name="day2", seed=1, change=change)
    segments, _ = load_segments(folder, 15)
    return segments


def spike(values: dict[str, list[float | None]], segment: int) -> None:
    if segment == 1:  # the second segment: consumer lag far above anything normal for 30 steps
        values[SPIKED][H + 150 : H + 180] = [50.0] * 30


def test_runs_are_the_lengths_of_the_alarms() -> None:
    assert runs(np.array([False, True, True, False, True])) == [2, 1]
    assert runs(np.array([True, True, True])) == [3]
    assert runs(np.array([False, False])) == []


def test_a_normal_day_is_scored_step_by_step(models: Path, tmp_path: Path) -> None:
    report = evaluate(day2(tmp_path), models, feature_file.load(), data="day2")
    [s] = report.services
    assert s.service == SERVICE
    assert s.steps == s.scored == 2 * (250 - 40 + 1)  # one window per step from the 40th row; no gaps
    assert 0.0 <= s.false_alarm_rate <= 1.0  # a 3-epoch model on made-up waves: only the bookkeeping is checked
    assert s.false_alarm_rate == s.alarm_steps / s.scored
    assert report.steps == s.steps and report.any_alarm_steps == s.alarm_steps
    assert s.worst is not None and len(s.worst.signals) == 3


def test_a_broken_signal_raises_an_alarm_and_is_blamed(models: Path, tmp_path: Path) -> None:
    calm = evaluate(day2(tmp_path / "calm"), models, feature_file.load())
    broken = evaluate(day2(tmp_path / "broken", spike), models, feature_file.load())
    [c], [b] = calm.services, broken.services
    assert b.alarm_steps > c.alarm_steps and b.alarms >= 1
    assert b.longest_alarm_steps >= 30  # every window whose newest minute holds a spiked step is far off
    assert b.worst is not None
    assert b.worst.segment == "day2-segment2"
    assert b.worst.signals[0].column == SPIKED
    # the worst window ends inside the spike or within its newest 4 steps after it
    first_spiked = 1_765_360_800 + 20_000 + 15 * (H + 150)
    assert first_spiked <= b.worst.time < first_spiked + 15 * (30 + 4)


def test_a_real_gap_is_not_scored_and_breaks_alarms(models: Path, tmp_path: Path) -> None:
    def gap(values: dict[str, list[float | None]], segment: int) -> None:
        values["payment-service.heap_bytes"][H + 100 : H + 110] = [None] * 10  # not in zero_when_empty: a real gap

    report = evaluate(day2(tmp_path, gap), models, feature_file.load())
    [s] = report.services
    assert s.steps - s.scored == 2 * (40 + 10 - 1)  # in each segment, every window touching rows 100-109
    assert s.false_alarm_rate == s.alarm_steps / s.scored  # of the scored steps, not of all steps


def spike_only_scorer(model: object, windows: torch.Tensor, newest: int | None = None) -> torch.Tensor:
    """A stand-in for model.feature_errors: huge error where the steps it scores hold the spike, tiny elsewhere.

    Like the real one it scores the whole window unless told `newest`: the last `newest` steps only.
    """
    scored = windows if newest is None else windows[:, -newest:]
    holds_spike = (scored > 5).flatten(1).any(dim=1)  # the spike (50) scales far above 1; normal values don't
    errors = torch.full((len(windows), windows.shape[2]), 1e-9)
    errors[holds_spike] = 1.0
    return errors


def test_one_spiked_step_is_in_the_score_of_only_the_windows_whose_newest_minute_holds_it(
    models: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Scored over all 40 steps it would lift 40 windows in a row (10 min of alarm from one 15 s blip); over the newest 4
    # only the windows ending at rows 100-103, so 3 in a row is the only reason for an alarm (ADR 0021 addendum 3)
    monkeypatch.setattr(evaluation, "feature_errors", spike_only_scorer)

    def one_row(values: dict[str, list[float | None]], segment: int) -> None:
        if segment == 1:
            values[SPIKED][H + 100] = 50.0

    [s] = evaluate(day2(tmp_path, one_row), models, feature_file.load()).services
    assert s.over_line == 4
    assert s.alarm_steps == 2 and s.alarms == 1 and s.longest_alarm_steps == 2  # on at the 3rd and 4th window


@pytest.mark.parametrize(
    ("spiked_rows", "alarm_steps"),
    [
        # A spike at row r is in the newest 4 steps of the windows ending at rows r..r+3 (the first window ends at 39).
        # Row 248 of segment 1 → its last 2 windows (ending 248, 249); row 36 of segment 2 → its first (ending 39):
        # 3 breaches, but not in one segment → no alarm
        ({0: [248], 1: [36]}, 0),
        # control: row 38 of segment 2 → its windows ending at 39, 40, 41: 3 in a row → alarm at the third
        ({1: [38]}, 1),
    ],
)
def test_the_alarm_rule_starts_afresh_in_each_segment(
    models: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, spiked_rows: dict[int, list[int]], alarm_steps: int
) -> None:
    monkeypatch.setattr(evaluation, "feature_errors", spike_only_scorer)

    def edges(values: dict[str, list[float | None]], segment: int) -> None:
        for row in spiked_rows.get(segment, []):
            values[SPIKED][H + row] = 50.0

    [s] = evaluate(day2(tmp_path, edges), models, feature_file.load()).services
    assert s.over_line == 3
    assert s.alarm_steps == alarm_steps


def test_no_models_is_refused(tmp_path: Path) -> None:
    with pytest.raises(dataset.DatasetError, match="no trained model"):
        services_in(tmp_path)


def test_the_command_prints_the_rates_and_writes_the_report(
    models: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_day(tmp_path / "day2", name="day2", seed=1)
    out = tmp_path / "report.json"
    code = evaluate_cli.main(["--data", str(tmp_path / "day2"), "--models", str(models), "--out", str(out)])
    printed = capsys.readouterr().out
    assert code == 0
    assert "payment-service" in printed and "false-alarm rate" in printed and "any service" in printed
    assert "target < 5%:" in printed
    report = DayReport.model_validate(json.loads(out.read_text()))
    assert report.services[0].service == SERVICE
    assert evaluate_cli.main(["--data", str(tmp_path / "day2"), "--models", str(tmp_path / "none")]) == 2


def test_the_worst_window_is_timed_by_its_last_step(
    models: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # One spiked row: the first window holding it is the one ending there, which is when a live detector sees it
    monkeypatch.setattr(evaluation, "feature_errors", spike_only_scorer)

    def one_row(values: dict[str, list[float | None]], segment: int) -> None:
        if segment == 1:
            values[SPIKED][H + 100] = 50.0

    [s] = evaluate(day2(tmp_path, one_row), models, feature_file.load()).services
    assert s.worst is not None and s.worst.segment == "day2-segment2"
    assert s.worst.time == 1_765_360_800 + 20_000 + 15 * (H + 100)


def test_the_command_scores_with_the_features_the_models_were_trained_on(
    models: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_day(tmp_path / "day2", name="day2", seed=1)
    argv = ["--data", str(tmp_path / "day2"), "--models", str(models)]
    assert evaluate_cli.main(argv) == 0  # no copy next to the models: the repo's file, with its 30 min of history
    assert "features: " + str(feature_file.FILE) in capsys.readouterr().out
    copy = tmp_path / "models"
    shutil.copytree(models, copy)
    no_rule = re.sub(r"\nrelative:\n(  .*\n)+", "\n", feature_file.FILE.read_text())  # model-v1's kind of file
    (copy / "features.yaml").write_text(no_rule)
    out = tmp_path / "report.json"
    assert evaluate_cli.main(["--data", str(tmp_path / "day2"), "--models", str(copy), "--out", str(out)]) == 0
    assert f"features: {copy / 'features.yaml'}" in capsys.readouterr().out
    report = DayReport.model_validate(json.loads(out.read_text()))
    assert report.steps == 2 * (250 + H - 40 + 1)  # no rule: no row is only history
