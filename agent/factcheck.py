"""Does the agent SEE what decides each scenario? (step 9.10, ADR 0039)

    uv run python factcheck.py --run results/C01-C03 --run results/C04-C06 ...

Runs on a chaos run's folders, with the model off (no Gemini): for each scenario it takes the incident grading would
take (app/grading.py) and searches the evidence of its looks after the fault for the deciding facts below. They were
written down in ADR 0039 before the first such run. It says nothing about the answer, only whether a careful reader
could have found it. The agent never sees this file's facts: they are in no prompt, and the image doesn't carry it.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from app.grading import GradingError, grade_fault, load_run

NEEDED = 10  # of 12, before a graded run may be asked for

_UP = r"[^;]*? UP to"
# Every pattern must match one evidence summary (code's own words: app/comparison.py, app/investigation.py)
FACTS: dict[str, list[str]] = {
    "C01": [r"^payment-service: .*env DB_URL: "],
    "C02": [r"^heap that .*inventory-service [^;]*CLIMBING"],
    "C03": [rf"^p95 latency per endpoint: .*order-service GET /api/orders{_UP}", r"^order-service: .*rolled out"],
    "C04": [rf"^time for one send request to Kafka[^:]*: (?!.*(?:order|inventory)-service UP).*payment-service{_UP}"],
    "C05": [rf"^share of 5xx answers: .*order-service{_UP}", r"^order-service: .*the pod template changed"],
    "C06": [r"^database connections allowed.*order-service DOWN to 2 ", rf"^wait for a database.*order-service{_UP}"],
    "C07": [rf"^Kafka consumer lag.*inventory-service{_UP}", rf"^time to handle one Kafka.*inventory-service{_UP}"],
    "C08": [rf"^CPU cores: .*inventory-service{_UP}"],
    "C09": [r"^pods ready: .*redis DOWN to 0 "],
    "C10": [r"^api-gateway: .*env JWT_PUBLIC_KEY_FILE: "],
    "C11": [r"^order-service: .*Started WITHOUT a rollout"],
    "C12": [rf"^share of failed calls.*payment-service[^;]*{_UP}", rf"^orders cancelled.*PAYMENT_FAILED{_UP}"],
}


def missing_facts(scenario: str, summaries: list[str]) -> list[str]:
    """The scenario's deciding facts that no summary states."""
    return [p for p in FACTS[scenario] if not any(re.search(p, s) for s in summaries)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", type=Path, action="append", required=True, help="one cluster's chaos-results folder")
    args = parser.parse_args(argv)
    seen = 0
    for run in args.run:
        try:
            faults, alarms, incidents, _ = load_run(run)
        except GradingError as e:
            print(f"cannot check: {e}", file=sys.stderr)
            return 2
        for fault in faults:
            found = grade_fault(fault, alarms, incidents).incident
            incident = next((i for i in incidents if i.incident_id == found), None)
            if incident is None or fault.injected_at is None:
                print(f"{fault.id}  NO INCIDENT")
                continue
            start = fault.injected_at  # the looks at a moment before the fault can't show it
            missing = missing_facts(fault.id, [e.summary for e in incident.evidence if e.timestamp >= start])
            seen += not missing
            print(
                f"{fault.id}  {'SEEN' if not missing else 'MISSING ' + ' AND '.join(missing)} ({incident.looks} looks)"
            )
    print(f"\n{seen} scenarios show their deciding fact (needed: {NEEDED})")
    return 0 if seen >= NEEDED else 1


if __name__ == "__main__":
    sys.exit(main())
