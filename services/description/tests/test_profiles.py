"""The description service's default profile set: the passport and summary profiles of 06 §3.1 and §3.2 (PL-73), the
stop-word lists aside, which are data: one list per language, each word as the shared word function finds it before
its lemma."""

import json
from pathlib import Path

from ig_common.forms import plain
from ig_common.profiles import profile_set

SPEC = Path(__file__).resolve().parents[3] / "docs" / "ssd" / "services" / "06-description-reconciliation-ssd.md"


def block(after: str) -> object:
    return json.loads(SPEC.read_text(encoding="utf-8").split(f"{after}\n\n```json\n")[1].split("```")[0])


def test_the_default_profiles_are_those_of_the_specification() -> None:
    [passport, summary, sourced] = profile_set("ig_description")
    stop_words = passport["config"]["terms"].pop("stop_words")
    assert passport == {"kind": "passport", "name": "default", "config": block("The default passport profile:")}
    assert summary == {"kind": "summary", "name": "default", "config": block("The default summary profile:")}
    assert sourced == {"kind": "summary", "name": "v3", "config": block("The summary profile of version 3:")}
    assert sorted(stop_words) == passport["config"]["terms"]["no_language"] == ["en", "ru", "uk"]  # their union (PL-57)
    for listed in stop_words.values():
        assert listed and listed == sorted(set(listed))
        assert all(plain(word) == word and " " not in word for word in listed)  # as a chunk's words are compared
