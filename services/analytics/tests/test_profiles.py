"""The analytics service's default profile set: the `demo` profile is the JSON of 05 §3.1 (PL-54), uncalibrated."""

import json
from pathlib import Path

from ig_common.profiles import profile_set

SPEC = Path(__file__).resolve().parents[3] / "docs" / "ssd" / "services" / "05-analytics-ssd.md"


def test_the_demo_profile_is_the_one_of_the_specification() -> None:
    block = SPEC.read_text(encoding="utf-8").split("The demo profile:\n\n```json\n")[1].split("```")[0]
    assert profile_set("ig_analytics") == [{"kind": "analytics", "name": "demo", "config": json.loads(block)}]
