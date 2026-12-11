"""The graph service's default profile sets (10 §3; 04 §3.1, §3.2): the growth parity profile is the reference run's
engine; the structural `absolute` profile has the prototype's caps; the live set's `qwen3` growth profile is the parity
profile at the factor its sweep chose."""

import dataclasses
import json
from importlib.resources import files
from pathlib import Path

from ig_graph import engine

FIXTURE = Path(__file__).resolve().parents[3] / "fixtures" / "reference"
PROFILES = json.loads(files("ig_graph").joinpath("profiles.json").read_text(encoding="utf-8"))
LIVE = json.loads(files("ig_graph").joinpath("live.json").read_text(encoding="utf-8"))
COSINE = (  # the growth profile's values on the cosine scale, which the sweep's factor scales
    "min_assign_threshold",
    "max_assign_threshold",
    "soft_merge_low",
    "min_activation_alignment",
    "related_to_min_weight",
)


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


def test_the_qwen3_growth_profile_is_the_parity_profile_at_the_sweep_s_factor() -> None:  # 04 §3; stage 9's report
    [qwen3] = LIVE
    parity = PROFILES[0]["config"]
    assert (qwen3["kind"], qwen3["name"]) == ("growth", "qwen3")
    assert qwen3["config"] == parity | {name: round(1 - 0.9 * (1 - parity[name]), 6) for name in COSINE}
