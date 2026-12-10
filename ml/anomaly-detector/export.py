"""Exports the detector's features from Prometheus into a CSV.gz (step 8.1b, ADR 0021).

    uv run python export.py --list                      # every feature and its query; touches nothing
    uv run python export.py --prometheus http://localhost:9090 \\
        --start 2026-12-10T10:00:00Z --end 2026-12-10T15:00:00Z --out data/normal/day1-slice0.csv.gz

--start / --end: ISO 8601 (with Z or an offset) or unix seconds. The file has a column per feature and a row every
15 s. Exit code 1 if a feature had no data at all in the whole range (a wrong query, or something not scraped): the
file is still written, so it can be looked at.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

from opspilot_detector import features as feature_file
from opspilot_detector.export import collect
from opspilot_detector.prometheus import HttpPrometheus, PrometheusError


def moment(text: str) -> int:
    """Unix seconds from "1765360800" or "2026-12-10T10:00:00Z"."""
    if text.isdigit():
        return int(text)
    at = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if at.tzinfo is None:
        raise argparse.ArgumentTypeError(f"{text}: give a time zone (Z or +hh:mm), or the time is a guess")
    return int(at.timestamp())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true", help="print every feature and its query; touch nothing")
    parser.add_argument("--prometheus", help="Prometheus URL, e.g. http://localhost:9090")
    parser.add_argument("--start", type=moment, help="first moment (ISO 8601 or unix seconds)")
    parser.add_argument("--end", type=moment, help="last moment (ISO 8601 or unix seconds)")
    parser.add_argument("--out", type=Path, help="the CSV.gz to write")
    args = parser.parse_args(argv)

    features = feature_file.load()
    if args.list:
        for f in features.items:
            print(f"{f.column}\n    {f.query}")
        count, services = len(features.items), len(features.services)
        print(f"{count} features, {services} services, a row every {features.step_seconds} s")
        return 0

    if not (args.prometheus and args.start is not None and args.end is not None and args.out):
        parser.error("an export needs --prometheus, --start, --end and --out")
    if args.end <= args.start:
        parser.error("--end must be after --start")

    try:
        table = collect(HttpPrometheus(args.prometheus), features, args.start, args.end)
    except PrometheusError as e:
        print(f"Prometheus refused or couldn't be reached: {e}", file=sys.stderr)
        return 2
    table.write_csv_gz(args.out)

    hours = (table.times[-1] - table.times[0]) / 3600 if table.times else 0
    print(f"{args.out}: {len(table.times)} rows ({hours:.2f} h), {len(table.columns)} features")
    for name in table.columns:
        print(f"  {table.filled(name):6.1%}  {name}")  # how much of the range each feature has data for
    empty = table.empty_columns()
    if empty:
        print(f"NO DATA AT ALL for {len(empty)} feature(s): {', '.join(empty)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
