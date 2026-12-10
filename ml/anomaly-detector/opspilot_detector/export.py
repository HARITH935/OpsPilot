"""From Prometheus to a table: every feature over a time range, one row per step (step 8.1b, ADR 0021).

One file per run: a column per feature ("order-service.latency_p95_s"), a row every 15 s. An empty cell means "no
data at that moment"; a column with no data at all means a wrong query, and the export says so.
"""

from __future__ import annotations

import csv
import gzip
import io
from dataclasses import dataclass
from pathlib import Path

from opspilot_detector.features import Features
from opspilot_detector.prometheus import RangeQuery

MAX_POINTS = 10_000  # Prometheus refuses a range of more than 11,000 points per series; longer ranges go in pieces


@dataclass
class Table:
    times: list[int]  # unix seconds, every step from start to end
    columns: dict[str, list[float | None]]  # a value per time; None = no data then

    def empty_columns(self) -> list[str]:
        return [name for name, values in self.columns.items() if all(v is None for v in values)]

    def filled(self, name: str) -> float:
        """The share of moments with a value, 0 to 1."""
        values = self.columns[name]
        return sum(v is not None for v in values) / len(values) if values else 0.0

    def write_csv_gz(self, path: Path) -> None:
        text = io.StringIO()
        writer = csv.writer(text, lineterminator="\n")
        writer.writerow(["time", *self.columns])
        for row, at in enumerate(self.times):
            writer.writerow([at, *(_cell(values[row]) for values in self.columns.values())])
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as packed:
            # mtime=0 and no file name inside: the same data gives the same bytes, so a committed file only changes
            # in Git when its numbers do
            packed.write(text.getvalue().encode())


def _cell(value: float | None) -> str:
    return "" if value is None else f"{value:.6g}"  # 6 significant digits: far finer than the noise in these numbers


def pieces(start: int, end: int, step: int, max_points: int = MAX_POINTS) -> list[tuple[int, int]]:
    """Splits start..end into ranges of at most max_points steps each, with no gap and no overlap."""
    out = []
    while start <= end:
        last = min(end, start + step * (max_points - 1))
        out.append((start, last))
        start = last + step
    return out


def collect(prometheus: RangeQuery, features: Features, start: int, end: int) -> Table:
    step = features.step_seconds
    start -= start % step  # on the step grid: rows of different runs line up (…:00, :15, :30, :45)
    times = list(range(start, end + 1, step))
    columns: dict[str, list[float | None]] = {}
    for feature in features.items:
        values: dict[int, float] = {}
        for first, last in pieces(start, end, step):
            values.update(prometheus.range(feature.query, first, last, step))
        columns[feature.column] = [values.get(at) for at in times]
    return Table(times, columns)
