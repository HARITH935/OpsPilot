"""From a score to an alarm and its reasons (step 8.3, Part B §B4, ADR 0021).

- **Score:** a window's reconstruction error over its **newest 4 steps** (the last minute), averaged over the
  features (ADR 0021 addendum 3). The model still reads all 40 steps. Averaging all 40 instead kept a single
  15-second spike in the score of 40 windows in a row (10 min): one blip looked like a long incident, "three in a
  row" couldn't filter it, and a new fault counted for only 1/40 of the score at first. On day1 it gave 5-17× more
  false alarms.
- **Threshold:** the 99.5th percentile of the service's scores on its validation windows: on normal data the score is
  above it only 0.5 % of the time.
- **Three breaches in a row:** one window over the line is often a blip; the alarm needs `consecutive` (3) scores in
  a row above it, 15 s apart. A missing score (a window with a gap) breaks the run.
- **Top signals:** each feature's error divided by its own normal error (its mean over the validation windows). Raw
  errors can't be compared across features: some are hard to rebuild even when all is well (the JVM heap's sawtooth),
  and would always be blamed (8.2a, 8.2c). "5× its usual error" is what makes a feature suspicious.

Saved per service as detector.json next to the model and the scaler: serving needs all three.
"""

from __future__ import annotations

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

QUANTILE = 0.995  # B4: 99.5th percentile of validation reconstruction error
CONSECUTIVE = 3  # B4: three consecutive breaches
NEWEST = 4  # steps whose error is the score: the window's last minute (ADR 0021 addendum 3)


class Signal(BaseModel):
    """One feature's part in an alarm."""

    column: str
    error: float  # its reconstruction error in this window
    normal: float  # its mean error on normal (validation) windows
    ratio: float  # error / normal: how many times its usual error


class Detector(BaseModel):
    model_config = ConfigDict(frozen=True)

    service: str
    columns: list[str]
    threshold: float = Field(gt=0)
    quantile: float = Field(gt=0, lt=1)
    consecutive: int = Field(ge=1)
    # Required, no default: a detector.json from before addendum 3 has a threshold for whole-window scores and must
    # not be paired with newest-step scores by accident
    newest_steps: int = Field(ge=1)
    normal_feature_error: list[float]  # per column, the mean over the validation windows

    @model_validator(mode="after")
    def _one_normal_error_per_column(self) -> Detector:
        if len(self.normal_feature_error) != len(self.columns):
            raise ValueError("normal_feature_error needs one value per column")
        if any(e <= 0 for e in self.normal_feature_error):
            raise ValueError("a normal error must be above 0 (it divides)")
        return self

    @classmethod
    def calibrate(
        cls,
        service: str,
        columns: list[str],
        val_feature_errors: np.ndarray,
        *,
        quantile: float = QUANTILE,
        consecutive: int = CONSECUTIVE,
        newest_steps: int = NEWEST,
    ) -> Detector:
        """From the validation windows' per-feature errors, (windows, columns).

        They must come from model.feature_errors(..., newest=newest_steps): the detector records the number so that
        evaluation and serving score every later window the same way.
        """
        if val_feature_errors.ndim != 2 or val_feature_errors.shape[1] != len(columns) or len(val_feature_errors) == 0:
            raise ValueError(f"expected (windows, {len(columns)}) errors, got shape {val_feature_errors.shape}")
        scores = val_feature_errors.mean(axis=1)  # a window's score = its mean error over the features (model.scores)
        # A feature rebuilt perfectly would have a normal error of 0 and divide by zero; the smallest float32 step
        # above 0 keeps the ratio finite and still makes any real error stand out
        normal = np.maximum(val_feature_errors.mean(axis=0), np.finfo(np.float32).tiny)
        return cls(
            service=service,
            columns=columns,
            threshold=float(np.quantile(scores, quantile)),
            quantile=quantile,
            consecutive=consecutive,
            newest_steps=newest_steps,
            normal_feature_error=normal.tolist(),
        )

    def alarms(self, scores: np.ndarray) -> np.ndarray:
        """For scores in time order, one per step (NaN = no score then): True where the alarm is on."""
        return alarms(scores, self.threshold, self.consecutive)

    def top_signals(self, feature_errors: np.ndarray, k: int = 3) -> list[Signal]:
        """The k features furthest above their normal error in one window, (columns,) errors, worst first."""
        if feature_errors.shape != (len(self.columns),):
            raise ValueError(f"expected {len(self.columns)} errors, got shape {feature_errors.shape}")
        ratios = feature_errors / np.array(self.normal_feature_error)
        worst = np.argsort(-ratios, kind="stable")[:k]
        return [
            Signal(
                column=self.columns[i],
                error=float(feature_errors[i]),
                normal=self.normal_feature_error[i],
                ratio=float(ratios[i]),
            )
            for i in worst
        ]


def alarms(scores: np.ndarray, threshold: float, consecutive: int = CONSECUTIVE) -> np.ndarray:
    """True at each step where this and the `consecutive` - 1 steps before it were all above the threshold."""
    if consecutive < 1:
        raise ValueError("consecutive must be at least 1")
    breach = np.asarray(scores) > threshold  # NaN > threshold is False: a missing score breaks the run
    run = np.zeros(len(breach), dtype=int)  # how many breaches in a row end at each step
    for step, over in enumerate(breach):
        run[step] = run[step - 1] + 1 if over and step > 0 else int(over)
    return run >= consecutive
