"""An answer that comes before the look is done (docs/agent/04 §7.2): the loop says what is left, by the parts of the
question and by what the graph has of the things that the turn looked for, and takes the answer where nothing is."""

import json
import re
import uuid
from collections.abc import Callable
from itertools import batched, count
from typing import Any

import pytest
from agenttest import (
    BASIS,
    BROKEN,
    DOCUMENT,
    EMPTY,
    NO_TEXT,
    READER,
    READS,
    SHIPPED,
    WINDOWS,
    Kept,
    Model,
    Stopped,
    calls,
    extract,
    found,
    graph,
    hit,
    lying,
    marks,
    part,
    profile,
    says,
    turned,
)
from agenttest import MOST as MOST_TOKENS
from ig_agent import loop, navigation, prompt
from ig_agent.profile import Profile
from ig_agent.transcript import TurnDelta, WordsStep
from ig_agent.unread import COUNTED, MOST, WHOLE, WORTH, Place, follows, placed, sought, telling, unread, untouched
from ig_common.http import ApiError
from ig_common.worker import JobFailed

LOOKS = {"look_on": True, "rewrite": False}
NAMED, NAMED_A = calls(("search", {"query": "A OR B"})), calls(("search", {"query": "A"}))
DRAFT, ALL = says("Of A [chunk:1]."), says("None.")
SENT_BACK = {"reason": "unfinished", "cited": ["chunk:1"], "failed": 0}  # `DRAFT`, as its mark tells of it
Answer = Callable[[str, dict[str, Any]], dict[str, Any]]


def on(**changed: Any) -> Profile:
    return profile(context=LOOKS | changed.pop("context", {}), **changed)


def entity(number: int, name: str, match: str = "exact") -> dict[str, Any]:
    one = {"ref": f"entity:{number}", "name": name, "label": "place", "match": match, "chunks": None}
    return (
        one
        | dict.fromkeys(("mention_degree", "name_degree"), 9)
        | {
            "anchor_status": "pending",
            "status": "active",
            "redirect": None,
        }
    )


def linked(*entities: int, link: str = "any") -> str:
    """The scope that the passages of `entities` of one name are told as."""
    return json.dumps({"all": [{"mentions": [f"entity:{one}" for one in entities], "link": link}]})


A, B = linked(1), linked(2)


def told_of(things: str, scope: str) -> str:
    """What the model is told of one thing that is left."""
    return prompt.MENTIONED.format(things=things, next=prompt.READ_ONE.format(scope=scope))


def having(
    known: dict[str, int],
    sent: list[tuple[str, Any]] | None = None,
    match: str = "exact",
    words: dict[str, int] | None = None,
    also: tuple[int, int] = (-1, 0),
    stands: dict[str, int] | None = None,
) -> Answer:
    """Navigation that knows these names, each an entity by its place that so many passages mention, and passages that
    hold these beginnings of `words`. A passage's number begins with its entity's: `chunk:200` is the first that
    mentions `entity:2`; those of the words go on from there. One passage mentions an entity `also`, and
    a name `stands` in so many more, which only the wider link finds."""
    names, many = [*known], [*known.items(), *(words or {}).items()]

    def answer(path: str, body: dict[str, Any]) -> dict[str, Any]:
        if sent is not None:
            sent.append((path, body))
        if path == "search":
            return found()
        if path == "chunks:facet":
            return lying()
        if path == "entities:search":
            items = [entity(names.index(body["name"]) + 1, body["name"], match)] if body["name"] in names else []
            return {"items": items, "total": len(items), "truncated": False, "basis": BASIS}
        if "scope" not in body:
            return extract("The text.")
        gone = {ref for one in body["scope"]["all"] if "not" in one for ref in one["not"]["in"]}
        ids = [int(ref[7:]) for one in body["scope"]["all"] for ref in one.get("mentions", [])]
        said = " ".join(one["text"][0] for one in body["scope"]["all"] if "text" in one)
        wide = any(one.get("link") == "any" for one in body["scope"]["all"])
        numbers = list[int]()
        for number in ids or [n for n, (word, _) in enumerate(many, 1) if word == said]:
            name, count = many[number - 1]
            count += (stands or {}).get(name, 0) if wide else 0
            numbers += [*range(100 * number, 100 * number + count), *([also[1]] if number == also[0] else [])]
        left = [n for n in numbers if f"chunk:{n}" not in gone]
        size = {"chunks": len(left), "documents": len(left)}
        return part(*left[:1], left=len(left[1:])) | {"scope_size": size, "resolved": []}

    return answer


def of(answer: Answer) -> navigation.Navigation:
    return navigation.Navigation(graph(answer))


def last(model: Model, sent: int) -> str:
    return str(model.sent[sent]["messages"][-1]["content"])


def test_what_a_call_looks_for_is_its_names_and_the_entities_of_its_scope() -> None:
    scope = {"all": [{"mentions": ["entity:5", "entity:6"]}, {"in": ["community:7"]}, {"not": {"in": ["chunk:1"]}}]}
    assert [*sought("search", {"query": " A  OR B OR A", "scope": scope})] == ["A", "B", "entity:5", "entity:6"]
    assert [*sought("find_entities", {"name": "A"})] == ["A"]
    assert [*sought("read", {"scope": scope})] == ["entity:5", "entity:6"]
    assert [*sought("read", {"refs": ["chunk:1"]})] == [*sought("search", {})] == []
    less = {"all": [{"not": {"mentions": ["entity:7"]}}, {"mentions": ["entity:5"]}]}
    tight = json.dumps(less, separators=(",", ":"))  # a scope as a text, in whichever spacing
    assert {(*sought("facet", {"by": "entity", "scope": one}),) for one in (less, json.dumps(less), tight)} == {
        ("entity:5",)
    }
    assert [*sought("search", {"query": "A", "scope": {"all": [{"mentions": "entity:5"}]}})] == [
        "A",
        "entity:5",
    ]  # once mended
    assert [*sought("search", {"query": {"of": 1}})] == []  # what no call can be made of looks for nothing


def test_the_passages_on_a_thing_that_the_turn_was_not_given_are_counted() -> None:
    graph = of(having({"A": 3, "B": 1, "C": WHOLE + 1, "D": WHOLE}))
    left = unread(graph, "c", READER, ["A", "B", "C", "D", "entity:1"], ["chunk:100", "chunk:200"])
    # a thing looked for twice is one; of B there is no other, of C more than are read one by one
    assert [*left.values()] == [("A", 2), ("B", 0), ("C", WHOLE + 1), ("D", WHOLE)]
    assert [*untouched(left, {})[0]] == [A, linked(4)]
    assert unread(of(having({"A": 3}, match="prefix")), "c", READER, ["A"], []) == {}  # another name than was asked
    many = {f"N{n}": n + 1 for n in range(MOST + 3)}
    [told] = telling(unread(of(having(many)), "c", READER, many, []), on().limits)
    assert [line.split(",")[0][2:] for line in told.split("\n") if line.startswith("- ")] == [*reversed(many)][:MOST]


def test_as_many_things_are_read_in_one_step_as_it_gives_a_text_worth_reading() -> None:
    left = {linked(n): (f"N{n}", 9) for n in range(1, 6)}
    first = linked(1)
    for window, things, at_once in (
        ("window-200k", 5, 4),  # no more than run at once
        ("window-200k", 2, 2),
        ("window-64k", 5, 4),
        ("window-200k", 1, 1),
        ("window-32k", 5, 1),  # whose step holds one reading
    ):
        limits = profile(window).limits
        [told] = telling(dict([*left.items()][:things]), limits)
        said = (
            prompt.READ_EACH.format(most=at_once, scope=first) if at_once > 1 else prompt.READ_ONE.format(scope=first)
        )
        assert told.endswith(f"\n{said}"), (window, things)
        assert loop.shared(limits, at_once)[1] >= WORTH


def test_what_has_nothing_unread_is_not_counted_again() -> None:
    sent, known = list[tuple[str, Any]](), dict[str, Place]()
    graph = of(having({"A": 2, "B": 1}, sent, words={"periodic": 1}))
    things, had = ["A", "B", "periodicals", "nowhere"], ["chunk:200", "chunk:300"]
    first = unread(graph, "c", READER, things, had, known)
    assert [count for _, count in first.values()] == [2, 0, 0, 0]
    sent.clear()
    assert unread(graph, "c", READER, things, had, known) == {A: ("A", 2)} and len(sent) == 1


@pytest.mark.parametrize("thing", ["flow in m³/s", "x" * 160])
def test_a_text_that_no_scope_takes_stands_in_the_way_of_no_other(thing: str) -> None:
    sent = list[tuple[str, Any]]()
    assert unread(of(having({"A": 3}, sent)), "c", READER, [thing, "A"], []) == {A: ("A", 3)}
    assert [path for path, _ in sent] == ["entities:search", "entities:search", "chunks:read"]


def test_a_name_is_counted_where_it_stands_unless_that_is_too_much_to_read() -> None:
    few, common = {"A": 5}, {"A": WHOLE}  # a common word that is a name too
    assert unread(of(having({"A": 3}, stands=few)), "c", READER, ["A"], []) == {A: ("A", 8)}
    assert unread(of(having({"A": 3}, stands=common)), "c", READER, ["A"], []) == {linked(1, link="mention"): ("A", 3)}
    assert unread(of(having({"A": 0}, stands={"A": 1})), "c", READER, ["A"], []) == {A: ("A", 1)}


def test_a_thing_is_told_of_until_a_read_has_asked_for_it() -> None:
    a, b = {"entity:1": ("A", 9)}, {"entity:2": ("B", 4)}
    things, told = untouched(a | b, {})
    assert things == a | b and told == {"entity:1": 9, "entity:2": 4}
    assert untouched(a | b, told) == ({}, told)  # nothing was read since
    less = {"entity:1": ("A", 5)}
    things, now = untouched(less | b, told, {"entity:1"})  # what a reading of it leaves is the model's own choice
    assert things == b and now == {"entity:1": 0, "entity:2": 4} and untouched(less | b, now) == ({}, now)
    # what fell by another reading, or by a passage that a search listed, is told of still
    fewer = {"entity:2": ("B", 3)}
    assert untouched(less | fewer, told, {"entity:1"}) == (fewer, {"entity:1": 0, "entity:2": 3})
    assert untouched(a | fewer, told) == (a | fewer, {"entity:1": 9, "entity:2": 3})
    # what was not counted was not read
    assert untouched(b, told) == ({}, told) and untouched(b, told, {"entity:2"}) == ({}, told | {"entity:2": 0})
    assert untouched(less, told, {"entity:1"})[1] == {"entity:1": 0, "entity:2": 4}
    new = {"entity:3": ("C", 1)}
    assert untouched(less | b | new, now)[0] == b | new
    none = {"entity:1": ("A", 0)}
    assert untouched(none | b, told) == (b, {"entity:1": 0, "entity:2": 4})  # A is read whole
    assert untouched({"entity:1": ("A", 2)}, {"entity:1": 0}) == ({}, {"entity:1": 0})


def test_what_a_read_leaves_is_told_of_no_more_and_a_search_is_no_read() -> None:
    lists = calls(("search", {"query": "z", "scope": B}))
    script = [NAMED, DRAFT, ALL, calls(("read", {"scope": A})), lists, DRAFT, ALL, lists, DRAFT, ALL]
    turned(model := Model(*script), on(), having({"A": 9, "B": 3}))
    assert f"\n- B, {B}: 3\nNext call" in last(model, 7) and "- A" not in last(model, 7)  # by a call of two before
    assert len(model.sent) == 10  # and as nothing was read since, the look ends


def test_a_passage_of_which_only_a_part_was_given_is_unread() -> None:
    listed, known = found() | {"results": [hit(n) for n in (100, 101, 102)]}, having({"A": 3})

    def answer(path: str, body: dict[str, Any]) -> dict[str, Any]:
        if path != "chunks:read" or "scope" in body:
            return listed if path == "search" else known(path, body)
        whole = extract("t" * body["max_chars"], 100)
        whole["extracts"][0]["complete"] = False  # cut for its room
        return whole | {"truncated": True}

    cut = calls(("read", {"refs": ["chunk:100"], "around": 0}))
    for looks in ([NAMED_A], [NAMED_A, cut]):
        turned(model := Model(*looks, DRAFT, ALL, DRAFT), on(), answer)
        assert f"\n- A, {A}: 3\n" in last(model, len(looks) + 2)


def test_what_a_context_read_is_unread_in_the_next_one_where_it_was_not_noted_down() -> None:
    read_a, read_b, known = calls(("read", {"scope": A})), calls(("read", {"scope": B})), having({"A": 1, "B": 1})
    for noted, left in ((says("- A [chunk:100]"), False), (EMPTY, True)):
        script = (NAMED, read_a, DRAFT, ALL, read_b, noted, DRAFT, ALL, DRAFT)  # with A read, B alone is left
        turned(probe := Model(*script), on(), known)
        tight = {"handoff_tokens": probe(probe.sent[4])["usage"]["prompt_tokens"] + 60}  # which that of B passes
        _, kept = turned(model := Model(*script), on(context=tight), known)
        assert [code for _, code, _ in marks(kept)][:2] == ["again", "handoff"]
        assert [f"- {one}: 1\n" in last(model, 6) for one in (f"A, {A}", f"B, {B}")] == [left, left]


def test_a_read_follows_what_its_scope_asks_for() -> None:
    _, [words] = placed(of(having({})), "c", READER, "annual report")
    both = {"mentions": ["entity:1", "entity:2"], "link": "any"}
    assert follows({"scope": {"all": [both, {"in": ["community:7"]}]}}, B)
    assert not follows({"scope": {"all": [both]}}, linked(3)) and not follows({"scope": {"all": [both]}}, words)
    assert follows({"scope": json.loads(words)}, words) and follows({"scope": words}, words)
    assert follows({"scope": {"all": [{"text": ["annual report"]}]}}, words)
    assert not follows({"scope": {"all": json.loads(words)["all"][:1]}}, words)
    found = {"all": [{"mentions": ["entity:1"]}]}  # where the name was found, and not where else it stands
    assert not follows({"scope": found}, A) and follows({"scope": found}, linked(1, link="mention"))
    assert follows({"scope": {"all": [both]}}, linked(1, link="mention"))  # which has those and more
    assert follows({"scope": {"all": [{"mentions": [both]}]}}, A)  # as a small model writes it
    assert not follows({"refs": ["chunk:1"]}, A) and not follows({"scope": 1}, A)
    assert not follows({"query": "z", "scope": A}, A)  # a search lists, and does not read
    assert not follows({"scope": {"all": [{"not": json.loads(A)["all"][0]}, {"in": ["chunk:1"]}]}}, A)


def test_the_second_thing_is_told_of_again_where_a_passage_of_the_first_mentions_it_too() -> None:
    script = [NAMED, DRAFT, ALL, calls(("read", {"scope": A})), DRAFT, ALL, DRAFT]
    turned(model := Model(*script), on(), having({"A": 1, "B": 2}, also=(2, 100)))
    assert f"- B, {B}: 3\n- A, {A}: 1\n" in last(model, 3)
    assert f"\n- B, {B}: 2\nNext call" in last(model, 6) and len(model.sent) == 7


@pytest.mark.parametrize(
    ("thing", "clauses"),
    [
        ("periodicals", ["periodic"]),
        ("щорічне видання", ["щоріч", "видан"]),  # each word, in whichever form
        ("ціна нафти", ["цін", "нафт"]),  # a short one too, where the case is in its last letter
        ("fair", ["fair"]),
        ("maps of river towns near", ["maps", "rive", "town", "near"]),
        ('"AB-14.02/C"', ["AB-14.02/C"]),  # a designation as it stands
        ("price of oil", ["pric", "oil"]),  # but for what no scope asks for
        ("U.S.A.", ["U.S.A"]),
        ("gap 5'-3' of it", ["gap"]),
        ("об’єднання", ["об’єдна"]),
        ("of it", []),
        ("who prints each paper and who writes for them", []),  # a sentence is no thing
    ],
)
def test_what_the_graph_knows_by_no_name_is_counted_by_its_words(thing: str, clauses: list[str]) -> None:
    place = json.dumps({"all": [{"text": [one]} for one in clauses]}, ensure_ascii=False)
    assert placed(of(having({})), "c", READER, thing) == (thing, [place] if clauses else [])
    graph = of(having({"A": 3}, words={" ".join(clauses): 4}))
    left = unread(graph, "c", READER, ["A", thing], ["chunk:200"])
    assert left == ({place: (thing, 3)} if clauses else {}) | {A: ("A", 3)}
    turned(
        model := Model(calls(("search", {"query": thing})), DRAFT, ALL, DRAFT),
        on(),
        having({}, words={" ".join(clauses): 4}),
    )
    told = told_of(f"- {thing}, {place}: 4", place)
    assert (told in last(model, 3)) if clauses else len(model.sent) == 3


def test_the_words_of_a_thing_are_counted_where_no_entity_has_that_name() -> None:
    known = having({"Annals": 3}, words={"Anna": 9})
    assert unread(of(known), "c", READER, ["Annals"], []) == {A: ("Annals", 3)}
    # the call that the model is told is of the first thing, words or an entity
    both = unread(of(having({"A": 3}, words={"Anna": 9})), "c", READER, ["A", "Annals"], [])
    assert telling(both, on().limits)[0].endswith("""{"all": [{"text": ["Anna"]}]}.""")

    class Refuses(navigation.Navigation):
        def ask(self, *args: Any, **more: Any) -> dict[str, Any]:
            if args[2] == "entities:search":
                raise ApiError("invalid_request", "no name")
            return super().ask(*args, **more)

    assert [*unread(Refuses(graph(known)), "c", READER, ["Annals"], []).values()] == [("Annals", 9)]


def test_a_name_is_looked_up_once_in_a_turn_and_the_newest_first() -> None:
    sent = list[tuple[str, Any]]()
    looks = (calls(("search", {"query": name})) for name in ("A", "B", "Unknown"))
    model = Model(next(looks), DRAFT, ALL, next(looks), DRAFT, ALL, next(looks), DRAFT, ALL)
    turned(model, on(), having({"A": 3, "B": 2}, sent))
    assert [body["name"] for path, body in sent if path == "entities:search"] == ["A", "B", "Unknown"]
    counted = [str(body["scope"]["all"][0]) for path, body in sent if path == "chunks:read" and "scope" in body]
    assert counted[-3:] == [
        "{'text': ['Unkno']}",
        "{'mentions': ['entity:2'], 'link': 'any'}",
        "{'mentions': ['entity:1'], 'link': 'any'}",
    ]  # of what is no name the words are looked for


def test_a_look_counts_no_more_than_the_newest_things() -> None:
    names, sent = [f"N{n}" for n in range(COUNTED + 12)], list[tuple[str, Any]]()
    looks = [calls(("search", {"query": " OR ".join(some)})) for some in batched(names, 12, strict=False)]
    turned(Model(*looks, DRAFT, ALL, DRAFT), on(), having(dict.fromkeys(names, 1), sent))
    assert [body["name"] for path, body in sent if path == "entities:search"] == names[: -COUNTED - 1 : -1]
    assert sum(path == "chunks:read" and "scope" in body for path, body in sent) == COUNTED


def test_the_entities_of_one_name_are_one_thing_to_look_for() -> None:
    sent = list[tuple[str, Any]]()
    known = having({"A": 3, "B": 2}, sent)

    def answer(path: str, body: dict[str, Any]) -> dict[str, Any]:
        items = [entity(1, "A"), entity(2, "B")][body.get("name") == "B" :]
        both = {"items": items, "total": 2, "truncated": False, "basis": BASIS}
        return both if path == "entities:search" else known(path, body)

    assert unread(of(answer), "c", READER, ["A", "entity:2"], []) == {linked(1, 2): ("A", 5)} and len(sent) == 1
    assert [*unread(of(answer), "c", READER, ["B", "A"], [])] == [B, linked(1, 2)]  # the one has more than the other
    sent.clear()
    # a scope of both is told once more only where a reading asked for one; the name comes before a reference
    look = calls(("read", {"scope": json.loads(linked(1, 2))}))
    turned(model := Model(NAMED_A, look, DRAFT, ALL, look, DRAFT, ALL), on(), answer)
    assert [body["scope"]["all"][0]["mentions"] for _, body in sent if body.get("max_chars") == 1] == [
        ["entity:1", "entity:2"]
    ] * 2
    assert last(model, 4).count(linked(1, 2)) == 2


def test_a_thing_is_counted_on_by_the_link_that_it_was_told_by() -> None:
    graph = of(having({"A": 3}, stands={"A": WHOLE}))
    narrow = linked(1, link="mention")
    assert unread(graph, "c", READER, ["A"], [], told=[narrow]) == {narrow: ("A", 3)}
    # by the wider one there are few enough now, and the model was told of the others
    had = [f"chunk:{n}" for n in range(100, 103)]
    assert unread(graph, "c", READER, ["A"], had, told=[narrow]) == {narrow: ("A", 0)}
    assert unread(graph, "c", READER, ["A"], had) == {A: ("A", WHOLE)}
    # in a turn: a hundred are left by the wider link once it read one of those that it was told of
    once = calls(("read", {"scope": json.loads(narrow)}))
    answer = having({"A": 3}, stands={"A": WHOLE - 2})
    _, kept = turned(Model(NAMED_A, DRAFT, ALL, once, DRAFT, ALL), on(), answer)
    assert marks(kept) == [(3, "again", SENT_BACK)]


@pytest.mark.parametrize(("at", "of_b"), [("entities:search", "A"), ("chunks:read", "entity:1")])
def test_what_navigation_does_not_answer_for_is_left_out(at: str, of_b: str) -> None:
    def fails(code: str, retryable: bool) -> tuple[dict[str, Any], list[tuple[str, Any]]]:
        sent = list[tuple[str, Any]]()
        known = having({"A": 3, "B": 2}, sent)

        class Fails(navigation.Navigation):
            def ask(self, *args: Any, **more: Any) -> dict[str, Any]:
                [_, _, path, body] = args
                if path == at and of_b in str(body):
                    raise ApiError(code, "no", retryable=retryable)
                return super().ask(*args, **more)

        left = unread(Fails(graph(known)), "c", READER, ["A", "B"], [], places := dict[str, Place]())
        if retryable:  # the next look counts them all the same
            assert unread(of(known), "c", READER, ["A", "B"], [], places) == {A: ("A", 3), B: ("B", 2)}
            del sent[-2:]
        return left, sent

    # a name that is none, or an entity that is gone, stands in nobody's way
    left, _ = fails("invalid_request" if at == "entities:search" else "not_found", False)
    assert left == {B: ("B", 2)}
    left, sent = fails("upstream_timeout", True)
    assert left == {} and not [body for _, body in sent if "B" in str(body)]  # nor is one asked for after it


def test_an_answer_that_leaves_something_out_goes_back_with_what_is_left() -> None:
    model = Model(NAMED, DRAFT, says("- who keeps B\n\n- when"), says("Of A and of B [chunk:1] [chunk:2]."))
    given, kept = turned(model, on(), having({"A": 3}), question="Who keeps A and B, and when?")
    [_, before, check, back] = model.sent
    # a request of its own: the question and the draft, no tools, no reasoning, and nothing of it is shown
    assert [one["role"] for one in check["messages"]] == ["system", "user"] and "tools" not in check
    assert check["messages"][0]["content"] == prompt.CHECKING and check["effort"] == "none"
    assert last(model, 2) == prompt.CHECK.format(question="Who keeps A and B, and when?", draft="Of A [chunk:1].")
    assert {one.call for one in given if isinstance(one, TurnDelta)} == {2, 4}
    parts = prompt.LACKING.format(parts="- who keeps B\n- when")
    things = told_of(f"- A, {A}: 3", A)
    assert last(model, 3) == prompt.UNFINISHED.format(left=f"{parts}\n\n{things}")
    assert back["messages"][:-1] == [*before["messages"], {"role": "assistant", "content": "Of A [chunk:1]."}]
    assert marks(kept) == [(3, "again", SENT_BACK)] and kept.usage.calls == 4
    assert kept.answer and kept.answer.text.startswith("Of A and of B")


def test_a_thing_that_a_scope_named_is_told_of_by_the_name_that_a_result_gave_it() -> None:
    lists = calls(("facet", {"by": "entity"}))
    model = Model(lists, calls(("read", {"scope": {"all": [{"mentions": ["entity:1"]}]}})), DRAFT, ALL, DRAFT)
    known = having({"A": 3})

    def answer(path: str, body: dict[str, Any]) -> dict[str, Any]:
        if path != "chunks:facet" or body["by"] != "entity":
            return known(path, body)
        item = {"ref": "entity:1", "name": "A", "label": "place", "chunks": 3, "of_item": 3}
        size = {"scope_size": {"chunks": 3, "documents": 3}, "resolved": []}
        return {"by": "entity", "items": [item], "total": 1, "truncated": False, "basis": BASIS} | size

    turned(model, on(), answer)
    assert f"- A, {A}: 2" in last(model, 4)


@pytest.mark.parametrize(
    ("question", "said", "part"),
    [
        ("Who is A? Who is B?", "- Who is B?", "- Who is B?"),  # no word of four letters
        ("甲由谁来保管？乙由谁来保管？", "* 乙由谁来保管？", "- 乙由谁来保管？"),  # nor a space between words
        ("Who keeps A, and since when?", "- since which year", "- since which year"),
        ("Who keeps A?", "- no\n- the keeper", None),  # nothing that the question asks
        ("Who knows A?", "- no", None),  # letters that stand in a word of it
    ],
)
def test_a_part_of_the_question_is_a_line_in_its_words(question: str, said: str, part: str | None) -> None:
    turned(model := Model(NAMED, DRAFT, says(said), ALL, DRAFT), on(), having({}), question=question)
    assert [prompt.LACKING.format(parts=part) in last(model, 3)] == [True] if part else len(model.sent) == 3


def test_a_check_is_a_call_though_it_fails_and_nothing_of_it_is_kept_as_a_row() -> None:
    def refused(body: dict[str, Any]) -> Any:
        raise JobFailed("spend_limit_reached", "no more", retryable=False)

    _, kept = turned(Model(NAMED, DRAFT, refused), on(), having({}))
    assert kept.usage.calls == 3 and kept.answer and kept.answer.text == "Of A [chunk:1]."
    _, kept = turned(Model(NAMED, DRAFT, says("None.", think="I look at each part.")), on(), having({}))
    assert not [row for row in kept.rows if isinstance(row, WordsStep)]


def test_an_answer_that_leaves_nothing_out_stands() -> None:
    cut = says("- what is said of A", "length")  # a check that does not come to its end says nothing
    other = says("- Немає.")  # nor does one that has no word of the question
    for check, sent in (
        (ALL, 3),
        (says("- none"), 3),
        (says("NONE: it is told what is said of A"), 3),
        (other, 3),
        (cut, 3),
        (EMPTY, 3),
        (BROKEN, 4),
    ):
        _, kept = turned(model := Model(NAMED, DRAFT, check), on(), having({}))
        assert kept.answer and kept.answer.text.startswith("Of A") and len(model.sent) == sent
        assert [reason for _, _, reason in marks(kept)] == [{"reason": "broken"}] * (sent - 3)  # it goes once more
    _, kept = turned(model := Model(NAMED, DRAFT), profile(context={"rewrite": False}), having({"A": 3}))
    assert kept.answer and len(model.sent) == 2  # a profile that does not say so has no such look


def test_a_thing_is_told_of_once_and_the_parts_as_long_as_they_become_fewer() -> None:
    two, one = says("- who keeps it\n- since when"), says("- since when")
    question = "Who keeps A and B, and since when?"
    more = calls(("search", {"query": "B"}))
    model = Model(NAMED, DRAFT, two, more, DRAFT, one, READS[0], DRAFT, one)
    _, kept = turned(model, on(), having({"A": 3, "B": 2}), question=question)
    told = [str(body["messages"][-1]["content"]) for body in model.sent if "tools" in body]
    back = [one for one in told if one.startswith(prompt.UNFINISHED.partition("{")[0])]
    assert [f"- A, {A}: 3" in one for one in back] == [True, False]
    assert [f"- B, {B}: 2" in one for one in back] == [True, False] and "- who" not in back[1]
    assert len(model.sent) == 9 and kept.answer and len(marks(kept)) == 2


def test_parts_that_became_no_fewer_are_not_told_of_after_a_thing_was() -> None:
    parts, more = says("- who keeps A"), calls(("search", {"query": "B"}))
    model = Model(NAMED_A, DRAFT, parts, more, DRAFT, parts, READS[0], DRAFT, parts)
    _, kept = turned(model, on(), having({"A": 3, "B": 2}), question="Who keeps A and B?")
    assert len(model.sent) == 9 and kept.answer  # told of the part and A, then of B alone, and then of nothing
    told = last(model, 6)
    assert f"- B, {B}: 2" in told and "- who keeps A" not in told


def test_a_call_that_failed_looked_for_nothing_and_a_passage_only_named_is_unread() -> None:
    failed = ("find_entities", {"name": "B", "limit": 0})
    looks = calls(failed, ("search", {"query": "A"}), ("read", {"refs": ["chunk:1"]}))
    known = having({"A": 3, "B": 2})

    def answer(path: str, body: dict[str, Any]) -> dict[str, Any]:
        read = known(path, body)
        if path == "chunks:read" and "refs" in body:
            read["extracts"][0]["next"] = "chunk:100"  # named, and not read
        return read

    turned(model := Model(looks, DRAFT, ALL, DRAFT), on(), answer)
    left = told_of(f"- A, {A}: 3", A)
    assert last(model, 3) == prompt.UNFINISHED.format(left=left)


@pytest.mark.parametrize(
    ("second", "stands"),
    [
        ("Of A and of B [chunk:1] [chunk:2].", "Of A and of B"),
        ("I will look for B.", "Of A [chunk:1]."),
        ("B [chunk:9].", "Of A [chunk:1]."),
        ("Of B [chunk:2].", "Of A [chunk:1].\n\nOf B [chunk:2]."),
    ],
)
def test_where_nothing_is_called_after_that_what_the_two_say_together_stands(second: str, stands: str) -> None:
    _, kept = turned(Model(NAMED, DRAFT, ALL, says(second)), on(), having({"A": 3}))
    assert kept.answer and kept.answer.text.startswith(stands) and not kept.answer.partial


def test_a_document_of_which_a_passage_was_named_is_no_new_source() -> None:
    documents = [DOCUMENT | {"ref": f"document:{uuid.UUID(int=n)}"} for n in range(4)]

    def answer(path: str, body: dict[str, Any]) -> dict[str, Any]:
        some = found(3)
        some["results"] = [one | {"document": documents[one["chunk_id"]]} for one in some["results"]]
        return some if path == "search" else having({"A": 3})(path, body)

    one, two = (f"[{documents[n]['ref']}]" for n in (1, 2))
    draft = "Of A [chunk:1], [chunk:2] and [chunk:3]."
    for first, second, stands in (
        (draft, f"I will look on in {one}.", draft),
        (whole := f"Of A {one}, [chunk:2] and [chunk:3].", "I will look on in [chunk:1].", whole),
        (draft, f"Of {one} and {two}.", f"Of {one} and {two}."),  # it keeps two
    ):
        _, kept = turned(Model(NAMED, says(first), ALL, says(second)), on(), answer)
        assert kept.answer and kept.answer.text == stands


def test_what_is_repaired_is_the_answer_that_stands() -> None:
    failing = says("Of A [chunk:1] [chunk:77].")
    model = Model(NAMED, failing, ALL, says("I will look for B."), DRAFT)
    _, kept = turned(model, on(), having({"A": 3}))
    [*_, answered, told] = model.sent[4]["messages"]
    assert answered == {"role": "assistant", "content": "Of A [chunk:1] [chunk:77]."} and "chunk:77" in told["content"]
    assert kept.answer and (kept.answer.text, kept.answer.grounded) == ("Of A [chunk:1].", True)
    model = Model(NAMED, says("Of A [chunk:77]."), ALL, says("Nothing is said of A."))  # one that was not sent back
    _, kept = turned(model, on(), having({}))
    assert kept.answer and (kept.answer.text, kept.answer.grounded) == ("Nothing is said of A.", True)


def test_an_answer_without_a_source_gives_way_to_another_only_where_it_leaves_parts_out() -> None:
    honest = says("The collection holds nothing on who keeps A.")
    plan, parts = says("I will look for A next."), says("- who keeps A")
    known, question = having({"A": 3}), "Who keeps A?"
    _, kept = turned(Model(NAMED, honest, ALL, plan), on(), known, question=question)
    assert kept.answer and kept.answer.text.startswith("The collection holds nothing")
    _, kept = turned(Model(NAMED, plan, parts, honest), on(), known, question=question)
    assert kept.answer and kept.answer.text.startswith("The collection holds nothing")
    ends = Model(NAMED, plan, parts, EMPTY, EMPTY, says("- nothing on A"), honest)
    _, kept = turned(ends, on(), known, question=question)
    assert "# Your draft" not in last(ends, 6) and kept.answer and kept.answer.text.startswith("The collection")


def test_an_answer_that_was_sent_back_outlives_a_gateway_that_fails_after_it(caplog: pytest.LogCaptureFixture) -> None:
    def refused(body: dict[str, Any]) -> Any:
        raise JobFailed("spend_limit_reached", "no more", retryable=False)

    _, kept = turned(model := Model(NAMED, DRAFT, ALL, refused), on(), having({"A": 3}))
    assert kept.answer and (kept.answer.text, kept.answer.partial) == ("Of A [chunk:1].", True)
    assert sum(body.get("tool_choice") == "auto" for body in model.sent) == 3  # the step is not asked again
    assert marks(kept)[1] == (3, "again", {"reason": "nothing"}) and "sent back: spend_limit_reached" in caplog.text
    with pytest.raises(JobFailed):  # a turn that has none ends as before
        turned(model := Model(NAMED, refused), on(), having({"A": 3}))
    assert len(model.sent) == 2


MORE = calls(("search", {"query": "B"}))
OF_B = says("Of B [chunk:2].")
BOTH = "Of A [chunk:1].\n\nOf B [chunk:2]."


@pytest.mark.usefixtures("unsettled")
def test_what_was_sent_back_stands_beside_what_is_found_after_it() -> None:
    _, kept = turned(model := Model(NAMED, DRAFT, ALL, MORE, OF_B, ALL), on(), having({"A": 3}))
    assert kept.answer and kept.answer.text == BOTH
    assert BOTH in last(model, 5)  # and that is what the check is asked of
    model = Model(NAMED, DRAFT, ALL, READS[0], OF_B, ALL, says("I will look on."))
    _, kept = turned(model, on(context={"rewrite": True}), having({"A": 3}))
    assert BOTH in last(model, 6) and kept.answer and kept.answer.text == BOTH


OF_B_CUT, OF_B_WRITTEN = says("Of B [chunk:2], and", "length"), says('Of B [chunk:2].\n\nsearch {"query": "B"}')


@pytest.mark.parametrize(
    ("last", "stored"), [(OF_B, BOTH), (OF_B_CUT, "Of A [chunk:1]."), (OF_B_WRITTEN, "Of A [chunk:1].")]
)
def test_what_a_budget_s_end_finds_beside_it_stands_with_it_too(last: Any, stored: str) -> None:
    script = (NAMED, DRAFT, ALL, MORE, says("- B [chunk:2]"), last, last)  # which does not keep what was sent back
    _, kept = turned(Model(*script), on(budget={"steps": 6}), having({"A": 3}))
    assert "budget" in [code for _, code, _ in marks(kept)]
    assert kept.answer and (kept.answer.text, kept.answer.partial) == (
        stored,
        True,
    )  # no answer: a cut one, a written call


def test_what_is_put_together_is_what_a_repair_falls_back_to() -> None:
    failing = says("Of B [chunk:2] [chunk:77].")
    model = Model(NAMED, DRAFT, ALL, MORE, failing, ALL, says("I will look for it."))
    _, kept = turned(model, on(), having({"A": 3}))
    assert "chunk:77" in last(model, 6) and kept.answer and kept.answer.removed == 1
    assert kept.answer.text.startswith("Of A [chunk:1].\n\nOf B [chunk:2]")


@pytest.mark.parametrize("rewrite", [True, False])
def test_a_repair_of_what_was_put_together_stays_in_the_window(rewrite: bool) -> None:
    def long(n: int, more: str = "") -> Any:
        return says(f"{'It is so. ' * 200}Of {n} [chunk:{n}]{more}.")

    of_c, of_d = (calls(("search", {"query": name})) for name in "CD")
    script = (NAMED, READS[0], long(1), ALL, of_c, long(2), ALL, of_d, long(3, " [chunk:77]"), ALL)
    model = Model(*script, *([says("No."), says("No.")] if rewrite else []), long(1))
    limits, context = {"output_tokens": 2000}, {"rewrite": rewrite, "handoff_tokens": 20_000}

    def answer(path: str, body: dict[str, Any]) -> dict[str, Any]:
        return found(3) if path == "search" else having({"A": 3, "C": 2})(path, body)

    seen = list[bool]()
    for window in (*range(18_000, 36_000, 2_000), 60_000):
        model.sent.clear()
        _, kept = turned(model, on(context=context, limits=limits), answer, window=window, most=16_000)
        for body in model.sent:
            sent = len(json.dumps([body["messages"], body.get("tools")], ensure_ascii=False)) / 2.2
            assert sent + body["max_tokens"] <= window
        seen.append("draft" in [details.get("reason") for _, _, details in marks(kept)])
        assert kept.answer and [one.ref for one in kept.answer.citations] == ["chunk:1", "chunk:2", "chunk:3"]
        if window in (18_000, 60_000):
            assert ("do not hold" in last(model, -1)) == (window == 60_000)  # it is not asked for without the room
    assert any(seen) == rewrite


@pytest.mark.parametrize("name", WINDOWS)
def test_no_request_passes_the_window_however_many_answers_are_put_together(name: str) -> None:
    given, sizes, number = Profile.model_validate(SHIPPED[name]), list[int](), count(1)
    rate, output = given.context.chars_per_token, given.limits.output_tokens

    def greedy(body: dict[str, Any], until: float, piece: Any) -> dict[str, Any]:
        """A new name looked for and an answer of a reply's length by turns, each from a source of its own and with a
        mark that fails; what is asked for without tools is empty as often as not."""
        tokens = round(len(json.dumps([body["messages"], body.get("tools")], ensure_ascii=False)) / rate)
        sizes.append(tokens + body["max_tokens"])
        turn = next(number)
        reply = calls(("search", {"query": f"N{turn}"}))
        if body.get("tool_choice") != "auto":
            if turn % 2:
                raise NO_TEXT
            reply = says("None.")
        elif body["messages"][-1]["role"] == "tool":
            reply = says(f"{'z' * round(output * rate - 60)} [chunk:{turn % 20 + 1}] [chunk:99]")
        message = {"role": "assistant"} | {key: value for key, value in reply["message"].items() if value is not None}
        usage = {"prompt_tokens": tokens, "completion_tokens": round(len(json.dumps(message)) / rate)}
        choice = {"message": message, "finish_reason": reply["finish_reason"]}
        return {"model": "m", "choices": [choice], "usage": usage}

    def answer(path: str, body: dict[str, Any]) -> dict[str, Any]:
        if path == "search":
            return found(20)
        if path == "chunks:facet":
            return lying(90)
        if path != "entities:search":
            return part(200, left=2) | {"scope_size": {"chunks": 3, "documents": 3}, "resolved": []}
        items = [entity(int(body["name"][1:]), body["name"])]
        return {"items": items, "total": 1, "truncated": False, "basis": BASIS}

    kept, client = Kept(), navigation.Navigation(graph(answer))
    [*_] = loop.run(loop.Turn("q", "c", READER, "a@1", given, WINDOWS[name], MOST_TOKENS, greedy, client, kept))
    assert max(sizes) <= WINDOWS[name] and kept.answer and len(kept.answer.citations) > 1
    assert len(kept.answer.text) <= 2 * output * rate  # none goes back that no reply would write whole again


def test_what_was_sent_back_is_not_lost_where_the_turn_ends_without_an_answer() -> None:
    lost = (NAMED, DRAFT, ALL, EMPTY, EMPTY, says("- A [chunk:1]"))  # two replies in a row that are nothing; the notes
    for end, text in ((says("Of A, whole [chunk:1]."), "Of A, whole [chunk:1]."), (EMPTY, "Of A [chunk:1].")):
        _, kept = turned(model := Model(*lost, end), on(), having({"A": 3}))
        assert "# Your draft of the answer\n\nOf A [chunk:1]." in last(model, 6) and "tools" not in model.sent[6]
        assert kept.answer and (kept.answer.text, kept.answer.partial) == (text, True)


def test_a_context_that_is_left_after_that_takes_what_was_sent_back_with_it() -> None:
    script = (NAMED, DRAFT, ALL, MORE, says("- A [chunk:1]"), OF_B, ALL)
    turned(probe := Model(*script), on(), having({"A": 3}))
    room = probe(probe.sent[3])["usage"]["prompt_tokens"] + 60  # which the results of `MORE` pass
    _, kept = turned(model := Model(*script), on(context={"handoff_tokens": room}), having({"A": 3}))
    assert [code for _, code, _ in marks(kept)] == ["again", "handoff"] and kept.answer and kept.answer.text == BOTH
    assert len(model.sent) == len(script)


def test_a_context_that_goes_on_begins_with_what_the_turn_looked_for_and_has_not_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rooms, whole = list[int](), loop.reopening

    def reopening(*args: Any) -> str:
        rooms.append(args[-1])
        return whole(*args)

    monkeypatch.setattr(loop, "reopening", reopening)
    script = (NAMED, READS[0], says("- A [chunk:1]"), DRAFT, ALL, DRAFT)
    known = having({"A": 3, "B": 0})
    turned(probe := Model(*script), on(), known)
    tight = {"handoff_tokens": probe(probe.sent[1])["usage"]["prompt_tokens"] + 60}  # which the second reading passes
    _, kept = turned(model := Model(*script), on(context=tight), known)
    left = told_of(f"- A, {A}: 3", A)
    assert last(model, 3).endswith(f"{prompt.RESUMED}\n\n{left}")
    assert left in last(model, 5) and kept.answer  # which it is told of once more where it answers all the same
    turned(model := Model(*script), on(context=tight | {"look_on": False}), known)
    assert last(model, 3).endswith(prompt.RESUMED) and rooms[1] - rooms[0] == len(left)  # less for the notes


def test_a_draft_that_has_no_room_beside_what_the_answer_needs_is_the_answer_still() -> None:
    long = says(f"Of A [chunk:1]. {'It is so. ' * 880}")
    model = Model(NAMED, long, ALL, EMPTY, EMPTY, says("- A [chunk:1]"), says("Not known."))
    _, kept = turned(model, on(limits={"output_tokens": 4096}), having({"A": 3}), window=20_000)
    assert "It is so" not in last(model, 6) and kept.answer and kept.answer.text.startswith("Of A [chunk:1]. It is so.")


def test_a_look_at_what_is_unread_ends_with_the_turn_and_with_its_time(monkeypatch: pytest.MonkeyPatch) -> None:
    sent = list[tuple[str, Any]]()
    known, now = having({"A": 3, "B": 2}, sent), [0.0]
    monkeypatch.setattr(loop, "clock", lambda: now[0])

    def slow(path: str, body: dict[str, Any]) -> dict[str, Any]:
        now[0] += 1000 if path == "entities:search" else 0
        return known(path, body)

    _, kept = turned(model := Model(NAMED, DRAFT, ALL), on(budget={"seconds": 900}), slow)
    assert [body["name"] for path, body in sent if path == "entities:search"] == ["B"]  # the last that it looked for
    assert model.until[2] == loop.LATE and kept.answer and kept.answer.text == "Of A [chunk:1]."

    class Cancelled(Kept):
        def look(self) -> None:
            if "entities:search" in [path for path, _ in sent]:  # the first of the two is looked up
                raise Stopped
            super().look()

    model, stopped = Model(NAMED, DRAFT, ALL), Cancelled()
    sent.clear()
    with pytest.raises(Stopped):
        turned(model, on(), known, stopped)
    assert [body["name"] for path, body in sent if path == "entities:search"] == ["B"]


@pytest.mark.usefixtures("unsettled")
def test_a_look_that_goes_on_is_written_from_all_that_it_read() -> None:
    model = Model(NAMED, DRAFT, ALL, READS[0], says("Of A, more [chunk:1]."), ALL, says("The answer [chunk:1]."))
    _, kept = turned(model, on(context={"rewrite": True}), having({"A": 3}))
    assert [told for _, _, told in marks(kept)] == [SENT_BACK, SENT_BACK | {"reason": "draft"}]
    assert "Of A, more" in last(model, 6) and kept.answer and kept.answer.text.startswith("The answer")


def test_the_mark_of_a_draft_tells_what_it_cites_and_what_of_it_fails() -> None:
    draft = says("A [chunk:1], B [chunk:9], C (chunk:8).")  # the last a source without its mark, which fails too
    model = Model(NAMED, draft, ALL, READS[0], says("It is so."), ALL, says("A [chunk:1]."))
    _, kept = turned(model, on(context={"rewrite": True}), having({"A": 3}))
    told = {"cited": ["chunk:1"], "failed": 2}  # of both: the second adds no source, so the first is the draft
    assert [one for _, _, one in marks(kept)] == [{"reason": "unfinished"} | told, {"reason": "draft"} | told]


def test_the_mark_of_what_two_replies_come_to_tells_of_both() -> None:
    of_b = calls(("search", {"query": "B"}))
    model = Model(NAMED_A, DRAFT, ALL, of_b, says("Of B [chunk:2]."), ALL, READS[0], says("It is so."), ALL)
    _, kept = turned(model, on(), having({"A": 3, "B": 2}))
    assert [one["cited"] for _, _, one in marks(kept)][:2] == [["chunk:1"], ["chunk:1", "chunk:2"]]


@pytest.mark.usefixtures("unsettled")
def test_what_the_mark_of_a_draft_tells_is_sent_to_no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    def sent() -> str:
        model = Model(NAMED, DRAFT, ALL, READS[0], says("Of A, more [chunk:1]."), ALL, says("The answer [chunk:1]."))
        _, kept = turned(model, on(context={"rewrite": True}), having({"A": 3}))
        assert len(marks(kept)) == 2
        return re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", "", json.dumps(model.sent))  # its last calls bear their time

    now, mark = sent(), loop.Turn.mark
    monkeypatch.setattr(loop.Turn, "mark", lambda turn, usage, code, _: mark(turn, usage, code, {}))
    assert sent() == now


def test_a_budget_that_is_spent_takes_the_answer_as_it_is() -> None:
    for steps, sent in ((4, 2), (5, 2), (6, 4)):  # no call is left for the check, nor for the look after it
        model = Model(NAMED, DRAFT, ALL, says("I look for more."))
        _, kept = turned(model, on(budget={"steps": steps}), having({"A": 3}))
        assert (len(model.sent), kept.usage.calls) == (sent, sent) and kept.answer and not kept.answer.partial
    script = (NAMED, DRAFT, says("- what is said of A"), says("I look for more."))
    turned(probe := Model(*script), on(), having({"A": 3}))
    spent = sum(probe(body)["usage"]["total_tokens"] for body in probe.sent[:2])  # which the check passes
    _, kept = turned(model := Model(*script), on(budget={"tokens": spent + 1}), having({"A": 3}))
    assert len(model.sent) == 3 and kept.answer and kept.answer.text == "Of A [chunk:1]."


def test_a_context_that_has_no_room_for_that_is_left_and_the_next_one_is_told() -> None:
    script = (NAMED, DRAFT, ALL, says("- A [chunk:1]"), DRAFT, ALL, says("Of A, more [chunk:1]."))
    turned(probe := Model(*script), on(), having({"A": 3}))
    room = probe(probe.sent[1])["usage"]["prompt_tokens"] + 20  # which the draft passes
    _, kept = turned(model := Model(*script), on(context={"handoff_tokens": room}), having({"A": 3}))
    assert [code for _, code, _ in marks(kept)] == ["again", "handoff", "again"]
    assert f"- A, {A}: 3" in last(model, 6) and kept.answer and kept.answer.text.startswith("Of A, more")
