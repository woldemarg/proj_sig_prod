"""What a text may cite (docs/agent/04 §7.5; plan A5.6): what a mark is, when it holds, and what is left of a text."""

import time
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
        ("[3]", "3", "no reference"),
        ("[12034]", "12034", "no reference"),  # a chunk's number without its kind
        ("[4066]", "4066", "no reference"),
        ("[^c1203]", "^c1203", "no reference"),
        ("[see chunk:3]", "see chunk:3", "no reference"),
        ("[chunk:3; chunk:4]", "chunk:3; chunk:4", "no reference"),
        ("[chunk 3]", "chunk 3", "no reference"),
        ("[Chunk: 3]", "Chunk: 3", "no reference"),
        ("[document:88]", "document:88", "no reference"),
        ("[chunk:999 [chunk:3]]", "chunk:999 [chunk:3]", "no reference"),
        ("[chunk:999 [sic [sic]]]", "chunk:999 [sic [sic]]", "no reference"),
        ("[chunk:999](https://a.b/c)", "chunk:999", "not read"),
        ("[ chunk:\n5]", "chunk:\n5", "no reference"),
    ],
)
def test_a_mark_that_names_nothing_read_or_no_reference_alone_fails_and_is_taken_out(
    mark: str, name: str, why: str
) -> None:
    found = LEDGER.checked(f"A statement {mark}. Another [chunk:3].")
    link = mark.partition("(")[1:]
    assert found.failed == [(name, why)] and found.text == f"A statement{''.join(link)}. Another [chunk:3]."
    assert [one.ref for one in found.citations] == ["chunk:3"]


def test_of_a_bracket_with_several_references_those_that_hold_stay() -> None:
    found = LEDGER.checked("A statement [chunk:5, chunk:3,entity:8, chunk:4].")
    assert found.text == "A statement [chunk:3, chunk:4]." and [one.n for one in found.citations] == [1, 2]
    assert found.failed == [("chunk:5", "not read"), ("entity:8", "given by no tool")]
    found = LEDGER.checked("A statement [chunk:3, 4]. Another [1, 2]. A third [chunk:998,\nchunk:4,].")
    assert found.text == "A statement [chunk:3]. Another. A third [chunk:4]."
    assert found.failed == [(n, "no reference") for n in "412"] + [("chunk:998", "not read")]


def test_what_a_mark_leaves_is_no_mark_that_nobody_checked() -> None:
    found = LEDGER.checked(
        "A [chunk:999 [chunk:5]]. B [a word [chunk:3], and [chunk:5]]. C [[chunk:3]]. D [open [chunk:5]."
    )
    assert found.text == "A. B [a word [chunk:3], and]. C [[chunk:3]]. D [open."
    assert LEDGER.checked(found.text).failed == []


def test_a_footnote_that_a_text_defines_goes_with_its_line() -> None:
    found = LEDGER.checked("Fact.[^1]\n\n[^1]: chunk:5, on A\nThe rest: [chunk:3]: and more.")
    assert found.text == "Fact.\n\n\nThe rest: [chunk:3]: and more."
    assert [name for name, _ in found.failed] == ["^1"] * 2


def test_a_text_is_checked_in_time_that_grows_with_its_length() -> None:
    began = time.perf_counter()
    for text in (" " * 200_000, "[" * 200_000, "[1 " * 60_000 + "]" * 60_000, "[a[b]" * 40_000, "[chunk " * 30_000):
        LEDGER.checked(text)
    assert time.perf_counter() - began < 10


@pytest.mark.parametrize(
    "text",
    [
        "The [page](https://a.b/c), [1](https://a.b/c) and [Document 12](https://a.b/c)",
        "In [2019] and [1998, 2004]",
        "A word [sic], a [document] of [the community]",
        "- [x] done\n- [ ] not",
        "[[findings/x-table.md]] and [[nodes/community-7.md]]",
        "chunk:5 without a bracket, and [chunk:\n\n5] over two paragraphs",
    ],
)
def test_any_other_bracket_is_text(text: str) -> None:
    found = LEDGER.checked(text)
    assert (found.text, found.citations, found.failed) == (text, [], [])
