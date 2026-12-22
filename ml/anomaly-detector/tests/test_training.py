"""Training one model per service and recording it in MLflow, on made-up segments with the real features.yaml."""

import math
import shutil
from pathlib import Path

import numpy as np
import pytest
import torch
from days import write_day

import train as train_cli
from opspilot_detector import dataset, training
from opspilot_detector import features as feature_file
from opspilot_detector.detector import Detector
from opspilot_detector.model import feature_errors, scores
from opspilot_detector.training import Settings, Trained, dataset_hash, load_model, load_segments, train_service

SERVICE = "payment-service"  # the smallest: 13 features
QUICK = Settings(epochs=2, batch_size=32)


@pytest.fixture(scope="module")
def day(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("day1")
    write_day(folder)
    return folder


@pytest.fixture(scope="module")
def trained(day: Path, tmp_path_factory: pytest.TempPathFactory) -> tuple[Trained, Path]:
    out = tmp_path_factory.mktemp("out")
    segments, paths = load_segments(day, 15)
    return train_service(segments, feature_file.load(), SERVICE, QUICK, out, dataset_hash(paths)), out


def test_training_writes_the_model_the_scaler_and_a_report(trained: tuple[Trained, Path]) -> None:
    result, out = trained
    folder = out / SERVICE
    assert sorted(p.name for p in folder.iterdir()) == ["detector.json", "model.pt", "scaler.json", "training.json"]
    assert Trained.model_validate_json((folder / "training.json").read_text()) == result
    # 2 segments × (200 training rows → 161 windows, 50 validation rows → 11)
    # (the empty db_wait_s cells are read as 0, features.yaml's zero_when_empty, so no window is lost)
    assert (result.train_windows, result.val_windows, result.gaps) == (322, 22, 0)
    assert len(result.columns) == 13 and result.columns[0].startswith(f"{SERVICE}.")
    assert result.epochs == 2 == len(result.train_loss) == len(result.val_loss)
    assert result.best_val_loss == min(result.val_loss)
    assert result.val_loss[result.best_epoch - 1] == result.best_val_loss


def test_the_saved_model_is_the_best_epochs_and_scores_like_it(day: Path, trained: tuple[Trained, Path]) -> None:
    result, out = trained
    model, scaler, detector = load_model(out / SERVICE)
    segments, _ = load_segments(day, 15)
    # scored the way serving will: judged against the recent past (8.7) and with the same empty-cell rule, or the
    # scaling wouldn't match
    features = feature_file.load()
    judged = [dataset.judged_against_recent(s, features) for s in segments]
    prepared = dataset.prepare(judged, result.columns, zero_when_empty=features.zero_when_empty)
    assert scaler == prepared.scaler
    # the loaded weights give exactly the validation loss of the best epoch
    val = torch.from_numpy(prepared.val)
    assert scores(model, val).mean().item() == pytest.approx(result.best_val_loss, rel=1e-5)
    # and the alarm line is the 99.5th percentile of those windows' scores on their newest 4 steps (addendum 3)
    assert detector.threshold == result.threshold and detector.newest_steps == 4
    newest = feature_errors(model, val, newest=4).mean(dim=1).numpy()
    assert detector.threshold == pytest.approx(float(np.quantile(newest, 0.995)), rel=1e-5)
    assert detector.columns == result.columns


def test_the_best_epoch_is_kept_when_it_is_not_the_last(day: Path, tmp_path: Path) -> None:
    # A learning rate far too big: the loss jumps around, so early stopping ends the run 2 epochs after its best
    segments, _ = load_segments(day, 15)
    wild = Settings(epochs=30, batch_size=32, learning_rate=1.0, patience=2)
    result = train_service(segments, feature_file.load(), SERVICE, wild, tmp_path, "x")
    assert result.epochs < 30 and result.best_epoch == result.epochs - 2
    assert result.best_val_loss == min(result.val_loss) < result.val_loss[-1]


def test_mlflow_records_the_run(trained: tuple[Trained, Path]) -> None:
    result, out = trained
    client, experiment_id = training.tracking(out)
    run = client.get_run(result.mlflow_run_id)
    assert run.info.status == "FINISHED" and run.info.experiment_id == experiment_id
    assert run.info.run_name == SERVICE
    params = run.data.params
    assert params["service"] == SERVICE and params["window"] == "40" and params["latent"] == "16"
    assert params["epochs"] == "2" and params["train_windows"] == "322"
    assert params["columns"].split(",") == result.columns
    assert run.data.tags["dataset_sha256"] == result.dataset_sha256
    curve = client.get_metric_history(result.mlflow_run_id, "val_loss")
    assert [m.step for m in curve] == [1, 2]
    assert [m.value for m in curve] == pytest.approx(result.val_loss)
    assert run.data.metrics["best_epoch"] == result.best_epoch
    assert run.data.metrics["threshold"] == pytest.approx(result.threshold)
    assert sorted(a.path for a in client.list_artifacts(result.mlflow_run_id)) == [
        "detector.json",
        "model.pt",
        "scaler.json",
        "training.json",
    ]


def test_a_crash_leaves_a_failed_run(day: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("out of memory")

    monkeypatch.setattr(training, "train", broken)
    segments, _ = load_segments(day, 15)
    with pytest.raises(RuntimeError, match="out of memory"):
        train_service(segments, feature_file.load(), SERVICE, QUICK, tmp_path, "x")
    client, experiment_id = training.tracking(tmp_path)
    [run] = client.search_runs([experiment_id])
    assert run.info.status == "FAILED"  # not left "running" forever
    assert not (tmp_path / SERVICE).exists()


def test_the_dataset_hash_is_a_fingerprint_of_names_and_bytes(tmp_path: Path) -> None:
    first, second = write_day(tmp_path)
    fingerprint = dataset_hash([first, second])
    assert fingerprint == dataset_hash([second, first])  # the order they're given in doesn't matter
    assert len(fingerprint) == 64
    renamed = first.rename(tmp_path / "day1-segment0.csv.gz")  # still sorts first: only the name differs
    assert dataset_hash([renamed, second]) != fingerprint
    data = bytearray(renamed.read_bytes())
    data[-1] ^= 1
    renamed.write_bytes(bytes(data))
    assert dataset_hash([renamed, second]) != fingerprint


def test_no_segments_is_refused(tmp_path: Path) -> None:
    with pytest.raises(dataset.DatasetError, match=r"no \*\.csv\.gz"):
        load_segments(tmp_path, 15)


def test_several_days_are_one_dataset(day: Path, tmp_path: Path) -> None:
    day2 = tmp_path / "day2"
    day2.mkdir()
    write_day(day2, name="day2", seed=1)
    segments, paths = load_segments([day, day2], 15)
    assert [s.name for s in segments] == ["day1-segment1", "day1-segment2", "day2-segment1", "day2-segment2"]
    assert dataset_hash(paths) == dataset_hash(sorted(day.glob("*.csv.gz")) + sorted(day2.glob("*.csv.gz")))
    assert dataset_hash(paths) != dataset_hash(sorted(day.glob("*.csv.gz")))  # day1 alone is another dataset
    # one folder, given as a list or on its own, is the same
    assert [s.name for s in load_segments([day], 15)[0]] == [s.name for s in load_segments(day, 15)[0]]
    with pytest.raises(dataset.DatasetError, match="no"):
        load_segments([day, tmp_path / "empty"], 15)  # every folder must hold segments


def test_a_day_given_twice_is_refused(day: Path) -> None:
    with pytest.raises(dataset.DatasetError, match="day1-segment1.csv.gz is there twice"):
        load_segments([day, day], 15)


def test_settings_refuse_nonsense() -> None:
    with pytest.raises(ValueError):
        Settings(epochs=0)
    with pytest.raises(ValueError):
        Settings(learning_rate=-1)


# --- the command line ---


def test_the_command_trains_the_services_asked_for(
    day: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = train_cli.main(["--data", str(day), "--out", str(tmp_path), "--service", SERVICE, "--epochs", "1"])
    printed = capsys.readouterr().out
    assert code == 0
    assert "2 segments" in printed and f"{SERVICE}: training" in printed
    assert "322 training / 22 validation windows" in printed and "best epoch 1 of 1" in printed
    assert [p.name for p in tmp_path.iterdir() if p.is_dir() and p.name != "mlartifacts"] == [SERVICE]
    assert (tmp_path / "mlflow.db").exists()
    trained = Trained.model_validate_json((tmp_path / SERVICE / "training.json").read_text())
    assert trained.settings.epochs == 1 and not math.isnan(trained.best_val_loss)


def test_the_command_trains_on_several_days(day: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    day2 = tmp_path / "day2"
    day2.mkdir()
    write_day(day2, name="day2", seed=1)
    out = tmp_path / "out"
    argv = ["--data", str(day), "--data", str(day2), "--out", str(out), "--service", SERVICE, "--epochs", "1"]
    assert train_cli.main(argv) == 0
    printed = capsys.readouterr().out
    assert f"4 segments from {day} + {day2}" in printed
    assert "644 training / 44 validation windows" in printed  # twice one day's 322 / 22
    trained = Trained.model_validate_json((out / SERVICE / "training.json").read_text())
    _, paths = load_segments([day, day2], 15)
    assert trained.dataset_sha256 == dataset_hash(paths)  # the fingerprint covers both days


def test_the_command_refuses_an_unknown_service_and_unusable_data(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exit_:
        train_cli.main(["--data", str(tmp_path), "--out", str(tmp_path), "--service", "nope"])
    assert exit_.value.code == 2
    assert train_cli.main(["--data", str(tmp_path), "--out", str(tmp_path / "out")]) == 2  # no segments


def test_a_detector_for_other_columns_is_refused(trained: tuple[Trained, Path], tmp_path: Path) -> None:
    _, out = trained
    folder = tmp_path / SERVICE
    shutil.copytree(out / SERVICE, folder)
    detector = Detector.model_validate_json((folder / "detector.json").read_text())
    renamed = detector.model_copy(update={"columns": [c + "_old" for c in detector.columns]})
    (folder / "detector.json").write_text(renamed.model_dump_json())
    with pytest.raises(dataset.DatasetError, match="disagree on the columns"):
        load_model(folder)


def test_the_command_leaves_the_features_it_trained_with_next_to_the_models(day: Path, tmp_path: Path) -> None:
    # A `relative` rule (8.7) changes the numbers: evaluate.py and release.py must use the file the models saw
    argv = ["--data", str(day), "--out", str(tmp_path), "--service", SERVICE, "--epochs", "1"]
    assert train_cli.main(argv) == 0
    assert (tmp_path / "features.yaml").read_bytes() == feature_file.FILE.read_bytes()
    (tmp_path / "features.yaml").write_text("step_seconds: 15\n")  # models of other features in the folder
    with pytest.raises(SystemExit) as exit_:
        train_cli.main(argv)
    assert exit_.value.code == 2
