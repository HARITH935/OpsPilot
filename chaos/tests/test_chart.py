"""The Chaos API may change exactly what the public scenarios change (12.7, ADR 0040): its chart against the files."""

from __future__ import annotations

from pathlib import Path

import yaml

from opspilot_chaos import safety, scenario

CHART = Path(__file__).resolve().parents[2] / "deploy/helm/chaos-api/values.yaml"


def test_the_role_names_what_the_public_scenarios_change_and_no_more() -> None:
    values = yaml.safe_load(CHART.read_text())
    actions = [a for s in scenario.load_all().values() if s.public for a in s.inject]
    assert values["target"]["deployments"] == sorted({a.set_env.deployment for a in actions if a.set_env})
    kinds = {scenario.CHAOS_KINDS[a.chaos_mesh.kind] for a in actions if a.chaos_mesh}
    assert set(values["experiments"]["kinds"]) == kinds
    assert values["target"]["namespace"] == safety.APPS_NAMESPACE
    assert values["experiments"]["namespace"] == safety.CHAOS_NAMESPACE
    assert not [a for a in actions if a.scale]  # the Role has no right to scale: a public scenario can't ask for it
