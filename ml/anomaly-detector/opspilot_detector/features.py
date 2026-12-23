"""features.yaml as data: the exact query behind every number the detector reads (ADR 0021 decision 4).

The export (training data) and later the detector (serving) both load the file through here, so a feature is
computed the same way in both. A mistake in the file (an unknown template, a name used twice, a misspelt key) stops
the load with a message, instead of quietly training on something else.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

FILE = Path(__file__).resolve().parent.parent / "features.yaml"
PLACEHOLDER = "{service}"


class _Service(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a misspelt key is an error, not ignored

    templates: list[str] = []
    own: dict[str, str] = {}


class _Relative(BaseModel):
    model_config = ConfigDict(extra="forbid")

    history_steps: int = Field(gt=0)  # how far back "its recent past" reaches
    min_active: int = Field(gt=0)  # fewer positive values than this in that past: no baseline (0)
    softening: dict[str, float]  # feature name → k, in the feature's own unit


class _File(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_seconds: int = Field(gt=0)
    zero_when_empty: list[str] = []  # names; an empty cell of these means 0 (step 8.2c)
    relative: _Relative | None = None  # step 8.7: features judged against their own recent past
    templates: dict[str, str]
    services: dict[str, _Service]


@dataclass(frozen=True)
class Relative:
    """Features judged against their own recent past (step 8.7, ADR 0021 addendum 9): such a feature x becomes
    log((x + k) / (base + k)), base = the median of x's positive values in the `history_steps` steps before (0 with
    fewer than `min_active` of them). The first `history_steps` steps of a segment are only its history."""

    history_steps: int
    min_active: int
    softening: dict[str, float]  # column → k


@dataclass(frozen=True)
class Feature:
    service: str
    name: str
    query: str  # PromQL, with the service filled in
    zero_when_empty: bool = False  # empty = nothing happened in that minute → read as 0

    @property
    def column(self) -> str:
        return f"{self.service}.{self.name}"  # e.g. "order-service.latency_p95_s"


@dataclass(frozen=True)
class Features:
    step_seconds: int
    items: tuple[Feature, ...]  # in the file's order: services first to last, templates before own
    relative: Relative | None = None  # none: every feature as Prometheus gives it (model-v1)

    @property
    def history_steps(self) -> int:
        """Steps a segment spends as history before its first value (0 without a `relative` rule)."""
        return self.relative.history_steps if self.relative else 0

    @property
    def columns(self) -> list[str]:
        return [f.column for f in self.items]

    @property
    def services(self) -> list[str]:
        return list(dict.fromkeys(f.service for f in self.items))

    @property
    def zero_when_empty(self) -> set[str]:
        """The columns whose empty cells mean 0."""
        return {f.column for f in self.items if f.zero_when_empty}


def _one_line(query: str) -> str:
    return " ".join(query.split())  # YAML's folded lines leave runs of spaces; the query reads the same without them


def load(path: Path = FILE) -> Features:
    spec = _File.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    items: list[Feature] = []
    for service, wanted in spec.services.items():
        names: set[str] = set()

        def add(name: str, query: str, service: str = service, names: set[str] = names) -> None:
            if name in names:
                raise ValueError(f"{service}: the feature {name!r} is defined twice")
            names.add(name)
            items.append(Feature(service, name, _one_line(query), name in spec.zero_when_empty))

        for name in wanted.templates:
            if name not in spec.templates:
                raise ValueError(f"{service}: no template called {name!r}")
            add(name, spec.templates[name].replace(PLACEHOLDER, service))
        for name, query in wanted.own.items():
            if PLACEHOLDER in query:
                raise ValueError(f"{service}.{name}: an own feature names its service itself, not {PLACEHOLDER}")
            add(name, query)
    unknown = sorted(set(spec.zero_when_empty) - {f.name for f in items})
    if unknown:
        raise ValueError(f"zero_when_empty names {unknown[0]!r}, which no service has")
    return Features(spec.step_seconds, tuple(items), _relative(spec, items))


def _relative(spec: _File, items: list[Feature]) -> Relative | None:
    rule = spec.relative
    if rule is None:
        return None
    if rule.min_active > rule.history_steps:
        raise ValueError(f"relative: min_active {rule.min_active} is more than history_steps {rule.history_steps}")
    for name, k in rule.softening.items():
        if not any(f.name == name for f in items):
            raise ValueError(f"relative names {name!r}, which no service has")
        # The baseline counts positive values only: 0 must mean "nothing happened", so empty must read as 0
        if name not in spec.zero_when_empty:
            raise ValueError(f"relative: {name!r} must be in zero_when_empty")
        if not k > 0:
            raise ValueError(f"relative: {name!r} needs a softening above 0, got {k}")
    columns = {f.column: rule.softening[f.name] for f in items if f.name in rule.softening}
    return Relative(rule.history_steps, rule.min_active, columns)
