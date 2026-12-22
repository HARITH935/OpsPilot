"""The data pipeline: exported files → one service's scaled windows, on made-up segments written by export's own
writer (so the format can't drift apart)."""

import gzip
from pathlib import Path

import numpy as np
import pytest
import torch

from opspilot_detector import features as feature_file
from opspilot_detector.dataset import (
    DatasetError,
    Scaler,
    Segment,
    columns_of,
    judged_against_recent,
    load,
    prepare,
    read_empty_as_zero,
    scaled_windows,
    service_columns,
    windows,
)
from opspilot_detector.export import Table
from opspilot_detector.features import Feature, Features, Relative
from opspilot_detector.model import train

START = 1_765_360_800  # on the 15 s grid
COLUMNS = ["svc.rising", "svc.flat", "other.wave"]


def write(path: Path, columns: dict[str, list[float | None]], start: int = START, step: int = 15) -> Path:
    rows = len(next(iter(columns.values())))
    Table(times=[start + step * i for i in range(rows)], columns=columns).write_csv_gz(path)
    return path


def segment(tmp_path: Path, name: str, rows: int, offset: float = 0.0, start: int = START) -> Segment:
    """svc.rising = offset + row number (so a value says where in time it comes from), svc.flat = 0 always,
    other.wave = another service's column."""
    return load(
        write(
            tmp_path / f"{name}.csv.gz",
            {
                "svc.rising": [offset + i for i in range(rows)],
                "svc.flat": [0.0] * rows,
                "other.wave": [float(np.sin(i / 5)) for i in range(rows)],
            },
            start=start,
        )
    )


def rising(cut: np.ndarray, scaler: Scaler) -> np.ndarray:
    """svc.rising's original values (row numbers) from scaled windows."""
    low, high = scaler.minimum[0], scaler.maximum[0]
    return np.round(cut[:, :, 0] * (high - low) + low)


# --- load ---


def test_load_reads_times_columns_and_values(tmp_path: Path) -> None:
    loaded = load(write(tmp_path / "day1-segment1.csv.gz", {"a.x": [1.5, None, 3.0], "a.y": [0.0, 1.0, 2.0]}))
    assert loaded.name == "day1-segment1"
    assert loaded.times.tolist() == [START, START + 15, START + 30]
    assert loaded.columns == ["a.x", "a.y"]
    assert loaded.values.shape == (3, 2)
    assert loaded.values[0].tolist() == [1.5, 0.0]
    assert np.isnan(loaded.values[1, 0])  # an empty cell is a gap, not 0


def test_load_refuses_rows_that_are_not_15_s_apart(tmp_path: Path) -> None:
    with pytest.raises(DatasetError, match="15 s apart"):
        load(write(tmp_path / "x.csv.gz", {"a.x": [1.0, 2.0]}, step=30))


def test_load_refuses_a_file_that_is_not_an_export(tmp_path: Path) -> None:
    path = tmp_path / "x.csv.gz"
    path.write_bytes(gzip.compress(b"when,a.x\n1,2\n"))
    with pytest.raises(DatasetError, match="'time'"):
        load(path)


def test_load_refuses_an_empty_export_and_a_broken_row(tmp_path: Path) -> None:
    empty = tmp_path / "empty.csv.gz"
    empty.write_bytes(gzip.compress(b"time,a.x\n"))
    with pytest.raises(DatasetError, match="no rows"):
        load(empty)
    broken = tmp_path / "broken.csv.gz"
    broken.write_bytes(gzip.compress(b"time,a.x,a.y\n1765360800,1,2\n1765360815,1\n"))
    with pytest.raises(DatasetError, match="line 3 has 2 cells"):
        load(broken)


# --- columns ---


def test_service_columns_keep_the_feature_files_order() -> None:
    features = Features(
        step_seconds=15,
        items=(Feature("svc", "b", "q"), Feature("other", "a", "q"), Feature("svc", "a", "q")),
    )
    assert service_columns(features, "svc") == ["svc.b", "svc.a"]
    with pytest.raises(DatasetError, match="no service 'nope'"):
        service_columns(features, "nope")


def test_columns_of_picks_in_the_order_asked_and_names_a_missing_one(tmp_path: Path) -> None:
    seg = segment(tmp_path, "s", rows=3)
    assert columns_of(seg, ["svc.flat", "svc.rising"]).tolist() == [[0.0, 0.0], [0.0, 1.0], [0.0, 2.0]]
    with pytest.raises(DatasetError, match="'svc.new'"):
        columns_of(seg, ["svc.rising", "svc.new"])


def test_every_real_feature_column_comes_back_from_an_export(tmp_path: Path) -> None:
    # The real features.yaml, written as export.py writes it: every service's columns are found again
    features = feature_file.load()
    seg = load(write(tmp_path / "real.csv.gz", {c: [1.0, 2.0] for c in features.columns}))
    found = [service_columns(features, s) for s in features.services]
    assert sum(len(c) for c in found) == len(features.columns) == 60
    for columns in found:
        assert columns_of(seg, columns).shape == (2, len(columns))


# --- scaling ---


def test_the_scaler_maps_the_training_range_to_0_1() -> None:
    rows = np.array([[10.0, 5.0], [20.0, 5.0], [np.nan, 5.0], [15.0, 5.0]])
    scaler = Scaler.fit(["a", "b"], rows)
    assert scaler.minimum == [10.0, 5.0] and scaler.maximum == [20.0, 5.0]  # the gap is ignored
    scaled = scaler.transform(np.array([[10.0, 5.0], [15.0, 5.0], [20.0, 5.0], [30.0, 6.0], [np.nan, 4.0]]))
    assert scaled.dtype == np.float32
    assert scaled[:4, 0].tolist() == [0.0, 0.5, 1.0, 2.0]  # outside the training range: above 1, not clipped
    assert np.isnan(scaled[4, 0])


def test_a_feature_that_never_moved_keeps_its_unit() -> None:
    scaler = Scaler.fit(["restarts", "pods_ready"], np.array([[0.0, 1.0], [0.0, 1.0]]))
    assert scaler.constant_columns == ["restarts", "pods_ready"]
    # no division by zero: a restart shows up as 1, a pod missing as -1
    assert scaler.transform(np.array([[1.0, 0.0]])).tolist() == [[1.0, -1.0]]


def test_the_scaler_survives_a_trip_to_json() -> None:
    scaler = Scaler.fit(["a", "b"], np.array([[0.1, 7.0], [0.9, 3.0]]))
    again = Scaler.model_validate_json(scaler.model_dump_json())
    rows = np.array([[0.5, 5.0]])
    assert again == scaler
    assert np.array_equal(again.transform(rows), scaler.transform(rows))


def test_the_scaler_refuses_bad_input() -> None:
    with pytest.raises(DatasetError, match="no training value at all for 'b'"):
        Scaler.fit(["a", "b"], np.array([[1.0, np.nan], [2.0, np.nan]]))
    with pytest.raises(DatasetError, match="2 columns"):
        Scaler.fit(["a", "b"], np.array([[1.0], [2.0]]))
    with pytest.raises(DatasetError, match="2 columns"):
        Scaler.fit(["a", "b"], np.array([[1.0, 2.0], [3.0, 4.0]])).transform(np.array([[1.0, 2.0, 3.0]]))
    with pytest.raises(ValueError, match="same length"):
        Scaler(columns=["a", "b"], minimum=[0.0], maximum=[1.0, 2.0])
    with pytest.raises(ValueError, match="above its maximum"):
        Scaler(columns=["a"], minimum=[2.0], maximum=[1.0])


# --- windows ---


def test_windows_are_every_run_of_40_rows() -> None:
    rows = np.arange(100 * 2, dtype=np.float32).reshape(100, 2)
    cut, left_out = windows(rows)
    assert cut.shape == (61, 40, 2) and left_out == 0  # 100 - 40 + 1
    assert np.array_equal(cut[0], rows[0:40])
    assert np.array_equal(cut[60], rows[60:100])
    assert cut.flags["C_CONTIGUOUS"]  # a real array, ready for torch.from_numpy


def test_a_gap_removes_exactly_the_windows_that_contain_it() -> None:
    rows = np.arange(100, dtype=np.float32).reshape(100, 1)
    rows[50, 0] = np.nan
    cut, left_out = windows(rows)
    assert left_out == 40  # the windows starting at rows 11 to 50
    assert len(cut) == 21
    assert not np.isnan(cut).any()
    starts = cut[:, 0, 0].tolist()
    assert starts == list(range(11)) + list(range(51, 61))


def test_too_few_rows_give_no_windows() -> None:
    cut, left_out = windows(np.zeros((39, 3), dtype=np.float32))
    assert cut.shape == (0, 40, 3) and left_out == 0


# --- prepare: the whole pipeline for one service ---


def test_each_segment_is_split_by_time_80_20(tmp_path: Path) -> None:
    segments = [
        segment(tmp_path, "one", rows=250),
        segment(tmp_path, "two", rows=250, offset=1000.0, start=START + 9000),
    ]
    prepared = prepare(segments, ["svc.rising", "svc.flat"])
    # per segment: 200 training rows → 161 windows, 50 validation rows → 11 windows
    assert prepared.train.shape == (322, 40, 2) and prepared.val.shape == (22, 40, 2)
    assert prepared.train.dtype == np.float32 and prepared.gaps == 0
    # svc.rising says where a row comes from: undo the scaling and look
    train_rows, val_rows = rising(prepared.train, prepared.scaler), rising(prepared.val, prepared.scaler)
    # each segment's validation is its last 50 rows, and no window crosses the cut or the segments' border
    assert set(np.unique(val_rows)) == set(range(200, 250)) | set(range(1200, 1250))
    assert set(np.unique(train_rows)) == set(range(0, 200)) | set(range(1000, 1200))
    assert all(len(set(np.floor(w / 1000))) == 1 for w in train_rows)


def test_scaling_is_fitted_on_training_rows_only(tmp_path: Path) -> None:
    seg = segment(tmp_path, "s", rows=250)
    prepared = prepare([seg], ["svc.rising"])
    assert prepared.scaler.minimum == [0.0] and prepared.scaler.maximum == [199.0]  # not 249: that's validation
    assert prepared.train.max() == pytest.approx(1.0)
    assert prepared.val.max() > 1.0  # validation may go beyond what training saw, as live data will


def test_gaps_are_counted_and_left_out(tmp_path: Path) -> None:
    values: list[float | None] = [float(i) for i in range(250)]
    values[100] = None
    seg = load(write(tmp_path / "gap.csv.gz", {"svc.rising": values}))
    prepared = prepare([seg], ["svc.rising"])
    assert prepared.gaps == 40
    assert len(prepared.train) == 161 - 40
    assert not np.isnan(prepared.train).any()


def test_too_little_data_is_refused(tmp_path: Path) -> None:
    with pytest.raises(DatasetError, match="0 validation windows"):
        prepare([segment(tmp_path, "short", rows=100)], ["svc.rising"])  # 20 validation rows < 40
    with pytest.raises(DatasetError, match="no segments"):
        prepare([], ["svc.rising"])
    with pytest.raises(DatasetError, match="val_share"):
        prepare([segment(tmp_path, "s", rows=250)], ["svc.rising"], val_share=1.0)


def test_the_windows_feed_the_model(tmp_path: Path) -> None:
    prepared = prepare([segment(tmp_path, "s", rows=250)], ["svc.rising", "svc.flat"])
    model, history = train(torch.from_numpy(prepared.train), torch.from_numpy(prepared.val), epochs=1, seed=0)
    assert history.epochs == 1 and model.features == 2


# --- empty cells that mean 0 ---


def test_only_the_listed_columns_read_empty_as_zero() -> None:
    rows = np.array([[np.nan, np.nan], [1.0, 2.0]])
    filled = read_empty_as_zero(rows, ["svc.latency", "svc.heap"], {"svc.latency", "other.thing"})
    assert filled[0, 0] == 0.0 and filled[1].tolist() == [1.0, 2.0]
    assert np.isnan(filled[0, 1])  # not listed: still a real gap
    assert np.isnan(rows[0, 0])  # a copy: the segment itself keeps what was measured


def test_an_empty_latency_at_night_keeps_its_windows(tmp_path: Path) -> None:
    latency: list[float | None] = [0.05] * 250
    latency[20:120] = [None] * 100  # nobody asked for 100 steps: no latency
    seg = load(write(tmp_path / "night.csv.gz", {"svc.latency": latency, "svc.rate": [1.0] * 250}))
    columns = ["svc.latency", "svc.rate"]
    # without the rule, every training window touching rows 20-119 is lost: those starting at rows 0-119
    assert prepare([seg], columns).gaps == 120
    kept = prepare([seg], columns, zero_when_empty={"svc.latency"})
    assert kept.gaps == 0 and len(kept.train) == 161
    assert kept.scaler.minimum[0] == 0.0  # the quiet minutes are part of normal now


# --- windows for a trained model ---


def test_scaled_windows_use_the_saved_scaler_in_time_order(tmp_path: Path) -> None:
    seg = load(write(tmp_path / "later.csv.gz", {"svc.rising": [float(i) for i in range(250)]}))
    saved = Scaler(columns=["svc.rising"], minimum=[0.0], maximum=[99.0])  # trained on rows 0-99 only
    cut, complete = scaled_windows(seg, saved, zero_when_empty=())
    assert complete.all() and cut.shape == (211, 40, 1) and cut.dtype == np.float32
    assert cut[0, 0, 0] == 0.0 and cut[-1, -1, 0] == pytest.approx(249 / 99)  # beyond training: above 1, not squeezed
    assert np.array_equal(cut[:, -1, 0], np.arange(39, 250, dtype=np.float32) / 99)  # window k ends at row k + 39


def test_scaled_windows_mark_the_steps_without_a_complete_window(tmp_path: Path) -> None:
    values: list[float | None] = [1.0] * 100
    values[60] = None
    latency: list[float | None] = [0.1] * 100
    latency[10] = None  # empty, but it means 0: no gap
    seg = load(write(tmp_path / "gap.csv.gz", {"svc.rising": values, "svc.latency": latency}))
    saved = Scaler(columns=["svc.rising", "svc.latency"], minimum=[0.0, 0.0], maximum=[2.0, 1.0])
    cut, complete = scaled_windows(seg, saved, zero_when_empty={"svc.latency"})
    assert len(complete) == 61 and complete.sum() == len(cut) == 61 - 40  # windows 21-60 touch row 60
    assert not complete[21:61].any() and complete[:21].all()


# --- judged against the recent past (8.7, ADR 0021 addendum 9) ---
def judging(history: int = 4, active: int = 2, k: float = 0.5) -> Features:
    items = (
        Feature("svc", "latency", "q1", zero_when_empty=True),
        Feature("svc", "heap", "q2"),
    )
    return Features(15, items, Relative(history, active, {"svc.latency": k}))


def judged(latency: list[float], features: Features | None = None) -> Segment:
    rows = len(latency)
    values = np.array([latency, [100.0 + i for i in range(rows)]], dtype=np.float64).T
    seg = Segment("s", np.arange(rows) * 15 + START, ["svc.latency", "svc.heap"], values)
    return judged_against_recent(seg, features or judging())


def test_without_a_rule_a_segment_is_judged_as_it_is(tmp_path: Path) -> None:
    seg = segment(tmp_path, "a", 10)
    assert judged_against_recent(seg, Features(15, ())) is seg  # model-v1's features.yaml has no rule


def test_the_history_rows_drop_off_and_other_columns_stay(tmp_path: Path) -> None:
    out = judged([1.0] * 10)
    assert len(out.times) == 6 and out.times[0] == START + 4 * 15  # the first 4 rows were only history
    assert out.values[:, 1].tolist() == [104.0 + i for i in range(6)]  # heap: as Prometheus gave it


def test_a_steady_value_reads_0_and_a_jump_its_log_ratio() -> None:
    out = judged([1.0, 1.0, 1.0, 1.0, 1.0, 3.0])
    assert out.values[0, 0] == 0.0  # 1 s against a past of 1 s: nothing new
    assert out.values[1, 0] == pytest.approx(np.log((3.0 + 0.5) / (1.0 + 0.5)))  # k softens: 3 s is ×2.33, not ×3


def test_the_past_is_its_median_so_one_spike_in_it_changes_nothing() -> None:
    out = judged([1.0, 9.0, 1.0, 1.0, 1.0])
    assert out.values[0, 0] == 0.0  # median of 1, 9, 1, 1 is 1


def test_only_moments_with_something_happening_make_the_past() -> None:
    # 0 and empty mean "no request" (zero_when_empty): idle time, or between the lab's scenarios, isn't "fast"
    out = judged([0.0, float("nan"), 2.0, 2.0, 2.0])
    assert out.values[0, 0] == 0.0  # past = the two 2s
    assert judged([0.0, 0.0, 0.0, 2.0, 2.0]).values[0, 0] == pytest.approx(np.log(2.5 / 0.5))  # 1 active < 2: base 0
    assert judged([0.0, 0.0, 2.0, 2.0, float("nan")]).values[0, 0] == pytest.approx(np.log(0.5 / 2.5))  # now: 0


def test_a_slow_afternoon_reads_small_and_a_sudden_fault_large() -> None:
    # The finding behind 8.7: 214 ms is a normal peak on a slow machine, 21 ms a dropped index at quiet hours (C03)
    features = judging(history=120, active=20, k=0.005)
    slow_afternoon = judged(list(np.linspace(0.150, 0.214, 121)), features).values[0, 0]
    fault_at_night = judged([0.0016] * 120 + [0.021], features).values[0, 0]
    assert slow_afternoon < 0.25 < 1.0 < fault_at_night


def test_a_column_the_rule_names_must_be_there() -> None:
    seg = Segment("s", np.arange(5) * 15 + START, ["svc.heap"], np.zeros((5, 1)))
    with pytest.raises(DatasetError, match="no column 'svc.latency'"):
        judged_against_recent(seg, judging())


def test_a_segment_shorter_than_its_history_has_no_rows_left() -> None:
    out = judged([1.0, 1.0, 1.0])
    assert len(out.times) == 0 and out.values.shape == (0, 2)
