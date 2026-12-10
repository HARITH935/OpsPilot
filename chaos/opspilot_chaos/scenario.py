"""A chaos scenario as data (ADR 0018): what to break, how it shows, and what the right answer is.

Each file in chaos/scenarios/ (C01.yaml … C12.yaml) is checked against the `Scenario` model below, so a typo in a
scenario fails in CI (`pytest`) instead of halfway through a run on the cluster.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

SCENARIO_DIR = Path(__file__).resolve().parent.parent / "scenarios"

# The kinds of root cause in the catalogue (Part B §B6), so the evals can compare the agent's answer with them
Category = Literal[
    "config_error",
    "code_bug",
    "missing_index",
    "network_latency",
    "faulty_release",
    "misconfigured_pool",
    "slow_consumer",
    "resource_saturation",
    "dependency_down",
    "transient",
    "external_dependency",
]
# The remediation actions the agent can propose (Part B §B5.1, RemediationPlan.action)
Remediation = Literal[
    "ROLLBACK_DEPLOYMENT", "RESTART_POD", "SCALE_DEPLOYMENT", "CODE_FIX_PR", "CONFIG_FIX_PR", "NO_ACTION"
]
# Chaos Mesh object kinds we use, and their plural names in the Kubernetes API
CHAOS_KINDS: dict[str, str] = {"PodChaos": "podchaos", "NetworkChaos": "networkchaos", "StressChaos": "stresschaos"}


class _Strict(BaseModel):
    # extra="forbid": an unknown key (a typo like "duraton") is an error, not silently ignored
    model_config = ConfigDict(extra="forbid", frozen=True)


class SetEnv(_Strict):
    """Environment variables set on a Deployment's container. That changes the pod template, so Kubernetes rolls out
    a new revision, exactly like a bad release, and a rollback really undoes it (ADR 0018 §3)."""

    deployment: str
    container: str | None = None  # our chart names the container after the Deployment
    env: dict[str, str] = Field(min_length=1)


class Scale(_Strict):
    """A Deployment or StatefulSet scaled to a number of replicas (C09: Redis to 0)."""

    kind: Literal["Deployment", "StatefulSet"]
    name: str
    replicas: int = Field(ge=0)


class ChaosMesh(_Strict):
    """A Chaos Mesh experiment (PodChaos, NetworkChaos, StressChaos). The runner creates it in the namespace
    chaos-mesh and deletes it on revert, which makes Chaos Mesh undo a delay or a CPU load."""

    kind: Literal["PodChaos", "NetworkChaos", "StressChaos"]
    spec: dict[str, Any]


class Action(_Strict):
    """One step of an injection. Written in YAML as a one-key mapping, e.g. `- set_env: {...}`."""

    set_env: SetEnv | None = None
    scale: Scale | None = None
    chaos_mesh: ChaosMesh | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> Action:
        given = [name for name in ("set_env", "scale", "chaos_mesh") if getattr(self, name) is not None]
        if len(given) != 1:
            raise ValueError(f"an action needs exactly one of set_env, scale, chaos_mesh (got {given or 'none'})")
        return self

    def describe(self) -> str:
        if self.set_env:
            pairs = ", ".join(f"{k}={v}" for k, v in self.set_env.env.items())
            return f"set {pairs} on deployment/{self.set_env.deployment}"
        if self.scale:
            return f"scale {self.scale.kind.lower()}/{self.scale.name} to {self.scale.replicas}"
        assert self.chaos_mesh is not None
        spec = self.chaos_mesh.spec
        # PodChaos / NetworkChaos say what they do in `action`; a StressChaos has none, its `stressors` say it
        what = spec.get("action") or ", ".join(spec.get("stressors") or {}) or "?"
        return f"create a {self.chaos_mesh.kind} ({what})"


class Signal(_Strict):
    """How the fault shows: a PromQL query (the metric of a Grafana panel) whose value must rise above `above`
    within `within` seconds of the injection. Before the injection it must be at or below it, so it proves something."""

    query: str
    above: float
    within: int = Field(default=180, gt=0, le=900)


class Load(_Strict):
    """Shop traffic (Locust, loadgen/) while the scenario runs. Some faults only show under load (C06, C07), and
    some only on a request the usual shoppers never make: the order list (C03, C06; ADR 0020)."""

    users: int = Field(default=5, ge=0, le=60)
    # How often each shopper opens the order list (GET /api/orders?status=…), weighed against the usual mix: browse 5,
    # view a product 5, order 1, check an order 2. 0 = never, as in the usual shop.
    order_lists: int = Field(default=0, ge=0, le=100)
    order_list_status: Literal["PENDING", "CONFIRMED", "CANCELLED"] = "PENDING"
    # Seconds these shoppers shop before the "is it quiet?" check. Without it, a signal that only this load makes
    # (a rate of order-list answers) has no data yet at that check, and its first value comes after the fault is in:
    # a normal value would then count as the fault's. 0 for signals the usual shop already makes.
    warmup: int = Field(default=0, ge=0, le=300)

    def describe(self) -> str:
        text = f"{self.users} shoppers"
        if self.order_lists:
            text += f", order list ({self.order_list_status}) weight {self.order_lists}"
        if self.warmup:
            text += f", {self.warmup} s warm-up"
        return text


class GroundTruth(_Strict):
    """The right answer, for grading the anomaly detector and the agents (Phases 8, 9, 13)."""

    root_service: str
    category: Category
    remediation: list[Remediation] = Field(min_length=1)


class Scenario(_Strict):
    id: str = Field(pattern=r"^C\d{2}$")
    name: str
    description: str
    public: bool  # may the public "Break it yourself" button start it (Part A §9, Phase 12)
    duration: int = Field(gt=0, le=900)  # seconds the fault stays on once its signal showed
    inject: list[Action] = Field(min_length=1)
    revert: Literal["auto"] = "auto"  # the runner undoes exactly what it did
    signal: Signal
    load: Load = Load()
    ground_truth: GroundTruth


def load(path: Path) -> Scenario:
    """One scenario file. Its file name must be its id (C12.yaml holds C12)."""
    scenario = Scenario.model_validate(yaml.safe_load(path.read_text()))
    if path.stem != scenario.id:
        raise ValueError(f"{path.name} holds scenario {scenario.id}; the file must be named {scenario.id}.yaml")
    return scenario


def load_all(directory: Path = SCENARIO_DIR) -> dict[str, Scenario]:
    """Every scenario in the folder, by id, in id order."""
    return {s.id: s for s in sorted((load(p) for p in directory.glob("C*.yaml")), key=lambda s: s.id)}
