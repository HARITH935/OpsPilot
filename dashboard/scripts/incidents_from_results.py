"""Turns the agent's graded chaos run into the Incidents pages' recording (src/types/incidents.ts).

    python3 scripts/incidents_from_results.py ../agent/results/chaos-2026-12-16 ../chaos/scenarios \\
        public/recorded/incidents.json public/recorded/scenarios.json

The input is what the agent concluded about every incident of the graded run (agent step 9.6, saved by
deploy/k3s/agent-report.sh) and how that run graded it. Nothing is invented: each incident is reshaped into what the
agent's GraphQL API returns (camelCase), with two changes: the tools' raw output (`detail`) is left out, as GraphQL
leaves it out, and each incident says which chaos scenario it was recorded during and what that scenario's ground truth
was, so a reader can set the agent's answer beside the truth. The second output is the Chaos Lab's cards (12.7): the
scenarios from the YAML, each with the graded incident that replays it. Standard library only.
"""

import json
import re
import sys
from datetime import datetime
from pathlib import Path

RUN_URL = "https://github.com/HARITH935/OpsPilot/actions/runs/49806040930"
COMMIT = "dba6cb7"  # the commit of that run, as agent/results/chaos-2026-12-16/README.md records it


def records(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def iso(value: str) -> str:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).isoformat().replace("+00:00", "Z")


def scenario_names(directory: Path) -> dict[str, str]:
    """{"C05": "Bad deploy", ...} from the scenarios' YAML (a plain `name:` line each: no YAML library needed)."""
    names = {}
    for path in sorted(directory.glob("C*.yaml")):
        found = re.search(r"^name:\s*(.+?)\s*$", path.read_text(), re.M)
        if found:
            names[path.stem] = found.group(1).strip("\"'")
    return names


def scenario_card(path: Path, graded: dict | None) -> dict:
    """One scenario of chaos/scenarios/*.yaml as the Chaos Lab shows it (plain regexes: no YAML library needed)."""
    text = path.read_text()

    def top(key: str) -> str:
        found = re.search(rf"^{key}:[ \t]*(.+?)[ \t]*$", text, re.M)
        return found.group(1).strip("\"'") if found else ""

    folded = re.search(r"^description:[ \t]*>-?[ \t]*\n((?:[ \t]+.*\n?)+)", text, re.M)
    description = " ".join(line.strip() for line in folded.group(1).splitlines()) if folded else top("description")
    truth = re.search(r"^ground_truth:[ \t]*\n((?:[ \t]+.*\n?)+)", text, re.M)
    block = truth.group(1) if truth else ""

    def inner(key: str) -> str:
        found = re.search(rf"^[ \t]+{key}:[ \t]*(.+?)[ \t]*(?:#.*)?$", block, re.M)
        return found.group(1).strip() if found else ""

    remediation = [r.strip() for r in inner("remediation").strip("[]").split(",") if r.strip()]
    return {
        "id": top("id"),
        "name": top("name"),
        "description": description,
        "public": top("public") == "true",  # the whitelist of Part A section 9: only these may be broken by a visitor
        "truthService": inner("root_service"),
        "truthCategory": inner("category"),
        "remediation": remediation,
        "incidentId": graded["incident"] if graded else None,  # the incident the grader scored for it; None = no alert
        "outcome": graded["outcome"] if graded else None,
    }


def hypothesis(h: dict) -> dict:
    return {
        "id": h["id"],
        "statement": h["statement"],
        "rootService": h["root_service"],
        "category": h["category"],
        "confidence": h["confidence"],
        "supporting": h["supporting"],
        "contradicting": h["contradicting"],
    }


def incident(state: dict, label: dict | None) -> dict:
    alerts = sorted(a["occurred_at"] for a in state["alerts"])
    root = state["root_cause"]
    services = state["affected_services"]
    return {
        "id": state["incident_id"],
        "severity": state["severity"],
        "status": state["status"],
        "service": services[0] if services else None,
        "services": services,
        "startedAt": iso(alerts[0]),
        "resolvedAt": None,  # the agent doesn't resolve incidents yet (Phase 10)
        "mttrSeconds": None,
        "rootCauseSummary": root["statement"] if root else None,
        "rootCause": hypothesis(root) if root else None,
        "hypotheses": [hypothesis(h) for h in state["hypotheses"]],
        "evidence": [  # no `detail`: GraphQL never serves the tools' raw output
            {
                "source": e["source"],
                "summary": e["summary"],
                "query": e["query"],
                "dataRef": e["data_ref"],
                "timestamp": iso(e["timestamp"]),
            }
            for e in state["evidence"]
        ],
        "timeline": [{"at": iso(t["at"]), "step": t["step"], "summary": t["summary"]} for t in state["timeline"]],
        "plan": None,
        "blastRadius": state["blast_radius"],
        "recorded": label,
    }


def main(results: Path, scenarios: Path, out: Path, scenarios_out: Path) -> None:
    grades = json.loads((results / "grades" / "agent-grades.json").read_text())
    names = scenario_names(scenarios)
    truth = {g["id"]: g for g in grades["grades"]}
    scenario_of = {row["incident"]: row["scenario"] for row in grades["incidents"]}

    incidents = []
    for path in sorted(results.glob("*/agent/incidents.jsonl")):
        cluster = path.parent.parent.name
        for state in records(path):
            scenario = scenario_of.get(state["incident_id"])
            root = state["root_cause"]
            label = {  # no scenario was injected when this one alarmed: a false alarm
                "cluster": cluster,
                "scenario": None,
                "scenarioName": None,
                "truthService": None,
                "truthCategory": None,
                "graded": False,
                "outcome": None,
            }
            if scenario and scenario in truth:
                graded = truth[scenario]["incident"] == state["incident_id"]  # the one incident the grader scored
                label = {
                    "cluster": cluster,
                    "scenario": scenario,
                    "scenarioName": names.get(scenario, scenario),
                    "truthService": truth[scenario]["root_service"],
                    "truthCategory": truth[scenario]["category"],
                    "graded": graded,
                    "outcome": truth[scenario]["outcome"] if graded else None,
                }
            label["agentService"] = root["root_service"] if root else None
            label["agentCategory"] = root["category"] if root else None
            incidents.append(incident(state, label))
    incidents.sort(key=lambda i: i["startedAt"], reverse=True)  # newest first, as the list is

    provenance = {
        "kind": "recording",
        "capturedAt": max(i["startedAt"] for i in incidents),
        "note": (
            "What the agent concluded about every incident of the graded chaos run: four CI clusters, "
            "three scenarios each, the agent investigating what the anomaly detector raised. The agent "
            "got 2 of 12 scenarios right (target 8): these are its real answers, wrong ones included, "
            "each beside the scenario it was recorded during."
        ),
        "runUrl": RUN_URL,
        "commit": COMMIT,
    }
    dump = {"indent": 1, "ensure_ascii": False}
    out.write_text(json.dumps({"provenance": provenance, "incidents": incidents}, **dump) + "\n")
    print(f"{len(incidents)} incidents -> {out} ({out.stat().st_size // 1024} KB)")

    cards = [scenario_card(path, truth.get(path.stem)) for path in sorted(scenarios.glob("C*.yaml"))]
    scenarios_out.write_text(json.dumps({"provenance": provenance, "scenarios": cards}, **dump) + "\n")
    print(f"{len(cards)} scenarios ({sum(c['public'] for c in cards)} public) -> {scenarios_out}")


if __name__ == "__main__":
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]))
