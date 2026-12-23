"""A model version as one file for a GitHub Release (step 8.3d, ADR 0021 decision 7: the registry is GitHub Releases).

<version>.tar holds the folder <version>/ with
- manifest.json   what is inside: each service's MLflow run id and alarm line, the data's fingerprint, every sha256
- features.yaml   the queries the models were trained on: serving must ask Prometheus exactly these
- <service>/      model.pt, scaler.json, detector.json, training.json, as train.py wrote them

Unpacked, the folder is a train.py output folder, so evaluate.py --models takes it as it is.

The archive is reproducible: the same files give the same bytes (no dates, no owner, a fixed order), so its sha256 can
be checked by anyone who builds it again, and it is the pin serving downloads the release with (8.4). Not compressed:
the weights are near-random floats that gzip hardly shrinks, and gzip's output depends on the zlib build.
"""

from __future__ import annotations

import hashlib
import io
import re
import tarfile
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel

from opspilot_detector import dataset
from opspilot_detector import features as feature_file
from opspilot_detector.training import Trained, dataset_hash, load_model, load_segments

FILES = ("model.pt", "scaler.json", "detector.json", "training.json")  # per service, as train.py writes them
VERSION = re.compile(r"model-v[1-9][0-9]*")  # model-v1, model-v2, ...: the release's tag, and the folder inside


class ReleaseError(ValueError):
    """The models can't be released as they are (a service or file missing, other data, other columns)."""


class ServiceEntry(BaseModel):
    mlflow_run_id: str
    threshold: float  # the alarm line
    best_epoch: int
    epochs: int  # how many ran before early stopping
    features: int


class Manifest(BaseModel):
    version: str
    dataset_sha256: str  # training.py's fingerprint of the data, recomputed from the files below
    data: list[str]  # the segment files the models were trained on (committed in data/normal/)
    services: dict[str, ServiceEntry]
    files: dict[str, str]  # path inside <version>/ → its sha256


def build(
    models: Path,
    data: Sequence[Path],
    version: str,
    out: Path,
    features_file: Path | None = None,
) -> tuple[Path, Manifest]:
    """Check the models, then write <out>/<version>.tar. Returns the archive and its manifest.

    `features_file`: by default the one train.py left next to the models (the file they were trained on), else the
    repo's."""
    if not VERSION.fullmatch(version):
        raise ReleaseError(f"version {version!r}: expected model-v1, model-v2, ...")
    if features_file is None:
        features_file = models / "features.yaml" if (models / "features.yaml").is_file() else feature_file.FILE
    features = feature_file.load(features_file)
    wanted = sorted(features.services)
    found = sorted(p.parent.name for p in models.glob("*/detector.json"))
    for service in wanted:
        if service not in found:
            raise ReleaseError(f"no model for {service} in {models}: a release without it would never alarm on it")
    for service in found:
        if service not in wanted:
            raise ReleaseError(f"a model for {service}, which {features_file.name} doesn't have")

    # The data's fingerprint, as train.py took it: proves which committed files the models were trained on
    _, paths = load_segments(list(data), features.step_seconds)
    fingerprint = dataset_hash(paths)

    members: dict[str, bytes] = {"features.yaml": features_file.read_bytes()}
    entries: dict[str, ServiceEntry] = {}
    for service in wanted:
        folder = models / service
        missing = [name for name in FILES if not (folder / name).is_file()]
        if missing:
            raise ReleaseError(f"{folder}: {', '.join(missing)} missing")
        _, _, detector = load_model(folder)  # the weights fit the columns, the scaler and the detector agree
        if detector.columns != dataset.service_columns(features, service):
            raise ReleaseError(f"{service} was trained on other columns than {features_file.name}'s")
        trained = Trained.model_validate_json((folder / "training.json").read_text())
        if trained.dataset_sha256 != fingerprint:
            raise ReleaseError(
                f"{service} was trained on other data (sha256 {trained.dataset_sha256[:12]}, "
                f"the files given: {fingerprint[:12]})"
            )
        entries[service] = ServiceEntry(
            mlflow_run_id=trained.mlflow_run_id,
            threshold=trained.threshold,
            best_epoch=trained.best_epoch,
            epochs=trained.epochs,
            features=len(trained.columns),
        )
        for name in FILES:
            members[f"{service}/{name}"] = (folder / name).read_bytes()

    manifest = Manifest(
        version=version,
        dataset_sha256=fingerprint,
        data=sorted(p.name for p in paths),
        services=entries,
        files={path: hashlib.sha256(content).hexdigest() for path, content in sorted(members.items())},
    )
    members["manifest.json"] = (manifest.model_dump_json(indent=2) + "\n").encode()

    out.mkdir(parents=True, exist_ok=True)
    archive = out / f"{version}.tar"
    archive.write_bytes(_tar(version, members))
    return archive, manifest


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tar(top: str, members: dict[str, bytes]) -> bytes:
    """A tar whose bytes depend only on the names and contents: every date 0, no owner, entries in name order."""
    buffer = io.BytesIO()
    folders = sorted({top} | {f"{top}/{path.rsplit('/', 1)[0]}" for path in members if "/" in path})
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for folder in folders:
            tar.addfile(_entry(folder, tarfile.DIRTYPE, 0o755))
        for path in sorted(members):
            content = members[path]
            info = _entry(f"{top}/{path}", tarfile.REGTYPE, 0o644)
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


def _entry(name: str, kind: bytes, mode: int) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type = kind
    info.mode = mode
    info.mtime = 0  # a date would make every rebuild a different file
    info.uid = info.gid = 0
    info.uname = info.gname = ""  # not whoever built it
    return info
