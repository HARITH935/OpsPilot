"""Trains the detector: one LSTM autoencoder per service on days of normal data (steps 8.2c, 8.3c; ADR 0021).

    uv run python train.py --data data/normal/day1 --data data/normal/day2 --out out/day1-day2
    uv run python train.py --data data/normal/day1 --out out/quick --service order-service --epochs 3

--data: a folder of one day's exported segments (*.csv.gz, from the normal-traffic workflow); repeat it for more
days (each day is split 80/20 by time per segment, as one). For each service
<out>/<service>/ gets model.pt, scaler.json, detector.json (the alarm line) and training.json, and MLflow records
the run in <out>/mlflow.db (a local file, no server).
Look at the runs, their settings and loss curves in a browser:

    uv run mlflow ui --backend-store-uri sqlite:///out/day1/mlflow.db     # then http://127.0.0.1:5000
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from opspilot_detector import features as feature_file
from opspilot_detector.dataset import DatasetError
from opspilot_detector.training import Settings, dataset_hash, load_segments, train_service


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--data", type=Path, action="append", required=True, help="a folder with one day's segments; repeatable"
    )
    parser.add_argument("--out", type=Path, required=True, help="folder for the models and mlflow.db")
    parser.add_argument("--service", action="append", help="only this service (repeatable); default: all")
    defaults = Settings()
    parser.add_argument("--epochs", type=int, default=defaults.epochs, help="at most this many (early stopping)")
    parser.add_argument("--patience", type=int, default=defaults.patience, help="epochs without improvement")
    parser.add_argument("--batch-size", type=int, default=defaults.batch_size)
    parser.add_argument("--learning-rate", type=float, default=defaults.learning_rate)
    parser.add_argument("--seed", type=int, default=defaults.seed)
    args = parser.parse_args(argv)

    settings = Settings(
        epochs=args.epochs,
        patience=args.patience,
        batch_size=args.batch_size,
        learning_rate=args.learning_rate,
        seed=args.seed,
    )
    features = feature_file.load()
    unknown = sorted(set(args.service or []) - set(features.services))
    if unknown:
        parser.error(f"unknown service {unknown[0]!r}; there are {', '.join(features.services)}")
    # The models only make sense with the file they were trained on (a `relative` rule changes the numbers, 8.7): it
    # goes next to them, and evaluate.py and release.py take it from there, not from the repo's copy of the day
    trained_with = feature_file.FILE.read_bytes()
    saved = args.out / "features.yaml"
    if saved.is_file() and saved.read_bytes() != trained_with:
        parser.error(f"{saved} is another features.yaml: models of different features can't share a folder")
    args.out.mkdir(parents=True, exist_ok=True)
    saved.write_bytes(trained_with)

    try:
        segments, paths = load_segments(args.data, features.step_seconds)
        fingerprint = dataset_hash(paths)
        days = " + ".join(map(str, args.data))
        rows = sum(len(s.times) for s in segments)
        print(f"{len(segments)} segments from {days}, {rows} rows, sha256 {fingerprint[:12]}")
        for service in args.service or features.services:
            print(f"{service}: training ...", flush=True)
            t = train_service(segments, features, service, settings, args.out, fingerprint)
            print(
                f"  {len(t.columns)} features, {t.train_windows} training / {t.val_windows} validation windows "
                f"({t.gaps} left out for gaps)"
            )
            print(f"  best epoch {t.best_epoch} of {t.epochs}, validation loss {t.best_val_loss:.5f}, {t.seconds} s")
            print(f"  alarm line {t.threshold:.5f} (99.5th percentile of the validation windows' newest-minute scores)")
    except DatasetError as e:
        print(f"the data can't be used: {e}", file=sys.stderr)
        return 2
    print(f"done: {args.out}/<service>/, runs in {args.out}/mlflow.db")
    return 0


if __name__ == "__main__":
    sys.exit(main())
