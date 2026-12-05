"""The ingestion service's parity profiles (02 §7.6): the embedding profile names a route the gateway accepts."""

import json
import re
from importlib.resources import files
from pathlib import Path

import yaml

CONTRACT = Path(__file__).resolve().parents[3] / "docs" / "ssd" / "contracts" / "llm-gateway.openapi.yaml"


def test_the_parity_embedding_profile_names_a_route_key_of_the_gateways_contract() -> None:
    profiles = json.loads(files("ig_ingestion").joinpath("profiles.json").read_text(encoding="utf-8"))
    [route] = [profile["config"]["route"] for profile in profiles if profile["kind"] == "embedding"]
    pattern = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))["components"]["schemas"]["RouteKey"]["pattern"]
    assert re.fullmatch(pattern, route)
