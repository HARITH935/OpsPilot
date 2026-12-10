"""The export: Prometheus' answers → a table → a CSV.gz, against a stand-in Prometheus (no cluster needed)."""

import gzip
import json
import threading
import urllib.parse
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

from opspilot_detector.export import Table, collect, pieces
from opspilot_detector.features import Feature, Features
from opspilot_detector.prometheus import HttpPrometheus, PrometheusError, parse_matrix

START = 1_765_360_800  # 2026-12-10 10:00:00 UTC, on the 15 s grid


class FakePrometheus:
    """Answers each query from a table of {time: value}; records every call."""

    def __init__(self, answers: dict[str, dict[int, float]]) -> None:
        self.answers = answers
        self.calls: list[tuple[str, int, int, int]] = []

    def range(self, query: str, start: int, end: int, step: int) -> dict[int, float]:
        self.calls.append((query, start, end, step))
        return {t: v for t, v in self.answers.get(query, {}).items() if start <= t <= end}


FEATURES = Features(15, (Feature("a", "rate", "q1"), Feature("a", "lag", "q2"), Feature("b", "heap", "q3")))


def test_a_row_every_step_and_an_empty_cell_where_there_was_no_data() -> None:
    prometheus = FakePrometheus({"q1": {START: 1.5, START + 30: 2.0}, "q2": {START + 15: 0.0}})
    table = collect(prometheus, FEATURES, START, START + 30)
    assert table.times == [START, START + 15, START + 30]
    assert table.columns == {"a.rate": [1.5, None, 2.0], "a.lag": [None, 0.0, None], "b.heap": [None, None, None]}
    assert table.empty_columns() == ["b.heap"]  # a query that never had data: the export reports it
    assert table.filled("a.rate") == pytest.approx(2 / 3)


def test_the_start_snaps_to_the_15_s_grid() -> None:
    prometheus = FakePrometheus({})
    table = collect(prometheus, FEATURES, START + 7, START + 30)
    assert table.times[0] == START  # 10:00:07 → 10:00:00: rows of different runs line up
    assert prometheus.calls[0][1:] == (START, START + 30, 15)


def test_a_long_range_is_asked_for_in_pieces_without_gap_or_overlap() -> None:
    assert pieces(0, 150, 15, max_points=4) == [(0, 45), (60, 105), (120, 150)]
    assert pieces(0, 0, 15) == [(0, 0)]
    # 2 days at 15 s = 11,521 points: more than Prometheus answers in one go (11,000)
    prometheus = FakePrometheus({"q1": {START + 15 * n: float(n) for n in range(11_521)}})
    table = collect(prometheus, Features(15, (Feature("a", "rate", "q1"),)), START, START + 15 * 11_520)
    assert len(prometheus.calls) == 2
    assert table.columns["a.rate"] == [float(n) for n in range(11_521)]  # every moment once


def test_the_csv_has_a_header_and_six_significant_digits(tmp_path: Path) -> None:
    table = Table([START, START + 15], {"a.rate": [1.23456789, None], "b.heap": [123456789.0, 0.0]})
    path = tmp_path / "out" / "day.csv.gz"
    table.write_csv_gz(path)
    lines = gzip.decompress(path.read_bytes()).decode().splitlines()
    assert lines == ["time,a.rate,b.heap", f"{START},1.23457,1.23457e+08", f"{START + 15},,0"]


def test_the_same_numbers_give_the_same_bytes(tmp_path: Path) -> None:
    # a committed dataset only changes in Git when its numbers do (no time stamp inside the gzip)
    table = Table([START], {"a.rate": [1.0]})
    table.write_csv_gz(tmp_path / "one.csv.gz")
    table.write_csv_gz(tmp_path / "two.csv.gz")
    raw = (tmp_path / "one.csv.gz").read_bytes()
    assert raw == (tmp_path / "two.csv.gz").read_bytes()
    # and not by luck (two writes within the same second): the gzip header holds no time and no file name
    assert raw[4:8] == b"\x00\x00\x00\x00"  # MTIME
    assert raw[3] & 0x08 == 0  # the FNAME flag


def matrix(*series: list[tuple[float, str]]) -> dict[str, Any]:
    return {"status": "success", "data": {"resultType": "matrix", "result": [{"values": s} for s in series]}}


def test_several_series_are_added_up_and_nan_is_no_data() -> None:
    body = matrix([(START, "1"), (START + 15, "NaN")], [(START, "2.5")])
    assert parse_matrix(body) == {START: 3.5}


def test_an_error_answer_raises_instead_of_looking_like_no_data() -> None:
    with pytest.raises(PrometheusError, match="bad_data: parse error"):
        parse_matrix({"status": "error", "errorType": "bad_data", "error": "parse error"})


class _Prometheus(BaseHTTPRequestHandler):
    """A stand-in Prometheus on a free local port: remembers the form it got, answers with a fixed body."""

    received: dict[str, list[str]] = {}
    status = 200
    body: dict[str, Any] = {}

    def do_POST(self) -> None:  # noqa: N802 (the name http.server calls)
        length = int(self.headers["Content-Length"])
        type(self).received = urllib.parse.parse_qs(self.rfile.read(length).decode())
        self.send_response(self.status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(self.body).encode())

    def log_message(self, *args: object) -> None:  # keep the test output quiet
        pass


@pytest.fixture
def server() -> Iterator[str]:
    httpd = HTTPServer(("127.0.0.1", 0), _Prometheus)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


def test_the_http_client_posts_the_query_and_reads_the_matrix(server: str) -> None:
    _Prometheus.status, _Prometheus.body = 200, matrix([(START, "4")])
    assert HttpPrometheus(server).range('sum(x{job="a"})', START, START + 60, 15) == {START: 4.0}
    assert _Prometheus.received == {
        "query": ['sum(x{job="a"})'],
        "start": [str(START)],
        "end": [str(START + 60)],
        "step": ["15"],
    }


def test_a_bad_query_raises_with_prometheus_own_reason(server: str) -> None:
    _Prometheus.status = 400
    _Prometheus.body = {"status": "error", "errorType": "bad_data", "error": 'unknown function "sumx"'}
    with pytest.raises(PrometheusError, match='unknown function "sumx"'):
        HttpPrometheus(server).range("sumx(x)", START, START + 60, 15)


def test_prometheus_unreachable_raises() -> None:
    with pytest.raises(PrometheusError):
        HttpPrometheus("http://127.0.0.1:9").range("x", START, START + 60, 15)
