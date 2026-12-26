"""Turns the graded chaos runs into the Evals page's recording (src/types/evals.ts).

    A=../agent/results D=../ml/anomaly-detector/results
    python3 scripts/evals_from_results.py \\
        --detector $D/model-v1-chaos-2026-12-14 --detector $A/chaos-2026-12-16 --detector $A/chaos-2026-12-17 \\
        --detector $A/chaos-2026-12-18 --detector $A/chaos-2026-12-22 --detector $A/chaos-2026-12-23 \\
        --detector $D/model-v2-chaos-2026-12-23 \\
        --agent $A/chaos-2026-12-16 --agent $A/chaos-2026-12-17 --agent $A/chaos-2026-12-18 \\
        --agent $A/chaos-2026-12-22 --agent $A/chaos-2026-12-23 --agent $A/chaos-2026-12-25 \\
        --agent-note "chaos-2026-12-22=not a valid measure of the agent: the model's free daily quota ran out" \\
        --agent-note "chaos-2026-12-25=C04-C06 never ran: their cluster failed during set-up" \\
        --detector-note "model-v2-chaos-2026-12-23=model-v2, the one in use; the samples before it are model-v1" \\
        --scenarios ../chaos/scenarios --out public/recorded/evals.json

Each folder is one graded `chaos` run, committed with its README (ADR 0023, 0027). The detector's numbers come from
`grades/grades.json`, the agent's from `grades/agent-grades.json`; the run's link, commit and date come from the folder's
README and name. Nothing is computed or rounded here: every number is the one the grader wrote, so the page can only
disagree with the committed results if this file is read wrong (src/lib/evals.test.ts checks the shape). One exception: a
run whose own grade job could not run has only each cluster's grades (chaos-2026-12-25); those are added up, the median as
the grader takes it (of the correct answers), and a scenario that never ran is shown as "not run".
Standard library only; the oldest run first, so "Run 1" is the baseline.
"""

import argparse
import json
import re
import statistics
from pathlib import Path

from incidents_from_results import scenario_names

RUN_LINE = re.compile(r"\*\*Run:\*\*\s*\[`?chaos`?\s+\d+\]\((https://github\.com/[^)\s]+/actions/runs/\d+)\)")
CODE_LINE = re.compile(r"\*\*Code:\*\*.*?\bat `([0-9a-f]{7,40})`", re.S)
FOLDER_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})$")


def run_ref(folder: Path, label: str, notes: dict[str, str]) -> dict:
    """Where the numbers come from: the run's link (ADR 0016: a recording always links to the run), commit and date."""
    readme = (folder / "README.md").read_text()
    url = RUN_LINE.search(readme)
    date = FOLDER_DATE.search(folder.name)
    if not url or not date:
        raise SystemExit(f"{folder}: no `**Run:** [chaos <id>](<url>)` line in README.md, or no date in the folder name")
    commit = CODE_LINE.search(readme)
    return {
        "label": label,
        "date": date.group(1),
        "url": url.group(1),
        "commit": commit.group(1) if commit else None,
        "note": notes.get(folder.name),  # what a reader must know before comparing this run with the others
    }


def notes_for(notes: list[str], folders: list[Path]) -> dict[str, str]:
    found = dict(note.split("=", 1) for note in notes)
    if unknown := set(found) - {f.name for f in folders}:
        raise SystemExit(f"a note for a folder that is not given: {sorted(unknown)}")
    return found


def ordered(folders: list[Path]) -> list[Path]:
    return sorted(folders, key=lambda f: f.name[-10:])  # the date ends the folder name


def detector_sample(folder: Path, label: str, notes: dict[str, str]) -> dict:
    data = json.loads((folder / "grades" / "grades.json").read_text())
    model, rules = data["model"], data["rules"]
    return {
        "run": run_ref(folder, label, notes),
        "graded": model["graded"],
        "model": {
            "detected": model["detected"],
            "medianSeconds": model["median_seconds"],
            "rightService": model["right_service"],
            "noisyBefore": model["noisy_before"],
        },
        "rules": {"detected": rules["detected"], "medianSeconds": rules["median_seconds"]},
        "perScenario": {
            g["id"]: {"detected": g["model"]["detected"], "seconds": g["model"]["seconds"], "rulesDetected": g["rules"]["detected"]}
            for g in data["grades"]
        },
    }


def agent_grades(folder: Path) -> dict:
    """The run's grades: the grader's own file, or each cluster's added up when the run has no common one."""
    whole = folder / "grades" / "agent-grades.json"
    if whole.exists():
        return json.loads(whole.read_text())
    parts = [json.loads(f.read_text()) for f in sorted(folder.glob("C*/agent-grades/agent-grades.json"))]
    if not parts:
        raise SystemExit(f"{folder}: no agent-grades.json, neither for the run nor for its clusters")
    summary = dict(parts[0]["summary"])
    for part in parts[1:]:
        for key, value in part["summary"].items():
            if key not in ("target", "median_seconds_to_conclusion"):
                summary[key] += value
    grades = [g for part in parts for g in part["grades"]]
    times = [g["seconds_to_conclusion"] for g in grades if g["outcome"] == "correct" and g["seconds_to_conclusion"] is not None]
    summary["median_seconds_to_conclusion"] = statistics.median(times) if times else None  # as agent/app/grading.py
    return {"grades": grades, "incidents": [i for part in parts for i in part["incidents"]], "summary": summary}


NOT_RUN = {"outcome": "not run", "service": None, "category": None, "secondsToConclusion": None}


def agent_run(folder: Path, label: str, notes: dict[str, str]) -> dict:
    data = agent_grades(folder)
    s = data["summary"]
    return {
        "run": run_ref(folder, label, notes),
        "graded": s["graded"],
        "correct": s["correct"],
        "target": s["target"],
        "alerted": s["alerted"],
        "diagnosed": s["diagnosed"],
        "escalated": s["escalated"],
        "escalatedGuessRight": s["escalated_guess_right"],
        "rightService": s["right_service"],
        "medianSecondsToConclusion": s["median_seconds_to_conclusion"],
        "incidents": s["incidents"],
        "falseAlarmIncidents": s["false_alarm_incidents"],
        "tokens": s["tokens"],
        "modelCalls": s["model_calls"],
        "citations": s["citations"],
        "citationsFound": s["citations_found"],
        "perScenario": {
            g["id"]: {
                "outcome": g["outcome"],
                "service": (g.get("answer") or {}).get("service"),
                "category": (g.get("answer") or {}).get("category"),
                "secondsToConclusion": g.get("seconds_to_conclusion"),
            }
            for g in data["grades"]
        },
        "truth": {g["id"]: {"service": g["root_service"], "category": g["category"]} for g in data["grades"]},
        "lastAlert": max(i["first_alert"] for i in data["incidents"]),  # when the run was still going: a real time, not a guess
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--detector", action="append", type=Path, required=True, help="a graded run folder (repeat)")
    parser.add_argument("--agent", action="append", type=Path, required=True, help="a graded run folder (repeat)")
    for kind in ("detector", "agent"):  # apart: a run can be a good sample for one and a spoiled one for the other
        parser.add_argument(f"--{kind}-note", action="append", default=[], help="<folder name>=<what to know> (repeat)")
    parser.add_argument("--scenarios", type=Path, required=True, help="chaos/scenarios")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    detector_notes, agent_notes = notes_for(args.detector_note, args.detector), notes_for(args.agent_note, args.agent)
    detector = [detector_sample(f, f"Sample {i + 1}", detector_notes) for i, f in enumerate(ordered(args.detector))]
    agent = [agent_run(f, f"Run {i + 1}", agent_notes) for i, f in enumerate(ordered(args.agent))]
    names = scenario_names(args.scenarios)
    latest_truth = {k: v for a in agent for k, v in a["truth"].items()}  # the newest run may lack a scenario

    scenarios = []
    for scenario_id in sorted(latest_truth):
        scenarios.append(
            {
                "id": scenario_id,
                "name": names.get(scenario_id, scenario_id),
                "truthService": latest_truth[scenario_id]["service"],
                "truthCategory": latest_truth[scenario_id]["category"],
                "detector": [d["perScenario"][scenario_id] for d in detector],
                "agent": [a["perScenario"].get(scenario_id, NOT_RUN) for a in agent],
            }
        )

    # Drop the helper keys the page doesn't read (they are in the committed results)
    for d in detector:
        del d["perScenario"]
    captured = max(a["lastAlert"] for a in agent)
    for a in agent:
        del a["perScenario"], a["truth"], a["lastAlert"]

    newest = agent[-1]["run"]
    out = {
        "provenance": {
            "kind": "recording",
            "capturedAt": captured,  # the newest run's last first-alert time
            "note": (
                f"The graded `chaos` runs committed in the repository: the anomaly detector {len(detector)} times and the agent "
                f"{len(agent)} times, on the same 12 scenarios, each linked below. Wrong answers and missed targets are shown as graded."
            ),
            "runUrl": newest["url"],
            "commit": newest["commit"],
        },
        "targets": {"detected": 10, "correct": 8, "of": 12},  # Phase 8 and Phase 9 acceptance (CLAUDE.md Part C)
        "detector": detector,
        "agent": agent,
        "scenarios": scenarios,
    }
    args.out.write_text(json.dumps(out, indent=2) + "\n")
    print(f"wrote {args.out}: detector {len(detector)} samples, agent {len(agent)} runs, {len(scenarios)} scenarios")


if __name__ == "__main__":
    main()
