"""features.yaml: the real file loads and says what ADR 0021 promised; a broken one stops the load."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from opspilot_detector import features
from opspilot_detector.features import load

SERVICES = ["api-gateway", "order-service", "inventory-service", "payment-service"]


@pytest.fixture(scope="module")
def real() -> features.Features:
    return load()


def test_the_real_file_has_the_four_services_with_about_a_dozen_features_each(real: features.Features) -> None:
    assert real.services == SERVICES
    assert real.step_seconds == 15
    counts = {s: sum(f.service == s for f in real.items) for s in SERVICES}
    assert counts == {"api-gateway": 14, "order-service": 17, "inventory-service": 16, "payment-service": 13}
    assert len(set(real.columns)) == len(real.columns) == 60  # every column name is unique


def test_every_query_is_about_its_own_service_and_whole(real: features.Features) -> None:
    for f in real.items:
        assert features.PLACEHOLDER not in f.query, f.column
        assert f'"{f.service}"' in f.query, f"{f.column} doesn't name its service"  # job=, container=, ...
        assert f.query.count("(") == f.query.count(")"), f.column
        assert f.query.count("{") == f.query.count("}"), f.column
        assert "  " not in f.query  # folded onto one line
        # one series for the service: every query adds up (or takes a quantile over) all its pods
        assert f.query.startswith(("sum(", "(sum(", "histogram_quantile(")), f.column


def test_payment_service_has_no_http_features(real: features.Features) -> None:
    # nobody calls its API; its work arrives through Kafka, so latency and error share would always be empty
    payment = [f for f in real.items if f.service == "payment-service"]
    assert not any("http_server_requests" in f.query for f in payment)


def test_the_signals_of_the_scenarios_are_in_it(real: features.Features) -> None:
    # not a guarantee of detection, but a scenario whose own signal isn't even read would be a gap in the plan
    for column in [
        "payment-service.restarts",  # C01
        "inventory-service.heap_bytes",  # C02
        "order-service.order_list_p95_s",  # C03
        "order-service.error_share_5xx",  # C05
        "order-service.db_wait_s",  # C06
        "inventory-service.consumer_lag",  # C07
        "inventory-service.cpu_cores",  # C08
        "inventory-service.cache_errors_per_s",  # C09
        "api-gateway.error_share_4xx",  # C10
        "order-service.pods_ready",  # C11
        "order-service.orders_cancelled_per_min",  # C12
    ]:
        assert column in real.columns


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "features.yaml"
    path.write_text(text, encoding="utf-8")
    return path


GOOD = """
step_seconds: 15
templates:
  rate: sum(rate(x_total{job="{service}"}[1m]))
services:
  a:
    templates: [rate]
    own:
      special: sum(y{job="a"})
  b:
    templates: [rate]
"""


def test_templates_are_filled_in_per_service_in_the_files_order(tmp_path: Path) -> None:
    loaded = load(write(tmp_path, GOOD))
    assert loaded.columns == ["a.rate", "a.special", "b.rate"]
    assert loaded.items[2].query == 'sum(rate(x_total{job="b"}[1m]))'


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("templates: [rate]\n    own", "templates: [rat]\n    own"), "no template called 'rat'"),
        (("special: sum", "rate: sum"), "defined twice"),
        (('sum(y{job="a"})', 'sum(y{job="{service}"})'), "names its service itself"),
    ],
)
def test_a_mistake_in_the_file_stops_the_load(tmp_path: Path, change: tuple[str, str], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        load(write(tmp_path, GOOD.replace(*change)))


def test_a_misspelt_key_or_a_bad_step_stops_the_load(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        load(write(tmp_path, GOOD.replace("    own:", "    owns:")))
    with pytest.raises(ValidationError):
        load(write(tmp_path, GOOD.replace("step_seconds: 15", "step_seconds: 0")))


def test_zero_when_empty_marks_the_feature_in_every_service_that_has_it(tmp_path: Path) -> None:
    loaded = load(write(tmp_path, GOOD.replace("step_seconds: 15", "step_seconds: 15\nzero_when_empty: [rate]")))
    assert loaded.zero_when_empty == {"a.rate", "b.rate"}
    assert [f.zero_when_empty for f in loaded.items] == [True, False, True]
    assert load(write(tmp_path, GOOD)).zero_when_empty == set()  # none unless listed


def test_zero_when_empty_must_name_a_real_feature(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="zero_when_empty names 'rat'"):
        load(write(tmp_path, GOOD.replace("step_seconds: 15", "step_seconds: 15\nzero_when_empty: [rate, rat]")))


def test_the_real_file_reads_empty_latencies_as_zero_but_not_the_cache_hit_share(real: features.Features) -> None:
    assert {"order-service.order_list_p95_s", "order-service.saga_p95_s", "api-gateway.latency_p95_s"} <= (
        real.zero_when_empty
    )
    assert "inventory-service.cache_hit_share" not in real.zero_when_empty  # 0 would say "every lookup missed"
    assert "order-service.heap_bytes" not in real.zero_when_empty  # no heap = a real gap
