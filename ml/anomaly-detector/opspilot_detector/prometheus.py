"""Asking Prometheus for a query's values over a time range (its /api/v1/query_range), one value per step."""

from __future__ import annotations

import json
import math
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Protocol

TIMEOUT = 30  # seconds per query: a range of hours is more work for Prometheus than one value


class PrometheusError(Exception):
    """Prometheus refused the query (bad PromQL, too many points) or couldn't be reached. Never "no data": the
    export must not quietly write empty columns because of a typo."""


class RangeQuery(Protocol):
    def range(self, query: str, start: int, end: int, step: int) -> dict[int, float]:
        """The query's value at start, start + step, ... end (unix seconds); a moment without data is left out."""
        ...


def parse_matrix(body: dict[str, Any]) -> dict[int, float]:
    """The values in a query_range answer, by time. Several series at one moment are added up (each feature is
    written as one sum, so that's only a safety net); NaN (e.g. 0 / 0) counts as no data."""
    if body.get("status") != "success":
        raise PrometheusError(f"{body.get('errorType', 'error')}: {body.get('error', body)}")
    values: dict[int, float] = {}
    for series in body["data"]["result"]:
        for moment, text in series["values"]:
            value = float(text)
            if math.isnan(value):
                continue
            at = round(float(moment))
            values[at] = values.get(at, 0.0) + value
    return values


class HttpPrometheus:
    """Prometheus at a URL: in CI a port-forward to the cluster's Prometheus (http://localhost:9090); for serving
    (8.4) its Service in the cluster, with a short timeout, so a hung Prometheus fails a poll fast."""

    def __init__(self, url: str, timeout: float = TIMEOUT) -> None:
        self._url = url.rstrip("/")
        self._timeout = timeout

    def range(self, query: str, start: int, end: int, step: int) -> dict[int, float]:
        # POST, form-encoded: the long queries stay out of the URL (and out of any proxy's log)
        form = urllib.parse.urlencode({"query": query, "start": start, "end": end, "step": step}).encode()
        request = urllib.request.Request(f"{self._url}/api/v1/query_range", data=form, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as answer:  # noqa: S310 (our own Prometheus URL)
                return parse_matrix(json.load(answer))
        except urllib.error.HTTPError as e:  # Prometheus says why in a JSON body (400 for bad PromQL)
            try:
                return parse_matrix(json.load(e))
            except (ValueError, KeyError):
                raise PrometheusError(f"HTTP {e.code} for {query}") from e
        except (OSError, ValueError, KeyError) as e:  # unreachable, or an answer that isn't Prometheus' JSON
            raise PrometheusError(f"{type(e).__name__}: {e}") from e
