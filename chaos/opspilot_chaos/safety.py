"""The runner's own fence (ADR 0018 §2), a second one behind Chaos Mesh's: a scenario may only touch opspilot-apps.

An allowlist, not a list of forbidden namespaces: a namespace added later (opspilot-agent, argocd, ...) is protected
without anyone remembering to add it here. Part A §9: chaos never targets kube-system, argocd, opspilot-obs,
opspilot-data or the agent itself.
"""

from __future__ import annotations

from typing import Any

from opspilot_chaos.scenario import Scenario

ALLOWED_NAMESPACES = frozenset({"opspilot-apps"})
APPS_NAMESPACE = "opspilot-apps"  # where set_env and scale act: fixed in the code, a scenario can't change it
CHAOS_NAMESPACE = "chaos-mesh"  # where Chaos Mesh experiment objects are created


class NotAllowed(ValueError):
    """The scenario would touch something outside the fence. Nothing has been changed."""


def check(scenario: Scenario) -> None:
    """Raises NotAllowed unless every Chaos Mesh selector in the scenario names only allowed namespaces."""
    for number, action in enumerate(scenario.inject, start=1):
        if action.chaos_mesh is None:
            continue  # set_env and scale always act in APPS_NAMESPACE
        selectors = list(_selectors(action.chaos_mesh.spec))
        if not selectors:
            raise NotAllowed(f"{scenario.id} action {number}: a {action.chaos_mesh.kind} without a selector")
        for selector in selectors:
            namespaces = selector.get("namespaces")
            # Without namespaces Chaos Mesh would pick the experiment's own namespace: always say it explicitly
            if not namespaces:
                raise NotAllowed(f"{scenario.id} action {number}: a selector without namespaces")
            outside = sorted(set(namespaces) - ALLOWED_NAMESPACES)
            if outside:
                raise NotAllowed(f"{scenario.id} action {number}: may not touch {', '.join(outside)}")


def _selectors(value: Any):
    """Every `selector` mapping anywhere in a Chaos Mesh spec (NetworkChaos has one more, under `target`)."""
    if isinstance(value, dict):
        for key, inner in value.items():
            if key == "selector" and isinstance(inner, dict):
                yield inner
            yield from _selectors(inner)
    elif isinstance(value, list):
        for item in value:
            yield from _selectors(item)
