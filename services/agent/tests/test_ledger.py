"""What a text may cite (docs/agent/04 §7.5; plan A5.6): what a mark is, when it holds, and what is left of a text."""

import uuid

import pytest
from ig_agent.ledger import Ledger
from ig_agent.transcript import StepRef

A, B, C = (f"document:{uuid.UUID(int=n)}" for n in (10, 11, 12))
LEDGER = Ledger(
    [
        StepRef(ref="chunk:4", read=False, title="Of A", document=A),
        StepRef(ref="chunk:3", read=True, title="Of A", document=A),
        StepRef(ref="chunk:4", read=True, title="Of A", document=A),
        StepRef(ref="chunk:5", read=False, title="Of B", document=B),
        StepRef(ref="entity:7", read=False, title=None, document=None),
        StepRef(ref="community:2", read=False, title="Topic", document=None),
        StepRef(ref="concept:9", read=True, title="Told of", document=None),
    ]
)


def test_a_mark_is_numbered_as_it_comes_first_with_what_a_reader_opens() -> None:
    text = f"One [entity:7]. Two [chunk:4, chunk:3], again [chunk:4]. Three [{A}], four [community:2][concept:9]."
    found = LEDGER.checked(text)
    assert (found.text, found.failed) == (text, [])
    assert [tuple(one.model_dump().values()) for one in found.citations] == [
        (1, "entity:7", None, None, None),
        (2, "chunk:4", "Of A", A, 4),
        (3, "chunk:3", "Of A", A, 3),
        (4, A, "Of A", A, 3),  # the first of its chunks that was read
        (5, "community:2", "Topic", None, None),
        (6, "concept:9", "Told of", None, None),
    ]


@pytest.mark.parametrize(
    ("mark", "name", "why"),
    [
        ("[chunk:5]", "chunk:5", "not read"),  # listed alone
        ("[chunk:999]", "chunk:999", "not read"),
        (f"[{B}]", B, "not read"),  # a chunk of it was listed
        (f"[{C}]", C, "not read"),
        ("[entity:8]", "entity:8", "given by no tool"),
        ("[concept:2]", "concept:2", "given by no tool"),
        ("[3]", "[3]", "no reference"),
        ("[1, 2]", "[1, 2]", "no reference"),
        ("[^c1203]", "[^c1203]", "no reference"),
        ("[see chunk:3]", "[see chunk:3]", "no reference"),
        ("[chunk:3; chunk:4]", "[chunk:3; chunk:4]", "no reference"),
        ("[chunk 3]", "[chunk 3]", "no reference"),
        ("[Chunk: 3]", "[Chunk: 3]", "no reference"),
        ("[document:88]", "[document:88]", "no reference"),
        ("[chunk:3, 4]", "[chunk:3, 4]", "no reference"),
    ],
)
def test_a_mark_that_names_nothing_read_or_no_reference_alone_fails_and_is_taken_out(
    mark: str, name: str, why: str
) -> None:
    found = LEDGER.checked(f"A statement {mark}. Another [chunk:3].")
    assert found.failed == [(name, why)] and found.text == "A statement. Another [chunk:3]."
    assert [one.ref for one in found.citations] == ["chunk:3"]


def test_of_a_bracket_with_several_references_those_that_hold_stay() -> None:
    found = LEDGER.checked("A statement [chunk:5, chunk:3,entity:8, chunk:4].")
    assert found.text == "A statement [chunk:3, chunk:4]." and [one.n for one in found.citations] == [1, 2]
    assert found.failed == [("chunk:5", "not read"), ("entity:8", "given by no tool")]


@pytest.mark.parametrize(
    "text",
    [
        "The [page](https://a.b/c) and [1](https://a.b/c)",
        "In [2019] and [1998, 2004]",
        "A word [sic], a [document] of [the community]",
        "- [x] done\n- [ ] not",
        "[[findings/x-table.md]]",
        "chunk:5 without a bracket, and [chunk:\n5]",
    ],
)
def test_any_other_bracket_is_text(text: str) -> None:
    found = LEDGER.checked(text)
    assert (found.text, found.citations, found.failed) == (text, [], [])
