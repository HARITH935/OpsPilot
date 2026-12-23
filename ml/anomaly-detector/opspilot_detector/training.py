"""Train one model per service on a day of normal data and record every run in MLflow (step 8.2c, ADR 0021).

For each service: its windows (dataset.py), a model trained on them (model.py), and in <out>/<service>/
- model.pt       the weights (PyTorch's state_dict)
- scaler.json    the min-max scaling, which serving must repeat exactly
- detector.json  the alarm line (99.5th percentile of validation scores), 3 in a row, each feature's normal error
- training.json  what happened: sizes, the loss of every epoch, the best epoch, the time it took

MLflow records the same run in <out>/mlflow.db, a local SQLite file (no server; ADR 0021 addendum 2): parameters,
the loss per epoch as a curve, and the three files. `mlflow ui` on that file shows and compares the runs.
"""

from __future__ import annotations

import hashlib
import os
import time
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

import torch
from pydantic import BaseModel, ConfigDict, Field

from opspilot_detector import dataset
from opspilot_detector.detector import NEWEST, Detector
from opspilot_detector.features import Features
from opspilot_detector.model import HIDDEN, LATENT, LAYERS, WINDOW, LstmAutoencoder, feature_errors, train

# MLflow only where a run is recorded (tracking, train_service), never at import: serving (8.4) loads models with
# load_model below and its image has no MLflow (~90 packages)
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")  # MLflow 3.18 prints a tip on import; just noise here
if TYPE_CHECKING:
    from mlflow.tracking import MlflowClient

EXPERIMENT = "anomaly-detector"


class Settings(BaseModel):
    """How to train; the defaults are model.train()'s."""

    model_config = ConfigDict(frozen=True)

    epochs: int = Field(100, ge=1)
    batch_size: int = Field(64, ge=1)
    learning_rate: float = Field(1e-3, gt=0)
    patience: int = Field(10, ge=1)
    seed: int = 0


class Trained(BaseModel):
    """One service's training, as training.json."""

    service: str
    columns: list[str]
    train_windows: int
    val_windows: int
    gaps: int  # windows left out because a value was missing
    epochs: int  # how many ran (early stopping may end before Settings.epochs)
    best_epoch: int
    best_val_loss: float
    threshold: float  # the alarm line (detector.json)
    train_loss: list[float]
    val_loss: list[float]
    seconds: float
    dataset_sha256: str
    mlflow_run_id: str
    settings: Settings


def dataset_hash(paths: list[Path]) -> str:
    """One fingerprint for a set of files (names and bytes): which data a model was trained on, for the release."""
    digest = hashlib.sha256()
    for path in sorted(paths, key=lambda p: p.name):
        digest.update(path.name.encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()


def load_segments(data: Path | Sequence[Path], step_seconds: int) -> tuple[list[dataset.Segment], list[Path]]:
    """Every segment in one folder, or in several (one per day: 8.3c trains on day1 + day2, ADR 0021 addendum 4)."""
    folders = [data] if isinstance(data, Path) else list(data)
    paths: list[Path] = []
    for folder in folders:
        found = sorted(folder.glob("*.csv.gz"))
        if not found:
            raise dataset.DatasetError(f"no *.csv.gz in {folder}")
        paths += found
    # Each day's files carry its name (day1-segment1 ...): a name twice means a day given twice, and its segments
    # would count double in training and in the threshold
    names = [p.name for p in paths]
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        raise dataset.DatasetError(f"{twice[0]} is there twice: was a day given twice?")
    return [dataset.load(p, step_seconds) for p in paths], paths


def tracking(out: Path) -> tuple[MlflowClient, str]:
    """The MLflow client on <out>/mlflow.db and the experiment's id (created on first use; files: <out>/mlartifacts)."""
    from mlflow.tracking import MlflowClient

    out.mkdir(parents=True, exist_ok=True)
    client = MlflowClient(tracking_uri=f"sqlite:///{(out / 'mlflow.db').resolve()}")
    experiment = client.get_experiment_by_name(EXPERIMENT)
    if experiment is not None:
        return client, experiment.experiment_id
    return client, client.create_experiment(EXPERIMENT, artifact_location=(out / "mlartifacts").resolve().as_uri())


def train_service(
    segments: list[dataset.Segment],
    features: Features,
    service: str,
    settings: Settings,
    out: Path,
    dataset_sha256: str,
) -> Trained:
    from mlflow.entities import Metric, Param

    columns = dataset.service_columns(features, service)
    judged = [dataset.judged_against_recent(s, features) for s in segments]  # as evaluate.py and serving see them
    prepared = dataset.prepare(judged, columns, zero_when_empty=features.zero_when_empty)
    client, experiment_id = tracking(out)
    run = client.create_run(experiment_id, run_name=service, tags={"service": service})
    run_id = run.info.run_id
    try:
        client.log_batch(run_id, params=[Param(k, str(v)) for k, v in _params(service, prepared, settings).items()])
        client.set_tag(run_id, "dataset_sha256", dataset_sha256)

        started = time.monotonic()
        model, history = train(
            torch.from_numpy(prepared.train),
            torch.from_numpy(prepared.val),
            epochs=settings.epochs,
            batch_size=settings.batch_size,
            learning_rate=settings.learning_rate,
            patience=settings.patience,
            seed=settings.seed,
        )
        seconds = round(time.monotonic() - started, 1)
        # The alarm line and each feature's normal error, from the validation windows the model never trained on
        # (scored on each window's newest steps, as the detector will score live windows: ADR 0021 addendum 3)
        val_errors = feature_errors(model, torch.from_numpy(prepared.val), newest=NEWEST).numpy()
        detector = Detector.calibrate(service, columns, val_errors, newest_steps=NEWEST)

        trained = Trained(
            service=service,
            columns=columns,
            train_windows=len(prepared.train),
            val_windows=len(prepared.val),
            gaps=prepared.gaps,
            epochs=history.epochs,
            best_epoch=history.best_epoch,
            best_val_loss=history.val_loss[history.best_epoch - 1],
            threshold=detector.threshold,
            train_loss=history.train_loss,
            val_loss=history.val_loss,
            seconds=seconds,
            dataset_sha256=dataset_sha256,
            mlflow_run_id=run_id,
            settings=settings,
        )
        folder = out / service
        folder.mkdir(parents=True, exist_ok=True)
        torch.save(model.state_dict(), folder / "model.pt")
        (folder / "scaler.json").write_text(prepared.scaler.model_dump_json(indent=2) + "\n")
        (folder / "detector.json").write_text(detector.model_dump_json(indent=2) + "\n")
        (folder / "training.json").write_text(trained.model_dump_json(indent=2) + "\n")

        now = int(time.time() * 1000)
        curve = [Metric("train_loss", v, now, step) for step, v in enumerate(history.train_loss, start=1)]
        curve += [Metric("val_loss", v, now, step) for step, v in enumerate(history.val_loss, start=1)]
        finals = {
            "best_val_loss": trained.best_val_loss,
            "best_epoch": history.best_epoch,
            "threshold": detector.threshold,
            "seconds": seconds,
        }
        client.log_batch(run_id, metrics=curve + [Metric(k, float(v), now, 0) for k, v in finals.items()])
        client.log_artifacts(run_id, str(folder))
    except BaseException:
        client.set_terminated(run_id, status="FAILED")  # a crashed run stays visible as one, not as "running"
        raise
    client.set_terminated(run_id)
    return trained


def load_model(folder: Path) -> tuple[LstmAutoencoder, dataset.Scaler, Detector]:
    """A trained service's model, scaler and detector back from <out>/<service>/, ready to score and to alarm."""
    scaler = dataset.Scaler.model_validate_json((folder / "scaler.json").read_text())
    detector = Detector.model_validate_json((folder / "detector.json").read_text())
    if detector.columns != scaler.columns:
        raise dataset.DatasetError(f"{folder}: the scaler and the detector disagree on the columns")
    model = LstmAutoencoder(len(scaler.columns))
    model.load_state_dict(torch.load(folder / "model.pt", weights_only=True))  # weights only: loads no code
    model.eval()
    return model, scaler, detector


def _params(service: str, prepared: dataset.Prepared, settings: Settings) -> dict[str, object]:
    return {
        "service": service,
        "features": len(prepared.columns),
        "columns": ",".join(prepared.columns),
        "window": WINDOW,
        "hidden": HIDDEN,
        "layers": LAYERS,
        "latent": LATENT,
        "train_windows": len(prepared.train),
        "val_windows": len(prepared.val),
        "gaps": prepared.gaps,
        **settings.model_dump(),
    }
