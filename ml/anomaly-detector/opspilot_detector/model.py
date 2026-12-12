"""The LSTM autoencoder (Part B §B4, ADR 0021 decision 6), one per service.

It reads a window of one service's numbers, 40 steps of 15 s (10 min), squeezes the whole window into 16 numbers and
rebuilds the 40 steps from those 16. Trained on normal windows only, it learns to rebuild *normal* well. A window
unlike anything it has seen comes back wrong, and how wrong (the reconstruction error) is the anomaly score; the
features it rebuilt worst are the signals to blame.

Input: float32 tensors shaped (windows, steps, features), already scaled to about 0..1 (step 8.2b).
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass

import torch
from torch import nn

WINDOW = 40  # steps of 15 s = 10 min (B4)
HIDDEN = 64  # numbers each LSTM layer carries from step to step (B4: 2 × 64)
LAYERS = 2
LATENT = 16  # the whole window squeezed into this many numbers (B4)


class LstmAutoencoder(nn.Module):
    def __init__(self, features: int, hidden: int = HIDDEN, layers: int = LAYERS, latent: int = LATENT) -> None:
        super().__init__()
        if features < 1:
            raise ValueError(f"a model needs at least one feature, got {features}")
        self.features = features
        # batch_first: tensors are (windows, steps, features), the order the data comes in
        self.encoder = nn.LSTM(features, hidden, num_layers=layers, batch_first=True)
        self.to_latent = nn.Linear(hidden, latent)
        self.from_latent = nn.Linear(latent, hidden)
        self.decoder = nn.LSTM(hidden, hidden, num_layers=layers, batch_first=True)
        self.output = nn.Linear(hidden, features)  # back from 64 numbers per step to one per feature

    def forward(self, windows: torch.Tensor) -> torch.Tensor:
        """(windows, steps, features) in, the same shape out: each window as the model rebuilds it."""
        _, (state, _) = self.encoder(windows)  # state: (layers, windows, hidden) after the last step
        latent = self.to_latent(state[-1])  # the top layer's memory of the whole window → 16 numbers
        steps = windows.size(1)
        # The decoder gets only those 16 numbers, the same at every step, and must unfold them into 40 steps again:
        # nothing of the original window reaches the output any other way, so it can't just copy its input.
        seed = self.from_latent(latent).unsqueeze(1).expand(-1, steps, -1)
        rebuilt, _ = self.decoder(seed)
        return self.output(rebuilt)


def feature_errors(model: LstmAutoencoder, windows: torch.Tensor, newest: int | None = None) -> torch.Tensor:
    """The mean squared reconstruction error per window and feature: (windows, features).

    Over all the window's steps by default, which is what training minimises. With `newest`, over only its last
    `newest` steps: the detector's score (detector.py, ADR 0021 addendum 3). The model still reads the whole window;
    only the error of its newest minute counts. Averaged over the features it is the window's score; its largest
    entries, relative to normal, name the signals to blame (B4's top 3).
    """
    _check(windows, model.features, "windows")
    steps = windows.size(1)
    newest = steps if newest is None else newest
    if not 1 <= newest <= steps:
        raise ValueError(f"newest must be between 1 and the window's {steps} steps, got {newest}")
    model.eval()  # no training behaviour while scoring
    with torch.no_grad():  # no gradients needed: faster, less memory
        return ((model(windows) - windows)[:, -newest:] ** 2).mean(dim=1)  # [:, -newest:]: the last steps only


def scores(model: LstmAutoencoder, windows: torch.Tensor) -> torch.Tensor:
    """Per window, its mean squared reconstruction error over all steps and features: training's validation loss.

    (The detector's alarm score reads only the newest steps: feature_errors with `newest`, ADR 0021 addendum 3.)
    """
    return feature_errors(model, windows).mean(dim=1)


@dataclass(frozen=True)
class Training:
    train_loss: list[float]  # per epoch: the mean loss over the training windows
    val_loss: list[float]  # per epoch: the mean score of the validation windows
    best_epoch: int  # 1-based: the epoch whose weights the model keeps

    @property
    def epochs(self) -> int:
        return len(self.val_loss)


def train(
    train_windows: torch.Tensor,
    val_windows: torch.Tensor,
    *,
    epochs: int = 100,
    batch_size: int = 64,
    learning_rate: float = 1e-3,
    patience: int = 10,
    seed: int = 0,
) -> tuple[LstmAutoencoder, Training]:
    """A new model, trained on `train_windows` and judged on `val_windows`.

    Adam on the mean squared reconstruction error. After each epoch (one pass over every training window, in a new
    random order) the validation windows are scored; the model keeps the weights of the best epoch and stops once
    `patience` epochs in a row brought nothing better (early stopping). The same seed gives the same model.

    It learns in steps: a long plateau, then a drop, and faster patterns (a full wave within the window) come last,
    after thousands of updates (tests/test_model.py). Hence a generous patience; step 8.2b sets these on real data.
    """
    features = train_windows.size(-1) if train_windows.dim() == 3 else 0
    _check(train_windows, features, "train_windows")
    _check(val_windows, features, "val_windows")
    if min(epochs, batch_size, patience) < 1 or learning_rate <= 0:
        raise ValueError("epochs, batch_size and patience must be at least 1, learning_rate above 0")

    torch.manual_seed(seed)  # the starting weights
    order_generator = torch.Generator().manual_seed(seed)  # the order of the windows in each epoch
    model = LstmAutoencoder(features)
    optimiser = torch.optim.Adam(model.parameters(), lr=learning_rate)

    best_loss, best_epoch, best_state = math.inf, 0, copy.deepcopy(model.state_dict())
    train_loss: list[float] = []
    val_loss: list[float] = []
    for epoch in range(1, epochs + 1):
        model.train()
        order = torch.randperm(len(train_windows), generator=order_generator)
        total = 0.0
        for start in range(0, len(order), batch_size):
            batch = train_windows[order[start : start + batch_size]]
            optimiser.zero_grad()  # forget the previous batch's gradients
            loss = nn.functional.mse_loss(model(batch), batch)
            loss.backward()  # how each weight should move to shrink the loss
            optimiser.step()  # move them a little
            total += loss.item() * len(batch)
        train_loss.append(total / len(train_windows))
        val_loss.append(scores(model, val_windows).mean().item())

        if val_loss[-1] < best_loss:
            best_loss, best_epoch, best_state = val_loss[-1], epoch, copy.deepcopy(model.state_dict())
        elif epoch - best_epoch >= patience:
            break  # no better epoch for `patience` epochs: more training would only learn the training windows by heart

    model.load_state_dict(best_state)
    model.eval()
    return model, Training(train_loss=train_loss, val_loss=val_loss, best_epoch=best_epoch)


def _check(windows: torch.Tensor, features: int, name: str) -> None:
    if windows.dim() != 3 or len(windows) == 0 or windows.size(1) == 0:
        shape = tuple(windows.shape)
        raise ValueError(f"{name} must be a non-empty (windows, steps, features) tensor, got shape {shape}")
    if windows.size(2) != features or features < 1:
        raise ValueError(f"{name} has {windows.size(2)} features, the model {features}")
    # (float64 is refused by PyTorch itself: "input dtype does not match weight dtype (torch.float32)")
