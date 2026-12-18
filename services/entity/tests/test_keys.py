"""The resolver's key by label and the shared word forms against the table of examples in 03 §3.2 (PL-113), read from
the specification: the agreement between the resolver and its readers. No database."""

import re
from pathlib import Path

from ig_common.forms import canon, words
from ig_entity import resolve

EXAMPLES = Path(__file__).parents[3] / "docs/ssd/services/03-entity-ssd.md"


def test_the_examples_of_03_3_2_hold_for_the_key_by_label_and_the_word_forms() -> None:
    table = EXAMPLES.read_text(encoding="utf-8").split("| Surface (label) |", 1)[1].split("\n\n", 1)[0]
    examples = [[cell.strip() for cell in line.strip("|").split("|")] for line in table.splitlines()[2:]]
    assert len(examples) == 14
    for surface_label, *columns in examples:
        match = re.fullmatch(r"(.+) \((.+)\)", surface_label)
        assert match, surface_label
        surface, label = match.groups()
        key = resolve.key(surface, label)
        assert [canon(surface), key, words(key), words(surface)] == columns, surface
