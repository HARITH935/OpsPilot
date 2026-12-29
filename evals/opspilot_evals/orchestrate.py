"""The steps of `run_all.py`: plan, dispatch, next, collect, report. Every call to GitHub goes through one function,
`gh`, which a test replaces, so nothing here is ever tested against (or spends quota on) the real thing.

The injection itself is not here: the `chaos` workflow already injects each scenario, waits for the incident, collects
the state and reverts (B7's loop). A benchmark run is one dispatch of it with grade=true.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from opspilot_evals import metrics, report
from opspilot_evals.runs import (
    CONFIGS,
    KINDS,
    hypotheses_from_incidents,
    incidents_with_429,
    load_all,
    read_incidents,
)

Gh = Callable[[list[str]], str]  # takes the arguments after `gh`, returns what it printed; raises on failure

TOKENS_PER_RUN = 2_150_000  # the mean of 11.3's two graded runs (2.48 M with memory, 1.81 M without): an estimate
HOURS_PER_RUN = 1.5  # one graded `chaos` run, its four clusters side by side (11.3: about 1.5 h)
WORKFLOW = "chaos.yml"

# The benchmark as approved on 2026-12-28 (ADR 0036 addendum 2)
RUNS_PER_CONFIG = 5  # clean runs wanted per setting
RUNS_APPROVED = 10  # started in all, the ones the quota cut short included; more needs a new yes
GEMINI_DAY = ZoneInfo("America/Los_Angeles")  # the free quota's day starts at midnight there
BY_HAND = "run/"  # chaos runs with the model on that aren't the benchmark's are started from branches named like this


def real_gh(args: list[str]) -> str:
    import subprocess

    done = subprocess.run(["gh", *args], capture_output=True, text=True, check=False, timeout=300)
    if done.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:3])} failed: {done.stderr.strip()[:300]}")
    return done.stdout


def plan(runs_per_config: int, configs: list[str]) -> dict[str, Any]:
    """What the benchmark would cost, as an estimate from measured runs. Prints nothing and calls nothing."""
    for config in configs:
        if config not in CONFIGS:
            raise ValueError(f"config {config!r} is not one of {CONFIGS}")
    if runs_per_config < 1:
        raise ValueError("at least one run per config")
    total = runs_per_config * len(configs)
    return {
        "runs": total,
        "per_config": runs_per_config,
        "configs": configs,
        "incidents_about": total * 20,  # 11.3's runs made 21 and 18 incidents for 12 scenarios
        "tokens_estimate": total * TOKENS_PER_RUN,
        "hours_estimate": total * HOURS_PER_RUN,
        "note": "estimates from the two 11.3 runs; the Gemini free tier ran out after about 4.3 M tokens in a day",
    }


def dispatch_args(config: str, ref: str) -> list[str]:
    if config not in CONFIGS:
        raise ValueError(f"config {config!r} is not one of {CONFIGS}")
    memory = "true" if config == "memory-on" else "false"
    return ["workflow", "run", WORKFLOW, "--ref", ref, "-f", "grade=true", "-f", f"memory={memory}"]


def dispatch(config: str, ref: str, go: bool, gh: Gh = real_gh) -> str:
    """One graded run. Without `go`, only says what it would do. Refuses while another graded run is still going,
    so two runs never spend the same day's quota at once."""
    args = dispatch_args(config, ref)
    if not go:
        return "dry run (no --go): would run: gh " + " ".join(args)
    active = json.loads(gh(["run", "list", "--workflow", WORKFLOW, "--json", "databaseId,status,event"]) or "[]")
    busy = [r["databaseId"] for r in active if r.get("status") != "completed" and r.get("event") == "workflow_dispatch"]
    if busy:
        raise RuntimeError(f"a dispatched chaos run is still going ({busy}): wait for it, then dispatch")
    return gh(args).strip() or "dispatched"


def final_branch(config: str) -> str:
    """Both settings' branches are at the frozen commit. GitHub doesn't say which inputs a run was started with, but it
    does say from which branch, so the branch tells the setting."""
    return f"bench/final-{config}"


def _gemini_day(created_at: str) -> date:
    return datetime.fromisoformat(created_at.replace("Z", "+00:00")).astimezone(GEMINI_DAY).date()


def _by_hand_today(now: datetime, gh: Gh) -> list[str]:
    """The branches of other runs that took from today's free quota: what is left may not carry a benchmark run."""
    listed = gh(
        ["run", "list", "--workflow", WORKFLOW, "--event", "workflow_dispatch"]
        + ["--limit", "50", "--json", "headBranch,createdAt"]
    )
    today = now.astimezone(GEMINI_DAY).date()
    runs = json.loads(listed or "[]")
    return [
        r["headBranch"] for r in runs if r["headBranch"].startswith(BY_HAND) and _gemini_day(r["createdAt"]) == today
    ]


def _is_clean(run_id: str, config: str, gh: Gh) -> bool:
    """A finished run that counts: it was graded, and no incident was cut short by the free quota."""
    with tempfile.TemporaryDirectory() as tmp:
        try:
            folder = collect(run_id, config, "benchmark", Path(tmp), gh=gh)
        except ValueError:  # no grades: cancelled, or it broke before the grading
            return False
        return json.loads((folder / "meta.json").read_text())["incidents_with_429"] == 0


def next_run(go: bool, now: datetime, gh: Gh = real_gh) -> str:
    """Today's benchmark run, if one is due: one per Gemini day and none on a day whose quota other runs took from,
    RUNS_APPROVED in all, and the setting with fewer clean runs first. Says what it did, or why it did nothing."""
    runs: dict[str, list[dict[str, Any]]] = {}
    for config in CONFIGS:
        listed = gh(
            ["run", "list", "--workflow", WORKFLOW, "--branch", final_branch(config), "--event", "workflow_dispatch"]
            + ["--limit", "50", "--json", "databaseId,status,createdAt"]
        )
        runs[config] = json.loads(listed or "[]")
    started = [run for of_config in runs.values() for run in of_config]
    if any(run["status"] != "completed" for run in started):
        return "nothing started: a benchmark run is still going"
    if len(started) >= RUNS_APPROVED:
        return f"nothing started: all {RUNS_APPROVED} approved runs have been made"
    if any(_gemini_day(run["createdAt"]) == now.astimezone(GEMINI_DAY).date() for run in started):
        return "nothing started: today's free quota already went into a benchmark run"
    if others := _by_hand_today(now, gh):
        return f"nothing started: other runs took from today's free quota ({', '.join(others)})"
    clean = {config: sum(_is_clean(str(r["databaseId"]), config, gh) for r in runs[config]) for config in CONFIGS}
    so_far = ", ".join(f"{config} {clean[config]} clean of {len(runs[config])}" for config in CONFIGS)
    missing = [config for config in CONFIGS if clean[config] < RUNS_PER_CONFIG]
    if not missing:
        return f"nothing started: the benchmark is complete ({so_far})"
    config = min(missing, key=lambda c: (clean[c], len(runs[c])))
    return f"{config} is next ({so_far}): {dispatch(config, final_branch(config), go, gh)}"


def collect(run_id: str, config: str, kind: str, results_dir: Path, note: str = "", gh: Gh = real_gh) -> Path:
    """Store a finished graded run. Refuses a run still going and one already stored. A run whose conclusion is
    "failure" is accepted when its grading ran (the `grades` artifact exists): a lab check that fails (the fault never
    showed) fails that cluster's step but not the grading, which marks the scenario `lab_passed: false` (ADR 0036
    addendum 1)."""
    if config not in CONFIGS or kind not in KINDS:
        raise ValueError(f"config must be one of {CONFIGS} and kind one of {KINDS}")
    folder = results_dir / "runs" / f"{config}-{run_id}"
    if any((results_dir / "runs").glob(f"*-{run_id}")):
        raise ValueError(f"run {run_id} is already stored")
    info = json.loads(gh(["run", "view", run_id, "--json", "status,conclusion,headSha,createdAt"]))
    if info["status"] != "completed":
        raise ValueError(f"run {run_id} is {info['status']}: only a finished run is stored")
    names = gh(["api", f"repos/:owner/:repo/actions/runs/{run_id}/artifacts", "--jq", ".artifacts[].name"]).split()
    if "grades" not in names:
        raise ValueError(f"run {run_id} has no 'grades' artifact (was it dispatched with grade=true?)")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        gh(["run", "download", run_id, "-n", "grades", "-D", str(work / "grades")])
        clusters = [n for n in names if n.startswith("chaos-results-")]
        for name in clusters:
            gh(["run", "download", run_id, "-n", name, "-D", str(work / name)])
        agent = json.loads((work / "grades" / "agent-grades.json").read_text())
        incidents = read_incidents([work / n for n in clusters])
        folder.mkdir(parents=True)
        for name in ("grades.json", "agent-grades.json"):
            shutil.copy(work / "grades" / name, folder / name)
        hypotheses = hypotheses_from_incidents(agent, incidents)
        quota_incidents = incidents_with_429(incidents)
        (folder / "hypotheses.json").write_text(json.dumps(hypotheses, indent=1) + "\n")
    meta = {
        "run_id": run_id,
        "config": config,
        "kind": kind,
        "commit": info["headSha"],
        "date": info["createdAt"][:10],
        "note": note,
        "conclusion": info["conclusion"],
        "incidents_with_429": quota_incidents,
    }
    (folder / "meta.json").write_text(json.dumps(meta, indent=1) + "\n")
    return folder


def write_report(results_dir: Path, results_md: Path, price_per_mtok: float | None = None) -> tuple[Path, Path]:
    """results/<date>.json (the numbers) and RESULTS.md (the same numbers laid out), from every stored run."""
    runs = load_all(results_dir)
    aggregate = metrics.aggregate(runs, price_per_mtok)
    stamp = datetime.now(UTC).strftime("%Y-%m-%d")
    json_path = results_dir / f"{stamp}.json"
    json_path.write_text(json.dumps(aggregate, indent=1, sort_keys=True) + "\n")
    results_md.write_text(report.render(aggregate, runs))
    return json_path, results_md
