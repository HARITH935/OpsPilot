"""Fixtures shared by the release and serving tests: one made-up day, and every service trained on it once."""

import shutil
import tarfile
from pathlib import Path

import pytest
import torch
from days import write_day

from opspilot_detector import dataset
from opspilot_detector import features as feature_file
from opspilot_detector.model import feature_errors
from opspilot_detector.release import build
from opspilot_detector.training import Settings, Trained, dataset_hash, load_model, load_segments, train_service

SERVICES = sorted(feature_file.load().services)


@pytest.fixture(scope="session")
def day(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("day1")
    write_day(folder)
    return folder


@pytest.fixture(scope="session")
def models(day: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Every service trained for one epoch on the made-up day: a train.py output folder."""
    out = tmp_path_factory.mktemp("models")
    segments, paths = load_segments(day, 15)
    for service in SERVICES:
        train_service(
            segments, feature_file.load(), service, Settings(epochs=1, batch_size=32), out, dataset_hash(paths)
        )
    return out


@pytest.fixture(scope="session")
def released(models: Path, day: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Those models as release.py packs them, unpacked: the folder serving loads (model-v1/)."""
    out = tmp_path_factory.mktemp("release")
    archive, _ = build(models, [day], "model-v1", out)
    with tarfile.open(archive) as tar:
        tar.extractall(out, filter="data")
    return out / "model-v1"


@pytest.fixture(scope="session")
def quiet_released(models: Path, day: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The same release with each alarm line at twice the highest score on day1's first segment: on that normal
    segment nothing alarms, so a serving test sees only the faults it injects. (One epoch on made-up data leaves the
    real lines low: 20-52 % of normal steps alarm.)"""
    out = tmp_path_factory.mktemp("quiet")
    copy = out / "models"
    shutil.copytree(models, copy, ignore=shutil.ignore_patterns("mlartifacts", "mlflow.db"))
    features = feature_file.load()
    normal = dataset.judged_against_recent(dataset.load(day / "day1-segment1.csv.gz"), features)  # as scored
    for service in SERVICES:
        model, scaler, detector = load_model(copy / service)
        cut, _ = dataset.scaled_windows(normal, scaler, features.zero_when_empty)
        highest = float(feature_errors(model, torch.from_numpy(cut), newest=detector.newest_steps).mean(dim=1).max())
        quiet = detector.model_copy(update={"threshold": 2 * highest})
        (copy / service / "detector.json").write_text(quiet.model_dump_json(indent=2) + "\n")
        trained = Trained.model_validate_json((copy / service / "training.json").read_text())
        (copy / service / "training.json").write_text(
            trained.model_copy(update={"threshold": 2 * highest}).model_dump_json()
        )
    archive, _ = build(copy, [day], "model-v1", out)
    with tarfile.open(archive) as tar:
        tar.extractall(out, filter="data")
    return out / "model-v1"
