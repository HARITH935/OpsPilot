"""From exported CSV.gz files to one service's training windows (step 8.2b, ADR 0021 decision 6).

Each file is one segment of normal traffic (export.py): a row every 15 s, a column per feature, an empty cell where
Prometheus had no value. For one service this module
- takes that service's columns (features.yaml decides which and in what order),
- reads an empty cell as 0 where features.yaml says empty means "nothing happened" (no request → no latency),
- splits every segment by time: the first 80 % for training, the last 20 % for validation, so every part of the day
  is in both halves and no validation window overlaps a training one,
- fits min-max scaling on the training rows only (validation must stay data the model has never seen),
- cuts each part into overlapping windows of 40 steps, leaving out every window with a gap in it.
"""

from __future__ import annotations

import csv
import gzip
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from pydantic import BaseModel, ConfigDict, model_validator

from opspilot_detector.features import Features
from opspilot_detector.model import WINDOW

VALIDATION_SHARE = 0.2  # the last 20 % of each segment (B4: 80/20 by time)


class DatasetError(ValueError):
    """The data can't be used as it is (wrong file, missing column, too little of it)."""


@dataclass(frozen=True)
class Segment:
    name: str  # the file's name without .csv.gz, e.g. "day1-segment3"
    times: np.ndarray  # unix seconds, one per row
    columns: list[str]
    values: np.ndarray  # (rows, columns), float64; NaN = no data at that moment


def load(path: Path, step_seconds: int = 15) -> Segment:
    """One exported CSV.gz. Its rows must be exactly `step_seconds` apart: a jump means it isn't one segment."""
    with gzip.open(path, "rt", newline="") as text:
        rows = list(csv.reader(text))
    if not rows or rows[0][:1] != ["time"]:
        raise DatasetError(f"{path}: not an export (the first column must be 'time')")
    header, body = rows[0], rows[1:]
    if not body:
        raise DatasetError(f"{path}: no rows")
    for number, row in enumerate(body, start=2):
        if len(row) != len(header):
            raise DatasetError(f"{path}: line {number} has {len(row)} cells, the header {len(header)}")
    times = np.array([int(row[0]) for row in body], dtype=np.int64)
    if np.any(np.diff(times) != step_seconds):
        raise DatasetError(f"{path}: the rows are not all {step_seconds} s apart")
    values = np.array([[float(cell) if cell else np.nan for cell in row[1:]] for row in body], dtype=np.float64)
    return Segment(name=path.name.removesuffix(".csv.gz"), times=times, columns=header[1:], values=values)


def service_columns(features: Features, service: str) -> list[str]:
    """One service's columns in features.yaml's order: the order its model sees them in, in training and serving."""
    columns = [f.column for f in features.items if f.service == service]
    if not columns:
        raise DatasetError(f"no service {service!r} in the features; there are {features.services}")
    return columns


def columns_of(segment: Segment, columns: list[str]) -> np.ndarray:
    """The segment's values for these columns, in this order: (rows, len(columns))."""
    missing = [c for c in columns if c not in segment.columns]
    if missing:
        raise DatasetError(f"{segment.name} has no column {missing[0]!r}: exported with another features.yaml?")
    return segment.values[:, [segment.columns.index(c) for c in columns]]


def read_empty_as_zero(rows: np.ndarray, columns: list[str], zero_when_empty: Collection[str]) -> np.ndarray:
    """A copy of (rows, columns) where the empty cells of `zero_when_empty` columns are 0 (features.yaml says why).

    Training and serving both go through here, so they read an empty cell the same way. Empty cells of other columns
    stay NaN: real gaps.
    """
    out = rows.copy()
    for index, column in enumerate(columns):
        if column in zero_when_empty:
            out[np.isnan(out[:, index]), index] = 0.0
    return out


def judged_against_recent(segment: Segment, features: Features) -> Segment:
    """The segment with features.yaml's `relative` columns judged against their own recent past (step 8.7, ADR 0021
    addendum 9), and its first `history_steps` rows dropped: they are only the history of the rows after them.

    A latency of 200 ms is normal on a slow machine at the daily peak and a fault at night; against the same feature's
    last 30 minutes, the slow machine's afternoon is ~0 and a sudden fault stands out. log((x + k) / (base + k)): base
    is the median of the positive values before (0 = nothing happened: no request, idle between the lab's scenarios),
    k softens small numbers (a quiet hour's 2 → 4 ms is not "twice as slow"). Training, evaluate.py and serving all
    come through here, so they compute the same numbers. Without a rule: the segment itself.
    """
    rule = features.relative
    if rule is None:
        return segment
    back, values = rule.history_steps, segment.values.copy()
    for column, k in rule.softening.items():
        if column not in segment.columns:
            raise DatasetError(f"{segment.name} has no column {column!r}: exported with another features.yaml?")
        index = segment.columns.index(column)
        x = np.nan_to_num(values[:, index], nan=0.0)  # these are all zero_when_empty (features.load checks)
        out = np.full(len(x), np.nan)
        for t in range(back, len(x)):
            past = x[t - back : t]
            past = past[past > 0]
            base = float(np.median(past)) if len(past) >= rule.min_active else 0.0
            out[t] = np.log((x[t] + k) / (base + k))
        values[:, index] = out
    return Segment(name=segment.name, times=segment.times[back:], columns=segment.columns, values=values[back:])


class Scaler(BaseModel):
    """Min-max scaling: each feature's training minimum becomes 0, its maximum 1.

    Saved next to the model as JSON, because serving must scale live numbers exactly the same way. A feature that
    never moved in training (restarts: always 0) keeps its own unit instead of dividing by zero: a restart in serving
    then shows up as 1.0, a 5xx share of 0.3 as 0.3.
    """

    model_config = ConfigDict(frozen=True)

    columns: list[str]
    minimum: list[float]
    maximum: list[float]

    @model_validator(mode="after")
    def _one_value_per_column(self) -> Scaler:
        if not len(self.columns) == len(self.minimum) == len(self.maximum):
            raise ValueError("columns, minimum and maximum must have the same length")
        if any(low > high for low, high in zip(self.minimum, self.maximum, strict=True)):
            raise ValueError("a minimum is above its maximum")
        return self

    @classmethod
    def fit(cls, columns: list[str], rows: np.ndarray) -> Scaler:
        """From the training rows (rows, columns); gaps (NaN) are ignored."""
        if rows.ndim != 2 or rows.shape[1] != len(columns):
            raise DatasetError(f"expected rows × {len(columns)} columns, got shape {rows.shape}")
        empty = [c for c, has in zip(columns, (~np.isnan(rows)).any(axis=0), strict=True) if not has]
        if empty:
            raise DatasetError(f"no training value at all for {empty[0]!r}")
        return cls(columns=columns, minimum=np.nanmin(rows, axis=0).tolist(), maximum=np.nanmax(rows, axis=0).tolist())

    @property
    def constant_columns(self) -> list[str]:
        """The features that never moved in training."""
        return [c for c, low, high in zip(self.columns, self.minimum, self.maximum, strict=True) if low == high]

    def transform(self, rows: np.ndarray) -> np.ndarray:
        """(rows, columns) → scaled float32, the type the model takes. Gaps stay NaN; values outside the training
        range land below 0 or above 1 (serving doesn't clip them either: ADR 0021 addendum 7)."""
        if rows.ndim != 2 or rows.shape[1] != len(self.columns):
            raise DatasetError(f"expected rows × {len(self.columns)} columns, got shape {rows.shape}")
        low, high = np.array(self.minimum), np.array(self.maximum)
        span = np.where(high > low, high - low, 1.0)
        return ((rows - low) / span).astype(np.float32)


def windows(rows: np.ndarray, length: int = WINDOW) -> tuple[np.ndarray, int]:
    """Every run of `length` consecutive rows (one step apart, so they overlap), except those containing a gap.

    Returns the windows, shaped (windows, length, columns), and how many were left out because of a gap.
    """
    every, complete = windows_in_order(rows, length)
    return np.ascontiguousarray(every[complete]), int((~complete).sum())


def windows_in_order(rows: np.ndarray, length: int = WINDOW) -> tuple[np.ndarray, np.ndarray]:
    """Every run of `length` consecutive rows, gaps included, and which of them are complete (no gap).

    Window k ends at row k + length - 1: one window per step from the first full one, in time order, as a live
    detector sees them. Returns (windows, length, columns) as a read-only view, and a bool per window.
    """
    if len(rows) < length:
        return np.empty((0, length, rows.shape[1]), dtype=rows.dtype), np.zeros(0, dtype=bool)
    # A view, not a copy: window k is rows[k : k + length]. numpy puts the window's steps last, so move them to the
    # middle: (windows, steps, columns), the order the model reads.
    every = np.lib.stride_tricks.sliding_window_view(rows, length, axis=0).transpose(0, 2, 1)
    return every, ~np.isnan(every).any(axis=(1, 2))


def scaled_windows(
    segment: Segment, scaler: Scaler, zero_when_empty: Collection[str], length: int = WINDOW
) -> tuple[np.ndarray, np.ndarray]:
    """One segment's windows for a trained model, in time order: the way serving will see them.

    Scaled with the model's *saved* scaler (scaling afresh would make every window look anomalous), empty cells read
    as training read them. Returns the complete windows (windows, length, columns), float32, and a bool per step
    saying which steps have one (False = a gap in that window: no score, which breaks a run of breaches).
    """
    rows = read_empty_as_zero(columns_of(segment, scaler.columns), scaler.columns, zero_when_empty)
    every, complete = windows_in_order(scaler.transform(rows), length)
    return np.ascontiguousarray(every[complete]), complete


@dataclass(frozen=True)
class Prepared:
    columns: list[str]
    scaler: Scaler
    train: np.ndarray  # (windows, steps, columns), float32
    val: np.ndarray
    gaps: int  # windows left out because a value was missing


def prepare(
    segments: list[Segment],
    columns: list[str],
    *,
    zero_when_empty: Collection[str] = (),
    val_share: float = VALIDATION_SHARE,
    length: int = WINDOW,
) -> Prepared:
    """One service's training and validation windows from all segments, scaled with training-only numbers.

    `zero_when_empty`: the columns whose empty cells mean 0 (Features.zero_when_empty).
    """
    if not segments:
        raise DatasetError("no segments")
    if not 0 < val_share < 1:
        raise DatasetError(f"val_share must be between 0 and 1, got {val_share}")

    parts = []
    for segment in segments:
        rows = read_empty_as_zero(columns_of(segment, columns), columns, zero_when_empty)
        cut = round(len(rows) * (1 - val_share))  # by time: the rows are in time order
        parts.append((rows[:cut], rows[cut:]))
    scaler = Scaler.fit(columns, np.concatenate([train_rows for train_rows, _ in parts]))

    train, val, gaps = [], [], 0
    for train_rows, val_rows in parts:
        # Windows are cut inside each part, never across the cut or from one segment into the next
        for rows, out in ((train_rows, train), (val_rows, val)):
            cut_windows, left_out = windows(scaler.transform(rows), length)
            out.append(cut_windows)
            gaps += left_out
    prepared = Prepared(columns, scaler, np.concatenate(train), np.concatenate(val), gaps)
    if len(prepared.train) == 0 or len(prepared.val) == 0:
        raise DatasetError(
            f"too little data: {len(prepared.train)} training and {len(prepared.val)} validation windows "
            f"({gaps} left out for gaps); each part of a segment needs at least {length} rows without a gap"
        )
    return prepared
