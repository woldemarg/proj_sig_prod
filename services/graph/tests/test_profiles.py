"""The graph service's default profile set (10 §3; 04 §3.1, §3.2): the growth parity profile is the reference run's
engine; the structural `absolute` profile has the prototype's caps."""

import dataclasses
import json
from importlib.resources import files
from pathlib import Path

from ig_graph import engine

FIXTURE = Path(__file__).resolve().parents[3] / "fixtures" / "reference"
PROFILES = json.loads(files("ig_graph").joinpath("profiles.json").read_text(encoding="utf-8"))


def test_the_growth_parity_profile_is_the_reference_engine_with_the_exact_modes() -> None:
    profile = PROFILES[0]
    config = dict(profile["config"])
    modes = {key: config.pop(key) for key in ("neighbor_search", "threshold_estimate", "weight_refresh_epsilon")}
    assert (profile["kind"], profile["name"]) == ("growth", "parity")
    assert modes == {"neighbor_search": "exact", "threshold_estimate": "exact", "weight_refresh_epsilon": 0}
    assert (
        config == json.loads((FIXTURE / "fixture.json").read_text(encoding="utf-8"))["engine"]
    )  # no consolidation key: it is off
    assert set(config) == {field.name for field in dataclasses.fields(engine.EngineConfig)}


def test_the_structural_absolute_profile_has_the_prototype_s_caps() -> None:
    [growth, absolute] = PROFILES
    caps = json.loads((FIXTURE / "entities.json").read_text(encoding="utf-8"))["caps"]
    assert (growth["kind"], absolute["kind"], absolute["name"]) == ("growth", "structural", "absolute")
    assert absolute["config"] == {"mode": "absolute"} | caps
