"""The LSTM autoencoder on made-up data: smooth waves are "normal", a spike or a dead signal is not.

Real telemetry comes in step 8.2b. Here the question is only whether the model does what an anomaly detector needs:
rebuild what it was trained on, fail on what it wasn't, and point at the feature that broke.
"""

import math

import pytest
import torch

from opspilot_detector.model import WINDOW, LstmAutoencoder, feature_errors, scores, train

PERIODS = (20.0, 40.0, 80.0)  # steps: each feature its own slow wave


def waves(count: int, seed: int) -> torch.Tensor:
    """`count` normal windows of 3 features: sine waves (each window its own phase) between 0.2 and 0.8, plus noise."""
    generator = torch.Generator().manual_seed(seed)
    steps = torch.arange(WINDOW, dtype=torch.float32)[None, :, None]
    period = torch.tensor(PERIODS)[None, None, :]
    phase = torch.rand(count, 1, len(PERIODS), generator=generator) * 2 * math.pi
    clean = 0.5 + 0.3 * torch.sin(2 * math.pi * steps / period + phase)
    return clean + 0.02 * torch.randn(count, WINDOW, len(PERIODS), generator=generator)


def spiked(window: torch.Tensor, feature: int) -> torch.Tensor:
    broken = window.clone()
    broken[:, 25:35, feature] = 1.0  # 10 steps (2.5 min) far above the wave: a latency spike, say
    return broken


def dead(window: torch.Tensor, feature: int) -> torch.Tensor:
    broken = window.clone()
    broken[:, 25:, feature] = 0.0  # the signal stops: a service that went silent
    return broken


@pytest.fixture(scope="module")
def trained() -> tuple[LstmAutoencoder, object, torch.Tensor]:
    # Small on purpose (~640 weight updates, ~15 s): enough to separate normal from broken, not to learn every wave
    val = waves(64, seed=2)
    model, history = train(waves(256, seed=1), val, epochs=40, batch_size=16, patience=5, seed=0)
    return model, history, val


def middle_guess_error(windows: torch.Tensor) -> torch.Tensor:
    """Per feature, the error of a model that only says "each window's middle value": its variance in time."""
    return windows.var(dim=1).mean(dim=0)


def test_the_sizes_are_part_bs() -> None:
    model = LstmAutoencoder(features=5)
    assert (model.encoder.hidden_size, model.encoder.num_layers) == (64, 2)  # encoder 2 × 64
    assert model.to_latent.out_features == 16  # latent 16
    assert (model.decoder.hidden_size, model.decoder.num_layers) == (64, 2)  # decoder 2 × 64
    assert model.output.out_features == 5


def test_newest_counts_only_the_last_steps_of_each_window() -> None:
    torch.manual_seed(0)
    model = LstmAutoencoder(features=3)
    windows = waves(8, seed=3)
    with torch.no_grad():
        squared = (model(windows) - windows) ** 2  # (windows, steps, features)
    assert torch.allclose(feature_errors(model, windows, newest=4), squared[:, -4:].mean(dim=1))
    assert torch.allclose(feature_errors(model, windows, newest=1), squared[:, -1])
    assert torch.equal(feature_errors(model, windows, newest=WINDOW), feature_errors(model, windows))
    for wrong in (0, WINDOW + 1):
        with pytest.raises(ValueError, match="newest must be between 1 and"):
            feature_errors(model, windows, newest=wrong)


def test_a_window_comes_back_in_the_same_shape() -> None:
    torch.manual_seed(0)
    model = LstmAutoencoder(features=3)
    windows = waves(8, seed=0)
    assert model(windows).shape == (8, WINDOW, 3)
    assert feature_errors(model, windows).shape == (8, 3)
    assert scores(model, windows).shape == (8,)


def test_training_learns_to_rebuild_normal(trained: tuple) -> None:
    model, history, val = trained
    assert min(history.val_loss) < history.val_loss[0]  # better than after the first pass
    # Within this small budget the slow wave (half a cycle per window) is learned: far below guessing its middle.
    # The faster ones (1 and 2 cycles per window) need thousands of updates: the slow test below.
    errors = feature_errors(model, val).mean(dim=0)
    assert errors[2] < middle_guess_error(val)[2] / 5


@pytest.mark.slow
def test_with_real_amounts_of_training_it_learns_every_wave() -> None:
    # ~3,800 updates (~2 min on a laptop), about what 8.2b's ~5,800 windows per service give. Measured 2026-12-10:
    # 0.0029 / 0.0034 / 0.0017 against 0.046 / 0.047 / 0.025 for guessing the middle, i.e. 14-16x better.
    val = waves(128, seed=2)
    model, _ = train(waves(2048, seed=1), val, epochs=60, batch_size=32, patience=10, seed=0)
    assert (feature_errors(model, val).mean(dim=0) < middle_guess_error(val) / 5).all()


def test_it_keeps_the_best_epoch_and_stops_by_the_rule(trained: tuple) -> None:
    model, history, val = trained
    assert scores(model, val).mean().item() == pytest.approx(min(history.val_loss), abs=1e-6)
    assert history.epochs == 40 or history.epochs - history.best_epoch == 5  # all, or `patience` without progress


@pytest.mark.parametrize("break_it", [spiked, dead])
@pytest.mark.parametrize("feature", [0, 1, 2])
def test_a_broken_window_scores_above_every_normal_one(trained: tuple, break_it, feature: int) -> None:
    model, _, _ = trained
    normal = waves(200, seed=3)  # never seen in training
    broken = break_it(waves(1, seed=4), feature)
    assert scores(model, broken).item() > scores(model, normal).max().item()


@pytest.mark.parametrize("break_it", [spiked, dead])
@pytest.mark.parametrize("feature", [0, 1, 2])
def test_the_broken_feature_is_the_most_unusual_one(trained: tuple, break_it, feature: int) -> None:
    model, _, val = trained
    errors = feature_errors(model, break_it(waves(1, seed=4), feature))
    # Each feature against its own normal error level, not the raw errors: a feature the model rebuilds poorly even
    # when all is well (here the fast waves) would otherwise always look worst. Step 8.3's attribution does the same.
    normal = feature_errors(model, val).mean(dim=0)
    assert (errors / normal).argmax(dim=1).item() == feature  # the top signal to blame (B4)


def test_raw_errors_would_blame_the_wrong_feature(trained: tuple) -> None:
    # Why the test above divides: feature 2 (the slow wave, well learned) breaks, yet a raw comparison blames 1
    model, _, _ = trained
    errors = feature_errors(model, spiked(waves(1, seed=4), 2))
    assert errors.argmax(dim=1).item() != 2


def test_the_same_seed_gives_the_same_model() -> None:
    data, val = waves(64, seed=5), waves(16, seed=6)
    first, _ = train(data, val, epochs=2, seed=7)
    again, _ = train(data, val, epochs=2, seed=7)
    other, _ = train(data, val, epochs=2, seed=8)
    assert torch.equal(scores(first, val), scores(again, val))
    assert not torch.equal(scores(first, val), scores(other, val))


def test_it_stops_early_when_validation_gets_no_better() -> None:
    # A learning rate far too big: the weights jump around and validation never beats its best for long
    val = waves(16, seed=6)
    model, history = train(waves(64, seed=5), val, epochs=30, learning_rate=0.5, patience=2, seed=0)
    assert history.epochs < 30
    assert history.epochs - history.best_epoch == 2
    # and the model is the best epoch's, not the last one's (here they differ)
    assert scores(model, val).mean().item() == pytest.approx(history.val_loss[history.best_epoch - 1], abs=1e-6)
    assert history.val_loss[-1] != pytest.approx(history.val_loss[history.best_epoch - 1], abs=1e-6)


@pytest.mark.parametrize(
    ("windows", "message"),
    [
        (torch.zeros(4, WINDOW), "non-empty"),  # 2-D: no feature axis
        (torch.zeros(0, WINDOW, 3), "non-empty"),
        (torch.zeros(4, WINDOW, 2), "2 features, the model 3"),
        (torch.zeros(4, WINDOW, 3, dtype=torch.float64), "float32"),  # PyTorch's own check: weights are float32
    ],
)
def test_wrong_windows_are_refused(windows: torch.Tensor, message: str) -> None:
    torch.manual_seed(0)
    with pytest.raises(ValueError, match=message):
        feature_errors(LstmAutoencoder(features=3), windows)


def test_training_and_validation_must_have_the_same_features() -> None:
    with pytest.raises(ValueError, match="features"):
        train(waves(8, seed=0), waves(8, seed=1)[:, :, :2], epochs=1)
