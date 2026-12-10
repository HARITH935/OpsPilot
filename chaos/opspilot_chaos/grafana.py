"""Marks each fault on the Grafana dashboards: an annotation from the moment it goes in until it is reverted.

Grafana draws an annotation with a start and an end as a shaded band across every time-series panel whose dashboard
asks for it (ours do: tag `chaos`, deploy/helm/monitoring/dashboards/). So whoever looks at a graph later sees which
bump was a chaos experiment, and which one. Only the id and the name go in, never how the fault is made (which
switch, which setting): that is the graded answer, kept out of everything an investigator reads
(docs/runbooks/README.md).
"""

from __future__ import annotations

import base64
import json
import time
import urllib.request
from typing import Any, Protocol


class Annotations(Protocol):
    def start(self, text: str, tags: list[str]) -> int:
        """Opens an annotation at the current time; returns its id."""
        ...

    def end(self, annotation_id: int) -> None:
        """Gives the annotation its end time (now), which turns it into a band."""
        ...


class NoAnnotations:
    """No Grafana given (a local run, the tests): nothing is marked."""

    def start(self, text: str, tags: list[str]) -> int:
        return 0

    def end(self, annotation_id: int) -> None:
        pass


class GrafanaAnnotations:
    """Grafana's HTTP API (/api/annotations), as its admin user. Organisation-wide annotations, not tied to one
    dashboard: each dashboard shows them by tag."""

    def __init__(self, url: str, user: str, password: str, timeout: float = 10) -> None:
        self._url = url.rstrip("/")
        self._auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
        self._timeout = timeout

    def start(self, text: str, tags: list[str]) -> int:
        answer = self._call("POST", "/api/annotations", {"time": _now_ms(), "tags": tags, "text": text})
        return int(answer["id"])

    def end(self, annotation_id: int) -> None:
        # PATCH changes only the fields given: the start, text and tags stay
        self._call("PATCH", f"/api/annotations/{annotation_id}", {"timeEnd": _now_ms()})

    def _call(self, method: str, path: str, body: dict[str, Any]) -> dict[str, Any]:
        request = urllib.request.Request(  # noqa: S310 (the URL comes from --grafana, given by whoever runs this)
            self._url + path,
            data=json.dumps(body).encode(),
            method=method,
            headers={"Authorization": self._auth, "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=self._timeout) as answer:  # noqa: S310 (as above)
            result: dict[str, Any] = json.load(answer)
            return result


def _now_ms() -> int:
    return int(time.time() * 1000)  # Grafana counts in milliseconds since 1970
