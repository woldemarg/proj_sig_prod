"""The graph service's default profile set (10 §3; 04 §3.1): the growth parity profile is the reference run's engine."""

import dataclasses
import json
from importlib.resources import files
from pathlib import Path

from ig_graph import engine

FIXTURE = Path(__file__).resolve().parents[3] / "fixtures" / "reference" / "fixture.json"


def test_the_growth_parity_profile_is_the_reference_engine_with_the_exact_modes() -> None:
    [profile] = json.loads(files("ig_graph").joinpath("profiles.json").read_text(encoding="utf-8"))
    config = dict(profile["config"])
    modes = {key: config.pop(key) for key in ("neighbor_search", "threshold_estimate", "weight_refresh_epsilon")}
    assert (profile["kind"], profile["name"]) == ("growth", "parity")
    assert modes == {"neighbor_search": "exact", "threshold_estimate": "exact", "weight_refresh_epsilon": 0}
    assert config == json.loads(FIXTURE.read_text(encoding="utf-8"))["engine"]  # no consolidation key: it is off
    assert set(config) == {field.name for field in dataclasses.fields(engine.EngineConfig)}
