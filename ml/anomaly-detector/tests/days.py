"""Made-up days of normal traffic for the tests: every real feature column, as export.py would write them."""

from collections.abc import Callable
from pathlib import Path

import numpy as np

from opspilot_detector import features as feature_file
from opspilot_detector.export import Table

START = 1_765_360_800  # on the 15 s grid
# The rows a segment spends as history when features.yaml judges some features against their recent past (8.7): a
# made-up segment gets that many more, so 250 rows are left to train and score on, as before
HISTORY = feature_file.load().history_steps

Change = Callable[[dict[str, list[float | None]], int], None]  # edits one segment's columns (segment number) in place


def write_day(
    folder: Path,
    segments: int = 2,
    rows: int = 250 + HISTORY,
    *,
    name: str = "day1",
    seed: int = 0,
    change: Change | None = None,
) -> list[Path]:
    """Slow waves plus a little noise per feature; payment-service.db_wait_s empty for 60 rows (it means 0)."""
    columns = feature_file.load().columns
    rng = np.random.default_rng(seed)
    paths = []
    for n in range(segments):
        steps = np.arange(rows)
        values: dict[str, list[float | None]] = {
            c: (0.5 + 0.3 * np.sin(steps / (10 + i % 7) + n) + rng.normal(0, 0.01, rows)).tolist()
            for i, c in enumerate(columns)
        }
        empty = HISTORY + 30  # after the history, so the empty cells are also scored
        values["payment-service.db_wait_s"][empty : empty + 60] = [None] * 60  # no connection taken: empty, means 0
        if change is not None:
            change(values, n)
        path = folder / f"{name}-segment{n + 1}.csv.gz"
        Table(times=[START + 15 * s + 20_000 * n for s in range(rows)], columns=values).write_csv_gz(path)
        paths.append(path)
    return paths
