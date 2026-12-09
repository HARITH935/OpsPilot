"""Shop traffic while a scenario runs: the Locust shoppers of loadgen/, started for one scenario and stopped after it.

Per scenario, not one long run: the shop only has ~3,450 items in stock, and an hour of steady orders would sell
out, so every later order would be cancelled for that reason and blur the signals. Locust's own pass / fail is
ignored here: during chaos, errors are expected.
"""

from __future__ import annotations

import os
import signal
import subprocess
from pathlib import Path
from typing import IO, Protocol

from opspilot_chaos.scenario import Load


class Traffic(Protocol):
    def start(self, load: Load) -> None: ...

    def stop(self) -> None: ...


class LocustTraffic:
    def __init__(self, loadgen_dir: Path, host: str, log: IO[str] | None = None) -> None:
        self._dir = loadgen_dir
        self._host = host
        self._log = log
        self._process: subprocess.Popen[bytes] | None = None
        self.stop_wait = 30.0  # seconds Locust gets to stop by itself before it is killed

    def command(self, users: int) -> list[str]:
        # 60 min is only a ceiling: stop() ends it when the scenario is over
        command = ["uv", "run", "locust", "--headless", "-u", str(users), "-r", str(users), "-t", "60m"]
        return command + ["--host", self._host, "--only-summary"]

    @staticmethod
    def environment(load: Load) -> dict[str, str]:
        # This environment (logged-in shoppers need DEMO_USERS_PASSWORD, loadgen/README.md), plus the scenario's
        # order list, which loadgen/locustfile.py reads at its start
        return os.environ | {
            "LOADGEN_ORDER_LIST_WEIGHT": str(load.order_lists),
            "LOADGEN_ORDER_LIST_STATUS": load.order_list_status,
        }

    def start(self, load: Load) -> None:
        if load.users == 0 or self._process is not None:
            return
        # Its own process group (start_new_session): `uv run` starts Locust as a child, and stop() must end both.
        self._process = subprocess.Popen(  # noqa: S603 (a fixed command, no shell)
            self.command(load.users),
            cwd=self._dir,
            env=self.environment(load),
            stdout=self._log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    def stop(self) -> None:
        if self._process is None:
            return
        group = self._process.pid  # a new session's leader: its pid is the group id
        try:
            os.killpg(group, signal.SIGTERM)  # Locust stops its shoppers and prints its summary
            self._process.wait(timeout=self.stop_wait)
        except subprocess.TimeoutExpired:
            os.killpg(group, signal.SIGKILL)
            self._process.wait()
        except ProcessLookupError:
            pass  # already ended by itself
        try:
            os.killpg(group, signal.SIGKILL)  # anything of the group still left (e.g. Locust, if uv ended first)
        except (ProcessLookupError, PermissionError):
            # Nothing left. macOS says "not permitted" instead when the group's only members are already ending
            # (zombies, not yet collected): seen as a flaky test_traffic.py, about 1 run in 10.
            pass
        self._process = None
