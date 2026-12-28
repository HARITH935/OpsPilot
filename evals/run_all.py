"""Phase 13's harness (ADR 0036): plan the benchmark, dispatch graded runs, collect them, write RESULTS.md.

  uv run python run_all.py plan --runs 5                       what it would cost (an estimate); calls nothing
  uv run python run_all.py dispatch --config memory-on --ref main
                                                               dry run: prints the command it would run
  uv run python run_all.py dispatch --config memory-on --ref main --go
                                                               really dispatches ONE graded run (spends Gemini quota)
  uv run python run_all.py next [--go]                         today's run of the ten approved ones, if one is due
                                                               (the benchmark workflow does this every morning)
  uv run python run_all.py collect --run-id 123 --config memory-on --kind benchmark
  uv run python run_all.py report [--price-per-mtok 0.3]

A graded run is never dispatched without --go, and never while another dispatched chaos run is going.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from opspilot_evals.orchestrate import collect, dispatch, next_run, plan, write_report
from opspilot_evals.runs import CONFIGS, KINDS

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("plan", help="the cost of a benchmark, as an estimate")
    p.add_argument("--runs", type=int, default=5, help="graded runs per config (ADR 0036: 5)")
    p.add_argument("--configs", nargs="+", default=list(CONFIGS), choices=CONFIGS)

    p = sub.add_parser("dispatch", help="start ONE graded run (dry run unless --go)")
    p.add_argument("--config", required=True, choices=CONFIGS)
    p.add_argument("--ref", required=True, help="the branch or tag to run: the frozen commit's")
    p.add_argument("--go", action="store_true", help="really dispatch: this spends Gemini quota")

    p = sub.add_parser("next", help="start today's benchmark run, if one is due (dry run unless --go)")
    p.add_argument("--go", action="store_true", help="really dispatch: this spends Gemini quota")

    p = sub.add_parser("collect", help="store a finished graded run")
    p.add_argument("--run-id", required=True)
    p.add_argument("--config", required=True, choices=CONFIGS)
    p.add_argument("--kind", required=True, choices=KINDS)
    p.add_argument("--note", default="")

    p = sub.add_parser("report", help="write results/<date>.json and RESULTS.md from every stored run")
    p.add_argument("--price-per-mtok", type=float, default=None, help="a price per million tokens; none = free tier")

    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            for key, value in plan(args.runs, args.configs).items():
                print(f"{key}: {value}")
        elif args.command == "dispatch":
            print(dispatch(args.config, args.ref, args.go))
        elif args.command == "next":
            print(next_run(args.go, datetime.now(UTC)))
        elif args.command == "collect":
            print(f"stored: {collect(args.run_id, args.config, args.kind, RESULTS, args.note)}")
        else:
            json_path, md_path = write_report(RESULTS, HERE / "RESULTS.md", args.price_per_mtok)
            print(f"wrote {json_path} and {md_path}")
    except (ValueError, RuntimeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
