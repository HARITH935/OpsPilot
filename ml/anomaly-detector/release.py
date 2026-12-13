"""Pack trained models into one file for a GitHub Release (step 8.3d, ADR 0021 decision 7).

    uv run python release.py --models out/day1-day2-day3 \\
        --data data/normal/day1 --data data/normal/day2 --data data/normal/day3 --version model-v1 --out out/release

--models: a train.py output folder with a model for every service. --data: the days it was trained on (checked
against the fingerprint in each training.json). Writes <out>/<version>.tar and <out>/<version>.tar.sha256 (check it
with: shasum -a 256 -c <version>.tar.sha256). The archive is reproducible: built again from the same files, it has
the same sha256.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from opspilot_detector.dataset import DatasetError
from opspilot_detector.release import ReleaseError, build, sha256_of


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--models", type=Path, required=True, help="train.py's output folder")
    parser.add_argument(
        "--data", type=Path, action="append", required=True, help="a day the models were trained on (repeatable)"
    )
    parser.add_argument("--version", required=True, help="model-v1, model-v2, ...: the release's tag")
    parser.add_argument("--out", type=Path, required=True, help="folder for the archive and its .sha256")
    args = parser.parse_args(argv)

    try:
        archive, manifest = build(args.models, args.data, args.version, args.out)
    except (ReleaseError, DatasetError) as e:
        print(f"can't release: {e}", file=sys.stderr)
        return 2

    print(
        f"{manifest.version}: {len(manifest.services)} services, trained on {len(manifest.data)} segments "
        f"(sha256 {manifest.dataset_sha256[:12]})"
    )
    for service, entry in manifest.services.items():
        print(
            f"  {service:18} run {entry.mlflow_run_id[:8]}  line {entry.threshold:.5f}  "
            f"best epoch {entry.best_epoch} of {entry.epochs}  {entry.features} features"
        )
    digest = sha256_of(archive)
    checksum = archive.with_name(archive.name + ".sha256")
    checksum.write_text(f"{digest}  {archive.name}\n")  # two spaces: the format shasum -c reads
    print(f"{archive}: {archive.stat().st_size:,} bytes, {len(manifest.files) + 1} files")
    print(f"sha256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
