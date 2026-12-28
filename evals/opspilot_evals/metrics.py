"""From stored runs to the numbers of RESULTS.md (ADR 0036). Plain dicts out, so the same data is the JSON file.

Definitions, fixed before any benchmark run:
- an agent answer is *correct* when the grader says so (agent/grade.py, ADR 0027): the diagnosed root service and
  category equal the scenario's, with every cited id real. That is top-1.
- *top-3*: correct, or the truth is among the first three hypotheses the agent still held after its review.
- the detector is *detected* when it alarmed inside the fault's window (ml/anomaly-detector/grade.py); the same for the
  static rules, graded on the same runs.
- a run in which the model made no call at all (a 429 from Gemini, the kill switch) says nothing about the agent: it
  counts for the detector and is left out of the agent's numbers, and is listed as a warning, never silently dropped.
- only kind "benchmark" runs are headline numbers; "earlier" and "pilot" runs are shown apart.

Amended after the first benchmark run (ADR 0036 addendum 1; the run showed the first rule measured the quota):
- a benchmark run in which any incident got a Gemini 429 is "degraded": kept and shown, left out of the headline.
- a scenario whose lab check failed (the fault never showed) is not an agent or detector test: it is not counted.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from opspilot_evals.runs import Run
from opspilot_evals.stats import mean_sd, median, overlap, wilson

AGENT_TARGET = 8  # of 12 scenarios correct (Phase 9)
DETECTOR_TARGET = 10  # of 12 scenarios detected (Phase 8)


def _interval(k: int, n: int) -> dict[str, Any]:
    low, high = wilson(k, n)
    return {"k": k, "n": n, "rate": (k / n) if n else None, "low": low, "high": high}


def _counted(grade: dict[str, Any]) -> bool:
    """Graded, and the lab really injected the fault (lab_passed False = the signal never showed: nothing to test)."""
    return grade.get("graded", True) and grade.get("lab_passed") is not False


def effective_kind(run: Run) -> str:
    return "degraded" if run.kind == "benchmark" and run.incidents_with_429 > 0 else run.kind


def model_was_used(run: Run) -> bool:
    summary = run.agent["summary"]
    return int(summary.get("model_calls") or 0) > 0 and int(summary.get("tokens") or 0) > 0


def _truth_in_top3(grade: dict[str, Any], hypotheses: dict[str, list[dict[str, Any]]]) -> bool:
    if grade.get("outcome") == "correct":
        return True
    for h in (hypotheses.get(grade["id"]) or [])[:3]:
        if h.get("service") == grade.get("root_service") and h.get("category") == grade.get("category"):
            return True
    return False


def _agent(runs: list[Run]) -> dict[str, Any]:
    per: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"n": 0, "correct": 0, "top3": 0, "right_service": 0, "seconds": [], "tokens": []}
    )
    per_run_correct: list[int] = []
    for run in runs:
        correct_here = 0
        for grade in run.agent["grades"]:
            row = per[grade["id"]]  # the row exists even when nothing is counted: "no data" must show, not vanish
            if not _counted(grade):
                continue
            row["n"] += 1
            ok = grade.get("outcome") == "correct"
            row["correct"] += ok
            row["top3"] += _truth_in_top3(grade, run.hypotheses)
            row["right_service"] += bool(grade.get("right_service"))
            correct_here += ok
            if ok and grade.get("seconds_to_conclusion") is not None:
                row["seconds"].append(grade["seconds_to_conclusion"])
            if grade.get("tokens"):
                row["tokens"].append(grade["tokens"])
        per_run_correct.append(correct_here)
    scenarios = {
        sid: {
            "correct": _interval(row["correct"], row["n"]),
            "top3": _interval(row["top3"], row["n"]),
            "right_service": _interval(row["right_service"], row["n"]),
            "median_seconds_when_correct": median(row["seconds"]),
            "median_tokens": median(row["tokens"]),
        }
        for sid, row in sorted(per.items())
    }
    total_n = sum(row["n"] for row in per.values())
    mean, sd = mean_sd([float(c) for c in per_run_correct])
    return {
        "scenarios": scenarios,
        "correct": _interval(sum(row["correct"] for row in per.values()), total_n),
        "top3": _interval(sum(row["top3"] for row in per.values()), total_n),
        "right_service": _interval(sum(row["right_service"] for row in per.values()), total_n),
        "correct_per_run": per_run_correct,
        "correct_per_run_mean": mean,
        "correct_per_run_sd": sd,
        "target_per_run": AGENT_TARGET,
        "runs_meeting_target": sum(c >= AGENT_TARGET for c in per_run_correct),
        "median_seconds_when_correct": median([s for row in per.values() for s in row["seconds"]]),
    }


def _detector(runs: list[Run]) -> dict[str, Any]:
    per: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"n": 0, "ml": 0, "rules": 0, "ml_seconds": [], "rules_seconds": [], "noisy": 0}
    )
    ml_per_run: list[int] = []
    for run in runs:
        ml_here = 0
        for grade in run.detector["grades"]:
            row = per[grade["id"]]
            if not _counted(grade):
                continue
            row["n"] += 1
            model, rules = grade.get("model") or {}, grade.get("rules") or {}
            row["ml"] += bool(model.get("detected"))
            row["rules"] += bool(rules.get("detected"))
            row["noisy"] += bool(model.get("noisy_before"))
            ml_here += bool(model.get("detected"))
            if model.get("detected") and model.get("seconds") is not None:
                row["ml_seconds"].append(model["seconds"])
            if rules.get("detected") and rules.get("seconds") is not None:
                row["rules_seconds"].append(rules["seconds"])
        ml_per_run.append(ml_here)
    total_n = sum(row["n"] for row in per.values())
    return {
        "scenarios": {
            sid: {
                "ml": _interval(row["ml"], row["n"]),
                "rules": _interval(row["rules"], row["n"]),
                "ml_median_seconds": median(row["ml_seconds"]),
                "rules_median_seconds": median(row["rules_seconds"]),
            }
            for sid, row in sorted(per.items())
        },
        "ml": _interval(sum(r["ml"] for r in per.values()), total_n),
        "rules": _interval(sum(r["rules"] for r in per.values()), total_n),
        "ml_per_run": ml_per_run,
        "target_per_run": DETECTOR_TARGET,
        "runs_meeting_target": sum(c >= DETECTOR_TARGET for c in ml_per_run),
        "ml_median_seconds": median([s for r in per.values() for s in r["ml_seconds"]]),
        "rules_median_seconds": median([s for r in per.values() for s in r["rules_seconds"]]),
        "alarms_before_the_fault": sum(r["noisy"] for r in per.values()),
    }


def _cost(runs: list[Run], price_per_mtok: float | None) -> dict[str, Any]:
    tokens = sum(int(r.agent["summary"].get("tokens") or 0) for r in runs)
    incidents = sum(int(r.agent["summary"].get("incidents") or 0) for r in runs)
    calls = sum(int(r.agent["summary"].get("model_calls") or 0) for r in runs)
    cited = sum(int(r.agent["summary"].get("citations") or 0) for r in runs)
    found = sum(int(r.agent["summary"].get("citations_found") or 0) for r in runs)
    return {
        "tokens": tokens,
        "incidents": incidents,
        "model_calls": calls,
        "tokens_per_incident": (tokens / incidents) if incidents else None,
        "false_alarm_incidents": sum(int(r.agent["summary"].get("false_alarm_incidents") or 0) for r in runs),
        "grounding": _interval(found, cited),
        # The free tier costs nothing; a price is only applied when the caller states one, so no number is invented
        "price_per_mtok": price_per_mtok,
        "cost": (tokens / 1_000_000 * price_per_mtok) if price_per_mtok is not None else None,
    }


def config_stats(runs: list[Run], price_per_mtok: float | None = None) -> dict[str, Any]:
    used = [r for r in runs if model_was_used(r)]
    return {
        "run_ids": [r.run_id for r in runs],
        "commits": sorted({r.commit for r in runs}),
        "runs": len(runs),
        "runs_with_model": len(used),
        "runs_with_429": [r.run_id for r in runs if r.incidents_with_429 > 0],
        "agent": _agent(used),
        "detector": _detector(runs),
        "cost": _cost(used, price_per_mtok),
    }


def _verdict(on: dict[str, Any], off: dict[str, Any]) -> str:
    a, b = on["agent"]["correct"], off["agent"]["correct"]
    if not a["n"] or not b["n"]:
        return "not enough data"
    ia, ib = (a["low"], a["high"]), (b["low"], b["high"])
    if overlap(ia, ib):
        return "the intervals overlap: these runs cannot tell the two settings apart"
    better = "with" if a["rate"] > b["rate"] else "without"
    return f"the intervals do not overlap: the agent was correct more often {better} memory"


def aggregate(runs: list[Run], price_per_mtok: float | None = None) -> dict[str, Any]:
    """Everything RESULTS.md shows. The three kinds of run are kept apart; only benchmark runs are the headline."""
    groups: dict[tuple[str, str], list[Run]] = defaultdict(list)
    for run in runs:
        groups[(effective_kind(run), run.config)].append(run)
    out: dict[str, Any] = {"benchmark": {}, "degraded": {}, "earlier": {}, "pilot": {}}
    out |= {"warnings": [], "memory_ablation": None}
    for (kind, config), group in sorted(groups.items()):
        out[kind][config] = config_stats(group, price_per_mtok)
    warnings: list[str] = out["warnings"]
    for run in runs:
        if not model_was_used(run):
            warnings.append(
                f"run {run.run_id} ({run.kind}, {run.config}): the model made no call; left out of the agent's numbers"
            )
    for run in runs:
        if effective_kind(run) == "degraded":
            warnings.append(
                f"run {run.run_id} ({run.config}): Gemini answered 429 in {run.incidents_with_429} incident(s): "
                "kept, shown apart, left out of the headline; that setting needs another run"
            )
    for config, stats in out["benchmark"].items():
        if len(stats["commits"]) > 1:
            warnings.append(f"{config}: the benchmark runs span {len(stats['commits'])} commits, not one frozen commit")
    bench = out["benchmark"]
    if "memory-on" in bench and "memory-off" in bench:
        on, off = bench["memory-on"], bench["memory-off"]
        if on["runs_with_model"] != off["runs_with_model"]:
            warnings.append(
                f"unequal runs: {on['runs_with_model']} with memory, "
                f"{off['runs_with_model']} without (after the 429 rule)"
            )
        out["memory_ablation"] = {
            "verdict": _verdict(on, off),
            "tokens_per_incident_ratio": (
                on["cost"]["tokens_per_incident"] / off["cost"]["tokens_per_incident"]
                if on["cost"]["tokens_per_incident"] and off["cost"]["tokens_per_incident"]
                else None
            ),
        }
    if not bench:
        warnings.append("no benchmark run yet (a clean one): every number below is from other runs")
    return out
