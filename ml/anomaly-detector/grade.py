"""The model against the three SLO rules on the chaos scenarios (step 8.5, ADR 0023).

    uv run python grade.py --run results/C01-C03 --run results/C04-C06 --out out/grades

--run: one cluster's chaos-results folder from a graded `chaos` run (repeatable: the run's four clusters). Writes
grades.json and grades.md to --out and prints the table. Fails only on input it can't read; a miss is a result.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from opspilot_detector import features as feature_file
from opspilot_detector.grading import GradingError, grade_runs, table


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", type=Path, action="append", required=True, help="one cluster's chaos-results folder")
    parser.add_argument("--out", type=Path, required=True, help="folder for grades.json and grades.md")
    args = parser.parse_args(argv)
    try:
        report = grade_runs(args.run, feature_file.load().services)
    except GradingError as e:
        print(f"cannot grade: {e}", file=sys.stderr)
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "grades.json").write_text(report.model_dump_json(indent=2) + "\n")
    text = table(report)
    (args.out / "grades.md").write_text(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
