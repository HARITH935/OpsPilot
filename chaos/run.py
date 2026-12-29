"""Phase 7's failure lab from the command line (ADR 0018). From the chaos/ folder:

  uv run python run.py --list                                    # the scenarios and their right answers
  uv run python run.py --dry-run --scenario C12                  # checks it and prints what it would do; no cluster
  uv run python run.py --scenario C11 C12 --prometheus http://localhost:9090 --shop http://localhost
  uv run python run.py --all ...                                 # every scenario, in id order
  uv run python run.py --scenario C01 --remediate ...            # Phase 10's acceptance: the agent's plan answered

A real run needs the cluster in kubectl's current context with Chaos Mesh (deploy/k3s/chaos-up.sh), Prometheus at
--prometheus, the front door at --shop, and DEMO_USERS_PASSWORD in the environment for Locust's logged-in shoppers.
Optional: --grafana URL marks each fault on the dashboards, as Grafana's admin with GRAFANA_ADMIN_PASSWORD from the
environment (never on the command line, where any process list would show it).
--remediate (Phase 10's acceptance, ADR 0032 addendum 2): a stand-in for the admin answers the agent's plan through
--shop, logged in as the demo admin (DEMO_USERS_PASSWORD), and each fault stays in until the agent's verdict, at most
--watch-at-most seconds (opspilot_chaos/remediation.py). Whether the agent fixed it is reported, never a failure.
In CI that is the chaos workflow.
--shop-has-shoppers and --until-repaired are for a shop a person is in, too (.devcontainer/break.sh, ADR 0046): no
shoppers of this run's own, and the fault stays in until somebody has repaired it, at most --watch-at-most seconds.
Exit code 0 only if every scenario passed; 130 after Ctrl+C, with the fault out again.
"""

from __future__ import annotations

import argparse
import os
import signal
import sys
from datetime import datetime
from pathlib import Path
from types import FrameType

from opspilot_chaos import safety, scenario
from opspilot_chaos.runner import Result, Runner

HERE = Path(__file__).resolve().parent


STOPS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)  # Ctrl+C; a cancelled CI job or `kill`; the terminal was closed


def _interrupt(signum: int, frame: FrameType | None) -> None:
    """SIGTERM and SIGHUP would end Python without running any `finally`, so the fault would stay in. Raised as Ctrl+C
    instead, the runner reverts first. Only the first one counts: a second Ctrl+C must not break into the revert."""
    for stop in STOPS:
        signal.signal(stop, signal.SIG_IGN)
    raise KeyboardInterrupt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inject a chaos scenario, check that it shows, always revert it.")
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--list", action="store_true", help="list the scenarios")
    which.add_argument("--scenario", nargs="+", metavar="CXX", help="scenarios to run, e.g. C11 C12")
    which.add_argument("--all", action="store_true", help="every scenario, in id order")
    parser.add_argument("--dry-run", action="store_true", help="check and print the plan; touch nothing")
    parser.add_argument("--prometheus", help="Prometheus URL, e.g. http://localhost:9090")
    parser.add_argument("--shop", help="the front door, e.g. http://localhost")
    parser.add_argument("--grafana", help="Grafana URL, to mark each fault on the dashboards (GRAFANA_ADMIN_PASSWORD)")
    parser.add_argument("--cooldown", type=float, default=60, help="seconds of rest after each scenario (default 60)")
    parser.add_argument("--results", type=Path, help="a folder for one JSON result per scenario")
    parser.add_argument(
        "--warmup-at-least",
        type=float,
        default=0,
        metavar="SECONDS",
        help="shop at least this long before each fault (the detector needs 10 min to score: 720 when grading it)",
    )
    parser.add_argument(
        "--hold-at-least",
        type=float,
        default=0,
        metavar="SECONDS",
        help="keep each fault in at least this long once it shows (the SLO rules wait 5 min: 420 when grading)",
    )
    parser.add_argument(
        "--remediate",
        action="store_true",
        help="answer the agent's plan as the demo admin and keep each fault in until its verdict (Phase 10)",
    )
    parser.add_argument(
        "--watch-at-most",
        type=float,
        default=1800,
        metavar="SECONDS",
        help="with --remediate or --until-repaired: the longest a fault stays in (default 1800)",
    )
    parser.add_argument(
        "--until-repaired",
        action="store_true",
        help="keep each fault in until somebody has repaired it, e.g. with an approved plan (at most --watch-at-most)",
    )
    parser.add_argument(
        "--shop-has-shoppers",
        action="store_true",
        help="somebody else's shoppers are in the shop: start none, whatever load the scenario asks for",
    )
    args = parser.parse_args(argv)
    if args.remediate and args.until_repaired:
        parser.error("--remediate or --until-repaired: either a stand-in answers the plan, or a person does")

    scenarios = scenario.load_all()
    if args.list:
        for s in scenarios.values():
            truth = s.ground_truth
            print(
                f"{s.id}  {'public ' if s.public else 'private'}  {s.name:<34} root: {truth.root_service} "
                f"({truth.category}) → {' + '.join(truth.remediation)}"
            )
        return 0

    ids = list(scenarios) if args.all else [i.upper() for i in args.scenario]
    unknown = [i for i in ids if i not in scenarios]
    if unknown:
        parser.error(f"unknown scenario(s): {', '.join(unknown)} (known: {', '.join(scenarios)})")
    chosen = [scenarios[i] for i in ids]

    if args.dry_run:
        failed = False
        for s in chosen:
            try:
                safety.check(s)
            except safety.NotAllowed as e:
                print(f"FAIL  {s.id}: refused: {e}")
                failed = True
                continue
            load = "none of its own" if args.shop_has_shoppers else s.load.describe()
            print(f"ok    {s.id} {s.name} (load: {load})")
            for number, action in enumerate(s.inject, start=1):
                print(f"        {number}. {action.describe()}")
            warmup = max(float(s.load.warmup), args.warmup_at_least)  # as the runner does it
            if warmup:
                print(f"        first: {warmup:g} s of shopping")
            print(
                f"        then: signal `{s.signal.query}` > {s.signal.above:g} within {s.signal.within} s, "
                f"keep {max(float(s.duration), args.hold_at_least):g} s, revert, wait for the shop"
            )
            if args.remediate:
                truth = s.ground_truth
                print(
                    f"        with --remediate: approve {' or '.join(truth.remediation)} for {truth.root_service} "
                    f"as the demo admin, reject any other plan; keep the fault until the agent's verdict "
                    f"(at most {args.watch_at_most:g} s)"
                )
            if args.until_repaired:
                print(f"        with --until-repaired: in until somebody repairs it (at most {args.watch_at_most:g} s)")
        return 1 if failed else 0

    if not args.prometheus or not args.shop:
        parser.error("a real run needs --prometheus and --shop")
    grafana_password = os.environ.get("GRAFANA_ADMIN_PASSWORD", "")
    if args.grafana and not grafana_password:
        parser.error("--grafana needs GRAFANA_ADMIN_PASSWORD in the environment")
    demo_password = os.environ.get("DEMO_USERS_PASSWORD", "")
    if args.remediate and not demo_password:
        parser.error("--remediate needs DEMO_USERS_PASSWORD in the environment (the demo admin's login)")
    for stop in STOPS:
        if signal.getsignal(stop) is not signal.SIG_IGN:  # what was switched off before (nohup) stays so
            signal.signal(stop, _interrupt)
    # Imported only for a real run: --list and --dry-run work without a cluster
    from opspilot_chaos.cluster import KubeCluster
    from opspilot_chaos.grafana import GrafanaAnnotations
    from opspilot_chaos.live import NoTraffic, Repaired
    from opspilot_chaos.prom import HttpPrometheus
    from opspilot_chaos.remediation import ShopIncidents, StandIn
    from opspilot_chaos.shop import order_once
    from opspilot_chaos.traffic import LocustTraffic

    def log(line: str) -> None:
        print(line, flush=True)

    cluster = KubeCluster()
    repairs: dict[str, Repaired] = {}  # --until-repaired: the watch of each scenario's run

    def until_repaired(s: scenario.Scenario, _injected: datetime) -> Repaired:
        repairs[s.id] = Repaired(cluster, s)
        return repairs[s.id]

    stand_in = until_repaired if args.until_repaired else None
    if args.remediate:
        incidents = ShopIncidents(args.shop, demo_password)  # one login, kept across the scenarios
        stand_in = lambda s, at: StandIn(incidents, s, at, log=log)  # noqa: E731 (a one-line factory)
    runner = Runner(
        cluster,
        HttpPrometheus(args.prometheus),
        NoTraffic() if args.shop_has_shoppers else LocustTraffic(HERE.parent / "loadgen", args.shop),
        lambda: order_once(args.shop),
        cooldown=args.cooldown,
        warmup_at_least=args.warmup_at_least,
        hold_at_least=args.hold_at_least,
        annotations=GrafanaAnnotations(args.grafana, "admin", grafana_password) if args.grafana else None,
        stand_in=stand_in,
        watch_at_most=args.watch_at_most,
        log=log,
    )
    results: list[Result] = []
    for s in chosen:
        result = Result.begin(s)
        try:
            runner.run(s, result)
        except KeyboardInterrupt:
            state = "the fault is out again" if result.reverted_at else "no fault was in yet"
            print(f"\n{s.id} stopped: {'; '.join(result.errors) or state}", flush=True)
            return 130
        results.append(result)
        if args.results:
            args.results.mkdir(parents=True, exist_ok=True)
            (args.results / f"{s.id}.json").write_text(result.model_dump_json(indent=2))
        if result.passed:
            print(
                f"ok    {s.id}: signal {result.signal_value:g} after {result.seconds_to_signal:g} s, reverted, "
                f"recovered in {result.seconds_to_recover:g} s (order {result.order_after})",
                flush=True,
            )
        else:
            print(f"FAIL  {s.id}: {'; '.join(result.errors)}", flush=True)
        if s.id in repairs:
            who = "repaired by somebody" if repairs[s.id].by_somebody else "repaired by nobody, so the lab took it out"
            print(f"      {s.id}: {who} (in for {result.held_seconds:g} s after it showed)", flush=True)
        if result.remediation is not None:
            r = result.remediation
            outcome = {True: "recovered", False: "not recovered", None: "no verdict"}[r.recovered]
            if r.pull_request:  # a fix (10.4): nothing in the shop changes until a human merges it
                outcome = f"pull request {r.pull_request} for a human to review"
            print(f"      {s.id} remediation: {r.plan or 'no plan approved'}: {outcome}. {r.verdict}", flush=True)
    passed = sum(r.passed for r in results)
    print(f"chaos: {passed} of {len(results)} scenario(s) passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
