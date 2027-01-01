"""What a text may cite (docs/agent/04 §7.5; plan A5.6): what a mark is, when it holds, and what is left of a text."""

import re
import time
import uuid
from collections.abc import Callable

import pytest
from ig_agent.ledger import Ledger, Sources, bracketed, settles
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
    assert [tuple(one.model_dump().values()) for one in LEDGER.citations(text)] == [
        (1, "entity:7", None, None, None),
        (2, "chunk:4", "Of A", A, 4),
        (3, "chunk:3", "Of A", A, 3),
        (4, A, "Of A", A, 3),  # the first of its chunks that was read
        (5, "community:2", "Topic", None, None),
        (6, "concept:9", "Told of", None, None),
    ]


@pytest.mark.parametrize(
    ("has", "read", "opening", "settled"),
    [
        ({"chunk:3": A}, [A], [], True),
        ({"chunk:3": A}, [A, B], [], True),  # half
        ({"chunk:3": A, "chunk:4": A}, [A, B, C], [], False),  # two passages are one document
        ({A: None}, [A, B], [], True),
        ({}, [], [], False),  # it cites nothing
        ({"community:2": None}, [], [], False),  # nor a document
        ({"community:2": None, "chunk:3": A}, [A, B], [], True),  # a node beside one takes nothing from it
        ({"chunk:5": B}, [A], [], False),  # a document that the turn did not read
        ({"chunk:3": A}, [], [A, B, C], True),  # of what it was given to begin with, what it cites
        ({"chunk:3": A}, [B, C], [A], False),
        ({"chunk:3": A}, [A, B, C], [A], False),  # which it read itself too
    ],
)
def test_a_draft_is_the_answer_where_it_cites_half_of_what_was_read(
    has: Sources, read: list[str], opening: list[str], settled: bool
) -> None:
    assert settles(has, read, opening) is settled


def test_a_run_of_chunks_is_each_of_them() -> None:
    found = LEDGER.checked("One [chunk:3-4]. Two [entity:7, chunk:3 – chunk:4].")
    assert (found.text, found.failed) == ("One [chunk:3, chunk:4]. Two [entity:7, chunk:3, chunk:4].", [])
    assert LEDGER.checked("One [chunk:3 - 4].").text == "One [chunk:3, chunk:4]."
    assert bracketed("One (chunk:3-4), or chunk:3–4.") == "One ([chunk:3-4]), or [chunk:3–4]."
    assert LEDGER.checked("One [chunk:3-5].").failed == [("chunk:5", "not read")]  # each is held to the rule
    many = "chunk:1-" + "9" * 5000  # digits that no number is read from
    for odd in ("chunk:4-3", "chunk:3-3", "chunk:3-13", "chunk:3-", "entity:7-8", many):  # ten chunks at the most
        assert LEDGER.checked(f"One [{odd}].").failed == [(odd, "no reference")]
    long = Ledger(StepRef(ref=f"chunk:{n}", read=True, title=None, document=A) for n in range(3, 13))
    assert len(long.checked("One [chunk:3-12].").cited) == 10


def test_a_reference_in_another_spelling_is_the_one_it_names() -> None:
    found = LEDGER.checked(f"One [Chunk: 3]. Two [chunk: 4, Entity:7]. Three [{A.replace('document', 'chunk')}].")
    assert (found.text, found.failed) == (f"One [chunk:3]. Two [chunk:4, entity:7]. Three [{A}].", [])
    text = "Its kind: entity: a thing [see entity: of a kind]."
    assert LEDGER.checked(text).text == text  # a word before a colon names nothing


def test_a_reference_outside_a_mark_is_given_its_brackets_and_a_mark_stays_as_it_is() -> None:
    text = f"Most (community:2, 90 passages) name entity:7. So does {A}; see [chunk:3, chunk:4] and [see chunk:3]."
    assert bracketed(text) == (
        f"Most ([community:2], 90 passages) name [entity:7]. So does [{A}]; see [chunk:3, chunk:4] and [see chunk:3]."
    )
    assert bracketed(bracketed(text)) == bracketed(text)
    assert bracketed("[chunk:3]chunk:4") == "[chunk:3][chunk:4]"
    assert bracketed("Seen in chunk:12-14, chunk:3–chunk:5.") == "Seen in [chunk:12-14], [chunk:3–chunk:5]."
    for after in (" – 14 units were made", " - 5 units", " – 2026-05-01: a change", "\n- 3 units in the first part"):
        assert bracketed(f"Of chunk:12{after}") == f"Of [chunk:12]{after}"  # a dash of the text's own is no run
    for said in ("community:02 or subchunk:3", "chunk:3a, chunk:", "document:88", ""):
        assert bracketed(said) == said
    for link in (
        "https://a.b/chunk:3",
        "https://a.b/?ref=chunk:3&chunk:4",
        "https://a.b/x#chunk:3",
        "[the record](chunk:3)",
    ):
        assert bracketed(link) == link
    assert bracketed("[chunk:3](chunk:3)") == "[chunk:3](chunk:3)"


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
        ("[chunk:3 and chunk:4]", "chunk:3 and chunk:4", "no reference"),
        ("[chunk 3]", "chunk 3", "no reference"),
        ("[see Chunk:3]", "see chunk:3", "no reference"),
        ("[document:88]", "document:88", "no reference"),
        ("[chunk:999 [chunk:3]]", "chunk:999 [chunk:3]", "no reference"),
        ("[chunk:999 [sic [sic]]]", "chunk:999", "not read"),
        ("[chunk:999](https://a.b/c)", "chunk:999", "not read"),
        ("[ chunk:\n5]", "chunk:\n5", "no reference"),
        ("[chunk:X]", "chunk:X", "no reference"),
        ("[see chunk:3 and more](https://a.b/c)", "see chunk:3 and more", "no reference"),
        ("[chunk:  [chunk:5]999]", "chunk:  [chunk:5]999", "no reference"),
    ],
)
def test_a_mark_that_names_nothing_read_or_no_reference_alone_fails_and_is_taken_out(
    mark: str, name: str, why: str
) -> None:
    found = LEDGER.checked(f"A statement {mark}. Another [chunk:3].")
    link = mark.partition("(")[1:]
    assert found.failed == [(name, why)] and found.text == f"A statement{''.join(link)}. Another [chunk:3]."
    assert found.cited == ["chunk:3"]


def test_the_model_is_told_each_fault_once_and_no_name_at_length() -> None:
    long = f"chunk:{'9' * 200}"
    said = LEDGER.checked(f"A [{long}]. B [chunk:5]. C [chunk:5]. D [entity:8].").faults()
    assert said == f"not read: {long[:59]}…, chunk:5; given by no tool: entity:8"


def test_of_a_bracket_with_several_references_those_that_hold_stay() -> None:
    found = LEDGER.checked("A statement [chunk:5, chunk:3,entity:8, chunk:4].")
    assert found.text == "A statement [chunk:3, chunk:4]." and found.cited == ["chunk:3", "chunk:4"]
    assert found.failed == [("chunk:5", "not read"), ("entity:8", "given by no tool")]
    found = LEDGER.checked("A statement [chunk:3, 4]. Another [1, 2]. A third [chunk:998,\nchunk:4,].")
    assert found.text == "A statement [chunk:3, chunk:4]. Another. A third [chunk:4]."  # a number beside a reference
    assert found.failed == [(n, "no reference") for n in "12"] + [("chunk:998", "not read")]
    found = LEDGER.checked("So [chunk:3, 5, 999, 4].")
    assert found.failed == [("chunk:5", "not read"), ("999", "no reference")] and found.text == "So [chunk:3, chunk:4]."
    for other in ("[entity:7, 4]", "[4, chunk:3]", "[chunk:3, 999, entity:7, 4]"):  # only after a chunk
        assert ("4", "no reference") in LEDGER.checked(f"So {other}.").failed


@pytest.mark.parametrize(
    ("mark", "left"),
    [
        ("[chunk:3, a letter, 2026-05-01]", "[chunk:3] (a letter, 2026-05-01)"),
        ("[chunk:3, chunk:4, Of the yard, 12, letter]", "[chunk:3, chunk:4] (Of the yard, 12, letter)"),  # its title's
        ("[chunk:3 2026-05-01, chunk:4 letter]", "[chunk:3] (2026-05-01), [chunk:4] (letter)"),
        ("[chunk:3, 2026]", "[chunk:3] (2026)"),
        ("[chunk:3, part, 4]", "[chunk:3] (part, 4)"),
        ("[chunk:3, letter, 2025; chunk:4, letter, 2026]", "[chunk:3] (letter, 2025), [chunk:4] (letter, 2026)"),
        ('["As it says", chunk:3; chunk:4, letter]', '[chunk:3] ("As it says"), [chunk:4] (letter)'),
        ("[chunk:3\n2026-05-01]", "[chunk:3] (2026-05-01)"),
        ("[chunk:3-4 letter]", "[chunk:3, chunk:4] (letter)"),
        ("[chunk:3, letter (a copy [sic])]", "[chunk:3] (letter (a copy sic))"),
        ("[chunk:3, 4(2)]", "[chunk:3] (4(2))"),
        ("[chunk:3 (letter, 2026-05-01); chunk:4 (2026)]", "[chunk:3] (letter, 2026-05-01), [chunk:4] (2026)"),
        ("[chunk:3, (a) or (b)]", "[chunk:3] ((a) or (b))"),
        ("[chunk:3, letter, 2025; 4, report, 2026]", "[chunk:3] (letter, 2025), [chunk:4] (report, 2026)"),
        ("[letter, 2025, chunk:3; report, 2026, chunk:4]", "[chunk:3] (letter, 2025), [chunk:4] (report, 2026)"),
        ("[chunk:3, letter; 2026-05-01]", "[chunk:3] (letter, 2026-05-01)"),
        ("[letter; chunk:3]", "[chunk:3] (letter)"),
        ("[letter, chunk:3, 4]", "[chunk:3] (letter), [chunk:4]"),
        ("[chunk:3; report, chunk:4]", "[chunk:3], [chunk:4] (report)"),
        ("[community:2, map, 90 chunks]", "[community:2] (map, 90 chunks)"),
    ],
)
def test_what_a_mark_says_of_its_source_stands_beside_it(mark: str, left: str) -> None:
    found = LEDGER.checked(f"So {mark}.")
    assert (found.text, found.failed) == (f"So {left}.", []) and LEDGER.checked(found.text).text == found.text


def test_what_a_footnote_says_of_its_source_stands_beside_it() -> None:
    assert LEDGER.checked("So [^a letter, ^b].", {"^a": "chunk:3", "^b": A}).text == f"So [chunk:3] (letter), [{A}]."


def test_a_source_that_fails_goes_with_what_its_mark_says_of_it() -> None:
    found = LEDGER.checked(
        "So [chunk:5, letter, 2026-05-01], or [chunk:5, 2026-05-01; chunk:3, letter]. No [chunk:3, chunk 4, x]."
    )
    assert found.text == "So, or [chunk:3] (letter). No [chunk:3] (x)."
    assert found.failed == [("chunk:5", "not read")] * 2 + [("chunk 4", "no reference")]
    assert LEDGER.checked("So [chunk:3, letter; 5, report].").failed == [("chunk:5", "not read")]
    assert LEDGER.checked("So [entity:7, letter; 4].").failed == [("4", "no reference")]
    assert LEDGER.checked("So [chunk:, 2026].").failed == [("chunk:", "no reference"), ("2026", "no reference")]


def test_a_bare_reference_that_fails_may_be_left_as_text() -> None:
    text = "In chunk:3 (letter); chunk:3-4 and chunk:4-5 are to be read, chunk:5 too."
    assert bracketed(text, LEDGER.fault) == (
        "In [chunk:3] (letter); [chunk:3-4] and chunk:4-5 are to be read, chunk:5 too."
    )


def test_what_a_mark_leaves_is_no_mark_that_nobody_checked() -> None:
    found = LEDGER.checked(
        "A [chunk:999 [chunk:5]]. B [a word [chunk:3], and [chunk:5]]. C [[chunk:3]]. D [open [chunk:5]."
    )
    assert found.text == "A. B [a word [chunk:3], and]. C [[chunk:3]]. D [open."
    assert LEDGER.checked(found.text).failed == []
    for text in ("[document: [chunk:3, 2026-05-01]]", "[chunk:3, [12]]", "[chunk:4 [chunk: [chunk:3, 5 x]]]"):
        found = LEDGER.checked(f"So {text}.")
        again = LEDGER.checked(found.text)
        assert found.failed and (again.text, again.cited, again.failed) == (found.text, found.cited, [])


@pytest.mark.parametrize(
    "text",
    [
        "A [Note: document 12 gives another value, 40 [chunk:3].] B",
        "| range | source |\n| [0, 10) | document 12 |\n| (10, 20] | [chunk:3] |",
        "- the range [0, 10) holds [chunk:3]\n- document 12 gives more\n- then (10, 20] holds [chunk:4]",
        "Found:\n[chunk:3]: A is larger than B.",
    ],
)
def test_a_statement_beside_a_mark_or_around_it_is_kept(text: str) -> None:
    found = LEDGER.checked(text)
    assert (found.text, found.failed) == (text, []) and found.cited[0] == "chunk:3"
    unread = text.replace("chunk:3", "chunk:5")
    assert LEDGER.checked(unread).text == re.sub(r" ?\[chunk:5\]", "", unread)


def test_a_text_that_says_nothing_beside_its_marks_is_told_apart() -> None:
    texts = (
        "[chunk:3], [chunk:5].\n",
        "[chunk:3, letter; chunk:4, § 5(2)]",
        "[chunk:3] A (B)",
        "(A) [chunk:3]",
        "A.",
    )
    assert [LEDGER.checked(one).bare for one in texts] == [True, True, False, False, False]


@pytest.mark.parametrize(
    "text",
    [
        lambda n: f"{' ' * 10 * n}a[chunk:999]",
        lambda n: "[" * 5 * n,
        lambda n: "[1 " * n + "]" * n,
        lambda n: "[a[b]" * n,
        lambda n: "[^1]: chunk:9\n" * n,
        lambda n: f"[{'chunk: ' * n}]",
        lambda n: f"[chunk:3{''.join(f', w{one}' for one in range(n))}]",
        lambda n: f"{'[document: ' * n}[chunk:3, 2026-05-01]{']' * n}",
        lambda n: "[chunk:3, letter] and chunk:4. " * n,
    ],
    ids=["spaces", "open", "nested", "half", "lines", "kinds", "words", "deep", "many"],
)
def test_a_text_is_checked_in_time_that_grows_with_its_length(text: Callable[[int], str]) -> None:
    def took(long: int) -> float:
        said, began = text(long), time.perf_counter()
        assert LEDGER.checked(bracketed(said)).bare in (True, False)
        return time.perf_counter() - began

    # Four times as long takes 4 times as much in one pass, and 16 where each part is held to every other. It is read
    # again where it is more, since another process may have had the host.
    assert any(took(6_000) < 8 * took(1_500) for _ in range(5))


@pytest.mark.parametrize(
    "text",
    [
        "The [page](https://a.b/c), [1](https://a.b/c) and [Document 12](https://a.b/c)",
        "In [2019] and [1998, 2004]",
        "A word [sic], a [document] of [the community]",
        "A [subchunk:5] and a [document: as it was said]",
        "- [x] done\n- [ ] not",
        "[[findings/x-table.md]] and [[nodes/community-7.md]]",
        "chunk:5 without a bracket, and [chunk:\n\n5] over two paragraphs",
    ],
)
def test_any_other_bracket_is_text(text: str) -> None:
    found = LEDGER.checked(text)
    assert (found.text, found.cited, found.failed) == (text, [], [])
