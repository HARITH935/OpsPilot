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


class _File(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_seconds: int = Field(gt=0)
    zero_when_empty: list[str] = []  # names; an empty cell of these means 0 (step 8.2c)
    templates: dict[str, str]
    services: dict[str, _Service]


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
    return Features(spec.step_seconds, tuple(items))
