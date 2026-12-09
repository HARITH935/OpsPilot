"""The order list is off in the usual mix, and a chaos scenario can turn it on (ADR 0020).

locustfile.py reads its two settings when it is loaded, so each test loads a fresh copy with its own environment.
"""

import importlib
import sys
from types import ModuleType

import pytest


def load_locustfile(monkeypatch: pytest.MonkeyPatch, **env: str) -> ModuleType:
    monkeypatch.delenv("LOADGEN_ORDER_LIST_WEIGHT", raising=False)
    monkeypatch.delenv("LOADGEN_ORDER_LIST_STATUS", raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    sys.modules.pop("locustfile", None)  # forget the copy an earlier test loaded
    return importlib.import_module("locustfile")


def task_names(module: ModuleType) -> list[str]:
    # Locust picks a shopper's next task at random from this list; a task with weight 3 is in it 3 times
    return [task.__name__ for task in module.AnonymousShopper.tasks]


def test_the_usual_mix_has_no_order_list(monkeypatch: pytest.MonkeyPatch) -> None:
    tasks = task_names(load_locustfile(monkeypatch))
    assert "list_orders" not in tasks
    assert len(tasks) == 13  # browse 5, view a product 5, order 1, check an order 2: unchanged


def test_a_scenario_turns_it_on(monkeypatch: pytest.MonkeyPatch) -> None:
    module = load_locustfile(monkeypatch, LOADGEN_ORDER_LIST_WEIGHT="30", LOADGEN_ORDER_LIST_STATUS="CONFIRMED")
    assert task_names(module).count("list_orders") == 30
    assert module.ORDER_LIST_STATUS == "CONFIRMED"
