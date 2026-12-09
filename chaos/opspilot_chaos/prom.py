"""Asking Prometheus for one number: the value of a scenario's signal query right now."""

from __future__ import annotations

import json
import math
import urllib.parse
import urllib.request
from typing import Any, Protocol

TIMEOUT = 10  # seconds per query


class Prometheus(Protocol):
    def value(self, query: str) -> float | None:
        """The query's value now; None when it has no data (no series yet, or Prometheus unreachable)."""
        ...


def parse(body: dict[str, Any]) -> float | None:
    """The number in an /api/v1/query answer. A vector with several series is summed (signals are written as one
    sum(...) series anyway); an empty vector and NaN mean "no data"."""
    data = body.get("data") or {}
    if data.get("resultType") == "scalar":
        values = [float(data["result"][1])]
    else:
        values = [float(series["value"][1]) for series in data.get("result", [])]
    values = [v for v in values if not math.isnan(v)]
    return sum(values) if values else None


class HttpPrometheus:
    """Prometheus at a URL: in CI a kubectl port-forward (http://localhost:9090), locally Compose's."""

    def __init__(self, url: str) -> None:
        self._url = url.rstrip("/")

    def value(self, query: str) -> float | None:
        address = f"{self._url}/api/v1/query?{urllib.parse.urlencode({'query': query})}"
        try:
            with urllib.request.urlopen(address, timeout=TIMEOUT) as answer:  # noqa: S310 (our own Prometheus URL)
                return parse(json.load(answer))
        except (OSError, ValueError, KeyError):
            return None  # unreachable or an odd answer: "no data", the runner keeps asking until its deadline
