"""The detector on a whole day, the way serving would run it: its false-alarm rate on normal data (step 8.3b).

For every service with a trained model and every segment, one window per 15 s step in time order, scaled with the
model's saved scaler, scored on its newest steps as the detector records, and put through the alarm rule (3 breaches
in a row). On a normal day every alarm is a
false one, so the share of scored steps with the alarm on is the **false-alarm rate** (Phase 8's target: < 5 %).
The 3-in-a-row rule runs inside each segment only: segments are separate clusters, hours apart.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import torch
from pydantic import BaseModel

from opspilot_detector import dataset
from opspilot_detector.detector import Signal
from opspilot_detector.features import Features
from opspilot_detector.model import WINDOW, feature_errors
from opspilot_detector.training import load_model


class Worst(BaseModel):
    """The day's highest-scoring window of one service."""

    segment: str
    time: int  # unix seconds of the window's last step
    score: float
    signals: list[Signal]  # its top 3, relative to normal


class ServiceReport(BaseModel):
    service: str
    threshold: float
    steps: int  # one per 15 s from each segment's first full window
    scored: int  # steps with a complete window (no gap)
    over_line: int  # scored steps above the threshold
    alarm_steps: int  # steps with the alarm on (3 or more breaches in a row)
    alarms: int  # separate alarms: runs of alarm steps
    longest_alarm_steps: int
    false_alarm_rate: float  # alarm_steps / scored
    worst: Worst | None


class DayReport(BaseModel):
    data: str
    models: str
    services: list[ServiceReport]
    steps: int
    any_alarm_steps: int  # steps where at least one service's alarm is on
    any_alarm_rate: float  # any_alarm_steps / steps: how often *something* would page someone


def runs(on: np.ndarray) -> list[int]:
    """The lengths of the runs of True, in order: [2, 1] for F T T F T."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], on.astype(int), [0]))))
    return (edges[1::2] - edges[::2]).tolist()


def services_in(models: Path) -> list[str]:
    """The services with a trained model in <models>/<service>/, in name order."""
    found = sorted(p.parent.name for p in models.glob("*/detector.json"))
    if not found:
        raise dataset.DatasetError(f"no trained model in {models} (looked for <service>/detector.json)")
    return found


def evaluate(segments: list[dataset.Segment], models: Path, features: Features, data: str = "") -> DayReport:
    services = services_in(models)
    # With a `relative` rule each segment's first history_steps rows are its history only: neither scored nor counted
    segments = [dataset.judged_against_recent(s, features) for s in segments]
    reports = []
    any_on = {seg.name: np.zeros(max(len(seg.times) - WINDOW + 1, 0), dtype=bool) for seg in segments}
    for service in services:
        model, scaler, detector = load_model(models / service)
        steps = scored = over = 0
        all_runs: list[int] = []
        worst: Worst | None = None
        for seg in segments:
            cut, complete = dataset.scaled_windows(seg, scaler, features.zero_when_empty)
            scores = np.full(len(complete), np.nan)
            if len(cut):
                errors = feature_errors(model, torch.from_numpy(cut), newest=detector.newest_steps).numpy()
                scores[complete] = errors.mean(axis=1)
                best = int(np.argmax(errors.mean(axis=1)))
                if worst is None or errors[best].mean() > worst.score:
                    step = int(np.flatnonzero(complete)[best])
                    worst = Worst(
                        segment=seg.name,
                        time=int(seg.times[step + WINDOW - 1]),
                        score=float(errors[best].mean()),
                        signals=detector.top_signals(errors[best]),
                    )
            on = detector.alarms(scores)
            any_on[seg.name] |= on
            steps += len(complete)
            scored += int(complete.sum())
            over += int((scores > detector.threshold).sum())
            all_runs += runs(on)
        alarm_steps = sum(all_runs)
        reports.append(
            ServiceReport(
                service=service,
                threshold=detector.threshold,
                steps=steps,
                scored=scored,
                over_line=over,
                alarm_steps=alarm_steps,
                alarms=len(all_runs),
                longest_alarm_steps=max(all_runs, default=0),
                false_alarm_rate=alarm_steps / scored if scored else 0.0,
                worst=worst,
            )
        )
    total = sum(len(on) for on in any_on.values())
    anything = sum(int(on.sum()) for on in any_on.values())
    return DayReport(
        data=data,
        models=str(models),
        services=reports,
        steps=total,
        any_alarm_steps=anything,
        any_alarm_rate=anything / total if total else 0.0,
    )
