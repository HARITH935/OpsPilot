"""How often the detector would raise a (false) alarm on a normal day (step 8.3b, ADR 0021).

    uv run python evaluate.py --data data/normal/day2 --models out/day1
    uv run python evaluate.py --data data/normal/day2 --models out/day1 --out out/day1/day2-report.json

--models: a train.py output folder (<service>/model.pt, scaler.json, detector.json). Every service with a model is
run over every segment of --data, one window per 15 s, the way serving would. On a normal day every alarm is false.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from opspilot_detector import features as feature_file
from opspilot_detector.dataset import DatasetError
from opspilot_detector.evaluation import evaluate
from opspilot_detector.training import load_segments

TARGET = 0.05  # Phase 8: false-positive rate < 5 % over 24 h of normal traffic


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, required=True, help="folder with a normal day's segments (*.csv.gz)")
    parser.add_argument("--models", type=Path, required=True, help="train.py's output folder")
    parser.add_argument("--out", type=Path, help="also write the full report as JSON here")
    args = parser.parse_args(argv)

    # The features the models were trained on: train.py and a release keep them next to the models (8.7: a `relative`
    # rule changes the numbers, so the repo's file of today could score a model on numbers it never saw)
    own = args.models / "features.yaml"
    features_file = own if own.is_file() else feature_file.FILE
    features = feature_file.load(features_file)
    try:
        segments, _ = load_segments(args.data, features.step_seconds)
        report = evaluate(segments, args.models, features, data=str(args.data))
    except DatasetError as e:
        print(f"can't evaluate: {e}", file=sys.stderr)
        return 2

    hours = report.steps * features.step_seconds / 3600
    print(f"{len(segments)} segments from {args.data}: {report.steps} steps ({hours:.1f} h), models from {args.models}")
    print(f"features: {features_file}")
    print(
        f"{'service':18} {'scored':>7} {'over line':>10} {'alarm on':>9} {'alarms':>7} {'longest':>8}  false-alarm rate"
    )
    for s in report.services:
        print(
            f"{s.service:18} {s.scored:7d} {s.over_line:10d} {s.alarm_steps:9d} {s.alarms:7d} "
            f"{s.longest_alarm_steps * features.step_seconds // 60:6d} m  {s.false_alarm_rate:6.2%}"
        )
    blank = ""
    print(
        f"{'any service':18} {report.steps:7d} {blank:10} {report.any_alarm_steps:9d} {blank:7} {blank:8}  "
        f"{report.any_alarm_rate:6.2%}"
    )
    met = all(s.false_alarm_rate < TARGET for s in report.services) and report.any_alarm_rate < TARGET
    print(f"target < {TARGET:.0%}: {'met' if met else 'MISSED'}")
    for s in report.services:
        if s.worst is not None:
            at = datetime.fromtimestamp(s.worst.time, UTC).strftime("%H:%M")
            blamed = ", ".join(f"{g.column.split('.', 1)[1]} {g.ratio:.1f}×" for g in s.worst.signals)
            print(
                f"  worst {s.service}: {s.worst.segment} {at} UTC, score {s.worst.score:.4f} "
                f"({s.worst.score / s.threshold:.1f}× the line): {blamed}"
            )
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report.model_dump_json(indent=2) + "\n")
        print(f"report: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
