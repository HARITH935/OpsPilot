"""Packing the models for a GitHub Release: what is inside, the same bytes every time, and what is refused."""

import hashlib
import json
import os
import shutil
import tarfile
from pathlib import Path

import pytest
from days import write_day

import release as release_cli
from opspilot_detector import features as feature_file
from opspilot_detector.evaluation import services_in
from opspilot_detector.release import FILES, Manifest, ReleaseError, build
from opspilot_detector.training import Settings, Trained, dataset_hash, load_model, load_segments, train_service

SERVICES = sorted(feature_file.load().services)


@pytest.fixture(scope="module")
def day(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("day1")
    write_day(folder)
    return folder


@pytest.fixture(scope="module")
def models(day: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Every service trained for one epoch on the made-up day: a train.py output folder."""
    out = tmp_path_factory.mktemp("models")
    segments, paths = load_segments(day, 15)
    for service in SERVICES:
        train_service(
            segments, feature_file.load(), service, Settings(epochs=1, batch_size=32), out, dataset_hash(paths)
        )
    return out


def members(archive: Path) -> dict[str, tarfile.TarInfo]:
    with tarfile.open(archive) as tar:
        return {m.name: m for m in tar.getmembers()}


def read(archive: Path, name: str) -> bytes:
    with tarfile.open(archive) as tar:
        f = tar.extractfile(name)
        assert f is not None
        return f.read()


def test_the_release_holds_every_file_and_a_manifest(models: Path, day: Path, tmp_path: Path) -> None:
    archive, manifest = build(models, [day], "model-v1", tmp_path)
    assert archive == tmp_path / "model-v1.tar"
    files = {f"{s}/{name}" for s in SERVICES for name in FILES} | {"features.yaml"}
    folders = {"model-v1"} | {f"model-v1/{s}" for s in SERVICES}
    assert set(members(archive)) == folders | {f"model-v1/{p}" for p in files | {"manifest.json"}}
    assert set(manifest.files) == files
    for path, sha in manifest.files.items():  # every hash is of the bytes in the archive
        assert hashlib.sha256(read(archive, f"model-v1/{path}")).hexdigest() == sha
    assert read(archive, "model-v1/features.yaml") == feature_file.FILE.read_bytes()
    assert Manifest.model_validate_json(read(archive, "model-v1/manifest.json")) == manifest

    _, paths = load_segments(day, 15)
    assert manifest.version == "model-v1" and manifest.dataset_sha256 == dataset_hash(paths)
    assert manifest.data == ["day1-segment1.csv.gz", "day1-segment2.csv.gz"]
    assert list(manifest.services) == SERVICES
    for service, entry in manifest.services.items():
        trained = Trained.model_validate_json((models / service / "training.json").read_text())
        assert entry.mlflow_run_id == trained.mlflow_run_id and entry.threshold == trained.threshold
        assert entry.best_epoch == trained.best_epoch == 1 and entry.features == len(trained.columns)


def test_the_archive_is_the_same_bytes_every_time(models: Path, day: Path, tmp_path: Path) -> None:
    first, _ = build(models, [day], "model-v1", tmp_path / "a")
    copy = tmp_path / "copy"
    shutil.copytree(models, copy)
    for path in copy.rglob("*"):  # other dates on every file: a copy, a checkout, another machine
        os.utime(path, (1_700_000_000, 1_700_000_000))
    second, _ = build(copy, [day], "model-v1", tmp_path / "b")
    assert first.read_bytes() == second.read_bytes()
    for m in members(first).values():
        assert (m.mtime, m.uid, m.gid, m.uname, m.gname) == (0, 0, 0, "", "")
    names = list(members(first))
    assert names[: 1 + len(SERVICES)] == ["model-v1", *(f"model-v1/{s}" for s in SERVICES)]  # folders first
    assert names[1 + len(SERVICES) :] == sorted(names[1 + len(SERVICES) :])  # then the files in name order


def test_unpacked_it_is_a_models_folder(models: Path, day: Path, tmp_path: Path) -> None:
    archive, _ = build(models, [day], "model-v1", tmp_path)
    with tarfile.open(archive) as tar:
        tar.extractall(tmp_path / "unpacked", filter="data")  # data: no links, no paths outside the folder
    unpacked = tmp_path / "unpacked" / "model-v1"
    assert services_in(unpacked) == SERVICES  # what evaluate.py --models reads
    for service in SERVICES:
        _, _, detector = load_model(unpacked / service)
        assert detector.service == service


def copy_of(models: Path, tmp_path: Path) -> Path:
    copy = tmp_path / "models"
    shutil.copytree(models, copy, ignore=shutil.ignore_patterns("mlartifacts", "mlflow.db"))
    return copy


def test_a_missing_service_or_file_is_refused(models: Path, day: Path, tmp_path: Path) -> None:
    copy = copy_of(models, tmp_path)
    (copy / "order-service" / "training.json").unlink()
    with pytest.raises(ReleaseError, match="training.json missing"):
        build(copy, [day], "model-v1", tmp_path / "out")
    shutil.rmtree(copy / "order-service")
    with pytest.raises(ReleaseError, match="no model for order-service"):
        build(copy, [day], "model-v1", tmp_path / "out")
    assert not (tmp_path / "out").exists()  # nothing written when refused


def test_a_model_features_yaml_does_not_know_is_refused(models: Path, day: Path, tmp_path: Path) -> None:
    copy = copy_of(models, tmp_path)
    shutil.copytree(copy / "order-service", copy / "shipping-service")
    with pytest.raises(ReleaseError, match="a model for shipping-service"):
        build(copy, [day], "model-v1", tmp_path / "out")


def test_other_data_is_refused(models: Path, day: Path, tmp_path: Path) -> None:
    other = tmp_path / "day2"
    other.mkdir()
    write_day(other, name="day2", seed=1)
    with pytest.raises(ReleaseError, match="trained on other data"):
        build(models, [other], "model-v1", tmp_path / "out")
    with pytest.raises(ReleaseError, match="trained on other data"):  # the right day plus one more is other data too
        build(models, [day, other], "model-v1", tmp_path / "out")


def test_columns_other_than_features_yaml_are_refused(models: Path, day: Path, tmp_path: Path) -> None:
    copy = copy_of(models, tmp_path)
    for name in ("scaler.json", "detector.json"):  # both renamed, so they still agree with each other
        path = copy / "payment-service" / name
        spec = json.loads(path.read_text())
        spec["columns"] = [c + "_old" for c in spec["columns"]]
        path.write_text(json.dumps(spec))
    with pytest.raises(ReleaseError, match="payment-service was trained on other columns"):
        build(copy, [day], "model-v1", tmp_path / "out")


@pytest.mark.parametrize("version", ["v1", "model-v0", "model-v01", "model-1", "model-v1/../x", "model-v1 "])
def test_a_version_not_named_model_vn_is_refused(models: Path, day: Path, tmp_path: Path, version: str) -> None:
    with pytest.raises(ReleaseError, match="expected model-v1"):
        build(models, [day], version, tmp_path)


def test_the_command_writes_the_archive_and_its_checksum(
    models: Path, day: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["--models", str(models), "--data", str(day), "--version", "model-v2", "--out", str(tmp_path)]
    assert release_cli.main(argv) == 0
    printed = capsys.readouterr().out
    archive = tmp_path / "model-v2.tar"
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    assert (tmp_path / "model-v2.tar.sha256").read_text() == f"{digest}  model-v2.tar\n"  # shasum -c's format
    assert f"sha256 {digest}" in printed
    assert "model-v2: 4 services, trained on 2 segments" in printed
    assert "best epoch 1 of 1" in printed and "18 files" in printed  # 4 × 4 + features.yaml + manifest.json


def test_the_command_refuses_with_a_reason(models: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    other = tmp_path / "day2"
    other.mkdir()
    write_day(other, name="day2", seed=1)
    out = tmp_path / "out"
    argv = ["--models", str(models), "--version", "model-v1", "--out", str(out)]
    assert release_cli.main([*argv, "--data", str(other)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("can't release:") and "trained on other data" in err
    assert release_cli.main([*argv, "--data", str(tmp_path / "empty")]) == 2  # no segments there
    assert "no *.csv.gz" in capsys.readouterr().err
    assert not out.exists()
