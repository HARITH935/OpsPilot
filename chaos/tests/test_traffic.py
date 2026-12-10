"""LocustTraffic with a stand-in command: stop() must end the whole process group, not only its first process.
(`uv run locust` is two processes; if only uv ended, Locust would keep shopping into the next scenario.)"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from opspilot_chaos.scenario import Load
from opspilot_chaos.traffic import LocustTraffic


class StandIn(LocustTraffic):
    """A parent that starts a child and ignores SIGTERM itself, like a wrapper that doesn't pass the signal on."""

    def __init__(self, pid_file: Path) -> None:
        super().__init__(Path.cwd(), "http://unused", log=subprocess.DEVNULL)  # type: ignore[arg-type]
        self.pid_file = pid_file
        self.stop_wait = 1

    def command(self, users: int) -> list[str]:
        script = (
            "import signal, subprocess, sys, time\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'])\n"
            f"open({str(self.pid_file)!r}, 'w').write(str(child.pid))\n"
            "time.sleep(300)\n"
        )
        return [sys.executable, "-c", script]


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # ending ("E" on macOS) or a zombie (ended, not yet collected by its parent) counts as gone
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and state[0] not in "ZE"


def test_stop_ends_the_parent_and_its_child(tmp_path: Path) -> None:
    traffic = StandIn(tmp_path / "child.pid")
    traffic.start(Load(users=5))
    for _ in range(100):  # the child's pid, once the stand-in has started it
        if (tmp_path / "child.pid").exists() and (tmp_path / "child.pid").read_text():
            break
        time.sleep(0.05)
    child = int((tmp_path / "child.pid").read_text())
    assert alive(child)

    started = time.monotonic()
    traffic.stop()

    assert time.monotonic() - started < 10  # SIGTERM ignored → SIGKILL after the wait, not hung forever
    for _ in range(100):  # up to 5 s for the system to finish it off
        if not alive(child):
            break
        time.sleep(0.05)
    assert not alive(child)


def test_no_shoppers_starts_nothing() -> None:
    traffic = LocustTraffic(Path.cwd(), "http://unused")
    traffic.start(Load(users=0))
    traffic.stop()  # nothing to stop: no error


def test_locust_gets_the_scenarios_order_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_USERS_PASSWORD", "secret")
    env = LocustTraffic.environment(Load(users=40, order_lists=30, order_list_status="CONFIRMED"))
    assert env["LOADGEN_ORDER_LIST_WEIGHT"] == "30"
    assert env["LOADGEN_ORDER_LIST_STATUS"] == "CONFIRMED"
    assert env["DEMO_USERS_PASSWORD"] == "secret"  # the rest of the environment is passed on


def test_the_usual_mix_has_no_order_list() -> None:
    assert LocustTraffic.environment(Load())["LOADGEN_ORDER_LIST_WEIGHT"] == "0"
