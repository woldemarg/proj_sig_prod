"""Where the passages of a turn lie on the map (docs/agent/04 §7.2): what of it a turn that is sent back is told, what
the writer of its answer, and what the stored answer keeps."""

import hashlib
import json
import re
from collections import Counter
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from agenttest import (
    BASIS,
    DOCUMENT,
    READER,
    SHIPPED,
    Kept,
    Model,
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
    valid,
)
from ig_agent import coverage, loop, navigation, prompt
from ig_agent.profile import REPAIR, Profile
from ig_agent.transcript import Covered, ToolStep
from ig_common.http import ApiError

Json = dict[str, Any]
Lies = Callable[[int], list[int]]  # the communities that a passage lies in
ALL = says("None.")
LACKS = says("- who keeps B")
ASKED = "Who keeps A and B?"
UNOPENED = prompt.UNOPENED.partition("\n")[0]


def community(number: int, chunks: int, title: str | None) -> Json:
    about = {"ref": f"community:{number}", "level": 1, "size": 90, "title": title, "top_terms": ["one", "two", "six"]}
    return about | {"chunks": chunks, "share": 0.5, "of_item": 0.1}


def placing(lies: Lies, sent: list[Json] | None = None, page: int = 100) -> Callable[[str, Json], Json]:
    """Navigation over passages of which `lies` tells the communities, a facet's answer in pages."""

    def answer(path: str, body: Json) -> Json:
        if path == "chunks:facet":
            if sent is not None:
                sent.append(body)
            [clause] = body["scope"]["all"]
            within = Counter(of for ref in clause["in"] for of in lies(int(ref.removeprefix("chunk:"))))
            at = int(body.get("cursor") or 0)
            items = [community(of, n, None if of == 9 else f"Part {of}") for of, n in within.most_common()]
            left = str(at + page) if at + page < len(items) else None
            told = {"items": items[at : at + page], "total": len(items), "truncated": bool(left), "next_cursor": left}
            told |= {"scope_size": {"documents": 1, "chunks": len(clause["in"])}, "resolved": [], "basis": BASIS}
            valid("navigation", "FacetResponse", told)
            return told
        if path == "search":
            return found(0, results=[hit(n) for n in map(int, body["query"].split())])
        if path == "entities:search":
            return {"items": [], "total": 0, "truncated": False, "basis": BASIS}
        if "refs" in body:
            return part(*(int(ref.removeprefix("chunk:")) for ref in body["refs"]), left=0)
        return part(left=0)

    return answer


def search(*chunks: int) -> tuple[str, Json]:
    return "search", {"query": " ".join(map(str, chunks)), "k": 50}


def read(*chunks: int) -> tuple[str, Json]:
    return "read", {"refs": [f"chunk:{one}" for one in chunks]}


def on(name: str = "window-200k", **changed: Any) -> Profile:
    return profile(name, context={"look_on": True, "rewrite": False} | changed.pop("context", {}), **changed)


def last(model: Model, request: int) -> str:
    return str(model.sent[request]["messages"][-1]["content"])


def tens(chunk: int) -> list[int]:
    """Passages 10 to 19 lie in community 1, those of the twenties in 2, and so on."""
    return [chunk // 10]


WIDE = search(*range(10, 16), *range(20, 26), *range(30, 36))


def test_the_passages_of_a_long_turn_are_counted_whole_and_each_in_all_its_communities() -> None:
    def lies(chunk: int) -> list[int]:
        return [1 + chunk % 7, 50 + chunk % 2]

    sent = list[Json]()
    client = navigation.Navigation(graph(placing(lies, sent, page=4)))
    areas = coverage.covers(client, "c", READER, {f"chunk:{n}": n <= 90 for n in range(1, 451)})
    listed, read = (Counter(of for n in range(1, most) for of in lies(n)) for most in (451, 91))
    assert {one.ref: (one.listed, one.read) for one in areas} == {
        f"community:{of}": (count, read[of]) for of, count in listed.items()
    }
    assert [one.listed for one in areas] == sorted((one.listed for one in areas), reverse=True)
    clauses = {tuple(one["scope"]["all"][0]["in"]) for one in sent}
    assert sorted(map(len, clauses)) == [90, 160, 200]  # those read, and the others in two, each in its pages
    assert len(sent) == 9 and {one["level"] for one in sent} == {1}
    few = coverage.covers(client, "c", READER, {"chunk:2": True, "chunk:1": False, "chunk:3": False})
    assert few[0].ref == "community:51" and few[0].read == 0  # of two of them, though nothing was read there


def test_a_passage_that_was_retired_since_is_left_out_of_the_count() -> None:
    gone = {"chunk:12", "chunk:20"}

    def answer(path: str, body: Json) -> Json:
        if lost := sorted(gone.intersection(body["scope"]["all"][0]["in"])):
            raise ApiError("not_found", "no such passage", {"refs": lost})
        return placing(tens, sent)(path, body)

    sent = list[Json]()
    client = navigation.Navigation(graph(answer))
    passages = {"chunk:11": False, "chunk:12": True, "chunk:20": False, "chunk:21": False}  # the one that was read too
    areas = coverage.covers(client, "c", READER, passages)
    assert [(one.ref, one.listed, one.read) for one in areas] == [("community:1", 1, 0), ("community:2", 1, 0)]
    assert [one["scope"] for one in sent] == [{"all": [{"in": ["chunk:11", "chunk:21"]}]}]  # and none for no passage
    for failure in ApiError("not_found", "no such corpus"), ApiError("conflict", "no", {"refs": [*passages]}):

        def fails(path: str, body: Json, failure: ApiError = failure) -> Json:
            raise failure

        with pytest.raises(ApiError):  # another failure, whatever it names
            coverage.covers(navigation.Navigation(graph(fails)), "c", READER, passages)


def area(number: int, listed: int, read: int = 0) -> Covered:
    return Covered(ref=f"community:{number}", title=f"Part {number}", listed=listed, read=read)


def test_a_community_is_unopened_where_much_was_listed_of_it_and_nothing_read() -> None:
    def told(total: int, *areas: Covered) -> list[int]:
        return [int(one.ref.removeprefix("community:")) for one in coverage.unopened([*areas], total)]

    assert told(20, area(1, 9, 1), area(2, 4), area(3, 3)) == [2]  # a fifth of what was listed, and not under four
    assert told(21, area(2, 4)) == [] and told(5, area(3, 3)) == []
    assert told(20, *(area(n, 5) for n in range(1, 6))) == [1, 2, 3]  # the first of them, at once


def test_a_draft_that_goes_back_is_told_of_the_communities_that_it_passed_over() -> None:
    model = Model(calls(WIDE), calls(read(10, 11)), says("A [chunk:10]."), LACKS, says("A [chunk:10]. B: none."), ALL)
    _, kept = turned(model, on(), placing(tens), question=ASKED)
    places = "\n".join(f'- Part {n}, {{"all": [{{"in": ["community:{n}"]}}]}}: 6' for n in (2, 3))
    lacking = prompt.LACKING.format(parts="- who keeps B")
    unopened = prompt.UNOPENED.format(places=places)
    assert last(model, 4) == prompt.UNFINISHED.format(left=f"{lacking}\n\n{unopened}")
    [(_, code, details)] = marks(kept)
    assert code == "again" and details["unopened"] == ["community:2", "community:3"]


def test_it_is_told_of_them_once_in_a_turn() -> None:
    lacks, draft = says("- who keeps B\n- who keeps C"), says("A [chunk:10].")
    model = Model(calls(WIDE), calls(read(10)), draft, lacks, calls(search(40)), draft, LACKS, draft, ALL)
    _, kept = turned(model, on(), placing(tens), question=f"{ASKED} And who keeps C?")
    first, second = (details for _, _, details in marks(kept))
    assert "unopened" in first and "unopened" not in second
    said = [one["content"] for one in model.sent[7]["messages"] if one["role"] == "user"]
    assert [UNOPENED in one for one in said] == [False, True, False]


def test_a_mark_names_what_the_model_was_told_of_and_no_more(monkeypatch: pytest.MonkeyPatch) -> None:
    draft, noted = says("A [chunk:10]."), says("- A [chunk:10]")
    script = calls(WIDE), calls(read(10)), draft, LACKS, noted, draft, ALL
    turned(probe := Model(*script), on(), placing(tens), question=ASKED)
    full, ways = probe(probe.sent[2])["usage"]["prompt_tokens"], set[str]()  # which the draft passes
    for most in range(full + 40, full + 60):
        given = on(context={"handoff_tokens": most})
        _, kept = turned(model := Model(*script), given, placing(tens), question=ASKED)
        told = [code for _, code, details in marks(kept) if "unopened" in details]
        assert told == [marks(kept)[-1][1]]  # the hand-off where there is one, else the draft's
        assert [n for n, one in enumerate(model.sent) if UNOPENED in str(one)][0] == (5 if told == ["handoff"] else 4)
        ways |= {*told}
    assert ways == {"again", "handoff"}

    now = [0.0]
    monkeypatch.setattr(loop, "clock", lambda: now[0])

    counts = []
    for late in ("entities:search", "chunks:facet"):  # as the draft is checked, or as its communities are counted
        sent = list[Json]()

        def slow(path: str, body: Json, late: str = late, sent: list[Json] = sent) -> Json:
            now[0] += 1000 if path == late else 0
            return placing(tens, sent)(path, body)

        model = Model(calls(WIDE), calls(read(10)), draft, LACKS, draft)
        _, kept = turned(model, on(budget={"seconds": 900}), slow, question=ASKED)
        counts.append(len(sent))
        assert [(code, "unopened" in told) for _, code, told in marks(kept)] == [("again", False), ("budget", False)]
        assert not any(UNOPENED in str(one) for one in model.sent)
    assert counts == [2, 3]  # what the turn opened with and what it ends with; the draft's only while time is left


def test_a_request_goes_until_a_budget_has_ended_or_its_context_is_full() -> None:
    def due(size: int, over: str | None = None) -> str:
        of: Any = SimpleNamespace(over=lambda usage: over, profile=on(context={"handoff_tokens": 20_000}))
        return loop.Turn.due(of, loop.Usage(), size)

    assert [due(20_000), due(20_001), due(20_001, "seconds")] == ["", "handoff", "budget"]


def test_nor_twice_over_its_contexts() -> None:
    wide, draft, noted = [calls(WIDE), calls(read(10))], says("A [chunk:10]."), says("- A [chunk:10]")
    lacks, asked = says("- who keeps B\n- who keeps C"), f"{ASKED} And who keeps C?"
    for script, tight, codes in (
        ([*wide, noted, draft, LACKS, draft, ALL], 1, ["handoff", "again"]),
        ([*wide, draft, lacks, calls(search(40)), noted, draft, LACKS, draft, ALL], 4, ["again", "handoff", "again"]),
    ):
        turned(probe := Model(*script), on(), placing(tens), question=asked)
        most = {"handoff_tokens": probe(probe.sent[tight])["usage"]["prompt_tokens"] + 20}
        _, kept = turned(Model(*script), on(context=most), placing(tens), question=asked)
        assert [code for _, code, _ in marks(kept)] == codes
        assert ["unopened" in details for _, _, details in marks(kept)] == [True] + [False] * (len(codes) - 1)


def test_a_passage_that_was_read_stays_so_where_a_later_search_lists_it() -> None:
    again = calls(search(10, 20, 40))
    model = Model(calls(search(10, 11, 20)), calls(read(10, 20)), again, says("A [chunk:10]."), ALL)
    _, kept = turned(model, on(), placing(tens), question=ASKED)
    assert kept.answer and {one.ref: (one.listed, one.read) for one in kept.answer.coverage} == {
        "community:1": (2, 1), "community:2": (1, 1), "community:4": (1, 0),
    }  # fmt: skip


def test_no_draft_goes_back_for_a_community_alone() -> None:
    model = Model(calls(WIDE), calls(read(10)), says("A [chunk:10]."), ALL)
    _, kept = turned(model, on(), placing(tens), question=ASKED)
    assert len(model.sent) == 4 and not marks(kept) and kept.answer and kept.answer.text == "A [chunk:10]."


def test_a_turn_about_one_thing_is_told_of_no_community() -> None:
    near = search(*range(10, 20), *range(20, 24))  # one other community, and two are no wide question
    for draft in says("A [chunk:10]."), says("A [chunk:10] [chunk:20]."):  # also where it cites what was only listed
        model = Model(calls(near), calls(read(10)), draft, LACKS, draft, ALL)
        _, kept = turned(model, on(), placing(tens), question=ASKED)
        assert UNOPENED not in last(model, 4) and "unopened" not in marks(kept)[0][2]


def test_a_document_that_a_draft_cites_stands_for_what_was_read_of_it() -> None:
    def answer(path: str, body: Json) -> Json:
        if body.get("refs") == ["chunk:12", "chunk:30"]:  # the second of which has no room
            return part(12, left=1)
        return placing(tens)(path, body)

    def told(draft: str, *chunks: int, then: tuple[int, ...] = ()) -> bool:
        listed = search(*range(10, 16), *range(20, 26), 30)
        reads = [calls(read(*some)) for some in (chunks, then) if some]
        model = Model(calls(listed), *reads, says(draft), LACKS, says(draft), ALL)
        turned(model, on(), answer, question=ASKED)
        return UNOPENED in last(model, 3 + len(reads))

    assert told("A [chunk:10] [chunk:30].", 10, 30) and not told("A [chunk:10].", 10, 30)
    assert told(f"A [{DOCUMENT['ref']}].", 10, 30)  # of which passages of two communities were read
    assert not told(f"A [{DOCUMENT['ref']}].", 10)  # and what was listed of it alone is not
    assert told(f"A [{DOCUMENT['ref']}].", 10, 30, then=(12, 30))  # also where a later result names it alone


REWRITES = {"rewrite": True}


@pytest.mark.usefixtures("unsettled")
def test_the_writer_of_an_answer_is_told_where_its_passages_lie() -> None:
    model = Model(calls(WIDE), calls(read(10, 11, 20)), says("A [chunk:10]."), ALL, says("A, whole [chunk:10]."))
    _, kept = turned(model, on(context=REWRITES), placing(tens, sent := list[Json]()), question=ASKED)
    assert len(sent) == 2  # those read and the others, once for the writer and the answer
    block = coverage.standing([area(1, 6, 2), area(2, 6, 1), area(3, 6)], [area(3, 6)])
    assert block in last(model, 4) and "Part 1 (2), Part 2 (1)" in block and "Part 3 (6)" in block
    assert last(model, 4).index("# The passages that you have read") < last(model, 4).index(block)
    assert kept.answer and [(one.ref, one.listed, one.read) for one in kept.answer.coverage] == [
        ("community:1", 6, 2), ("community:2", 6, 1), ("community:3", 6, 0),
    ]  # fmt: skip
    assert not re.search(r"community:\d", block)  # it names places, and a reference there would be taken for a source
    valid("agent", "Answer", kept.answer.model_dump(mode="json"))


def test_a_draft_that_is_the_answer_keeps_where_its_passages_lie_and_nobody_is_told() -> None:
    model = Model(calls(WIDE), calls(read(10, 11, 20)), says("A [chunk:10]."), ALL)
    _, kept = turned(model, on(context=REWRITES), placing(tens), question=ASKED)
    assert len(model.sent) == 4 and not any(prompt.PLACED in str(one) for one in model.sent)
    assert kept.answer and [(one.ref, one.listed, one.read) for one in kept.answer.coverage] == [
        ("community:1", 6, 2), ("community:2", 6, 1), ("community:3", 6, 0),
    ]  # fmt: skip


@pytest.mark.parametrize("taken", [(10, 11), (10, 20)])  # with one left unopened, and two read
@pytest.mark.usefixtures("unsettled")
def test_what_lies_in_two_communities_needs_no_word_of_where(taken: tuple[int, ...]) -> None:
    near = calls(search(*range(10, 16), *range(20, 26)))
    model = Model(near, calls(read(*taken)), says("A [chunk:10]."), ALL, says("A, whole [chunk:10]."))
    _, kept = turned(model, on(context=REWRITES), placing(tens), question=ASKED)
    assert prompt.PLACED not in last(model, 4) and kept.answer and len(kept.answer.coverage) == 2


def test_the_block_names_the_largest_communities_and_counts_the_others() -> None:
    long = "A long title of a part " * 9
    areas = [Covered(ref=f"community:{n}", title=long, listed=90, read=n) for n in range(1, 20)]
    block = coverage.standing(areas, [area(n, 9) for n in range(20, 23)])
    assert "and 13 more" in block and len(block) <= coverage.PLACES
    assert block.index("(19)") < block.index("(14)") and "(13)" not in block
    untitled = [area(1, 5, 2), area(2, 5, 1), Covered(ref="community:9", title=None, listed=5, read=1)]
    assert "community" in coverage.standing(untitled, []) and "None" not in coverage.standing(untitled, [])


def test_an_answer_at_a_budget_s_end_is_told_of_it_too() -> None:
    model = Model(calls(WIDE), calls(read(10, 20)), says("A [chunk:10]."), says("A [chunk:10]."))
    _, kept = turned(model, on(budget={"steps": 4}), placing(tens), question=ASKED)
    assert kept.answer and kept.answer.partial and prompt.PLACED in last(model, -1)


def test_and_where_it_has_the_notes_of_what_it_read_alone() -> None:
    notes, draft = says("- A [chunk:10]"), says("A [chunk:10].")
    script = calls(WIDE), calls(read(10, 20)), notes, calls(search(40)), draft, draft
    turned(probe := Model(*script), on(), placing(tens), question=ASKED)
    tight = {"handoff_tokens": probe(probe.sent[1])["usage"]["prompt_tokens"] + 20}
    _, kept = turned(model := Model(*script), on(context=tight, budget={"steps": 6}), placing(tens), question=ASKED)
    assert [code for _, code, _ in marks(kept)] == ["handoff", "budget"] and len(model.sent) == 6
    assert prompt.PLACED in last(model, 5) and "# The passages" not in last(model, 5)


@pytest.mark.usefixtures("unsettled")
def test_the_block_has_its_room_in_the_window() -> None:
    script = calls(WIDE), calls(read(10, 11, 20)), says("A [chunk:10]."), ALL, says("A, whole [chunk:10].")
    given = on(context=REWRITES, limits={"output_tokens": 4000})

    def whole(window: int) -> bool:
        turned(model := Model(*script), given, placing(tens), question=ASKED, window=window)
        return len(model.sent) == 5

    turned(probe := Model(*script), given, placing(tens), question=ASKED)
    said, each = last(probe, 4), given.context.chars_per_token
    block = said[said.index(prompt.PLACED) : said.index("# Your draft")]
    least = 2 * 4000 + round((loop.fixed(given) + len(said) + REPAIR) / each)
    assert whole(least + 10) and not whole(least + 10 - round(len(block) / each))


def test_it_stays_where_the_draft_has_no_room() -> None:
    long = says("A [chunk:10]. " + "It is so. " * 700)
    script = (
        calls(WIDE),
        calls(read(10, 20)),
        long,
        LACKS,
        calls(search(40)),
        says("- B [chunk:40]"),
        says("B [chunk:20]."),
    )
    given = on(budget={"steps": 7}, limits={"output_tokens": 4000})
    turned(probe := Model(*script), given, placing(tens), question=ASKED)
    assert "# Your draft" in last(probe, 6) and prompt.PLACED in last(probe, 6)
    each = given.context.chars_per_token
    window = 2 * 4000 + round((loop.fixed(given) + len(last(probe, 6)) + REPAIR) / each) - 1000
    turned(model := Model(*script), given, placing(tens), question=ASKED, window=window)
    assert "# Your draft" not in last(model, 6) and prompt.PLACED in last(model, 6)


def test_a_context_that_goes_on_is_told_of_what_lies_unopened() -> None:
    script = calls(WIDE), calls(read(10)), says("- A [chunk:10]"), says("A [chunk:10]."), ALL
    turned(probe := Model(*script), on(), placing(tens), question=ASKED)
    tight = {"handoff_tokens": probe(probe.sent[1])["usage"]["prompt_tokens"] + 20}
    _, kept = turned(model := Model(*script), on(context=tight), placing(tens), question=ASKED)
    [handoff] = [details for _, code, details in marks(kept) if code == "handoff"]
    assert handoff["unopened"] == ["community:2", "community:3"]
    assert last(model, 3).endswith(prompt.UNOPENED.format(places="\n".join(
        f'- Part {n}, {{"all": [{{"in": ["community:{n}"]}}]}}: 6' for n in (2, 3)
    )))  # fmt: skip


def test_what_it_is_told_of_them_leaves_its_notes_so_much_less_room(monkeypatch: pytest.MonkeyPatch) -> None:
    rooms, whole = list[int](), loop.reopening

    def reopening(*args: Any) -> str:
        rooms.append(args[-1])
        return whole(*args)

    monkeypatch.setattr(loop, "reopening", reopening)
    script = calls(WIDE), calls(read(10)), says("- A [chunk:10]"), says("A [chunk:10]."), ALL
    turned(probe := Model(*script), on(), placing(tens), question=ASKED)
    tight = {"handoff_tokens": probe(probe.sent[1])["usage"]["prompt_tokens"] + 20}
    for lies in tens, lambda _: []:  # the second corpus has no map yet
        turned(model := Model(*script), on(context=tight), placing(lies), question=ASKED)
        said = last(model, 3).partition(UNOPENED)
        rooms.append(len("".join(said[1:])))
    assert rooms[1] and not rooms[3] and rooms[2] - rooms[0] == rooms[1]


def test_an_answer_does_not_wait_for_a_navigation_that_fails() -> None:
    asked = list[str]()

    class Fails(navigation.Navigation):
        def ask(self, corpus: str, reader: navigation.Reader, path: str, *args: Any, **more: Any) -> Json:
            asked.append(path)
            if path == "chunks:facet":
                raise ApiError("dependency_unavailable", "gone", retryable=True)
            return super().ask(corpus, reader, path, *args, **more)

    client = Fails(graph(placing(tens)))
    passages = {"chunk:10": True, "chunk:20": False}
    with pytest.raises(ApiError):
        coverage.covers(client, "c", READER, passages)
    model = Model(calls(WIDE), calls(read(10)), says("A [chunk:10]."), LACKS, says("A [chunk:10]."), ALL)
    asked.clear()
    store = Kept()
    [*_] = loop.run(loop.Turn(ASKED, "c", READER, "a@1", on(), 200_000, 16_384, model, client, store))
    assert store.answer and store.answer.coverage == [] and asked.count("chunks:facet") == 1
    near = {"nearest_chars": SHIPPED["window-200k"]["context"]["nearest_chars"]}
    model, store = Model(says("A [chunk:10].")), Kept()
    asked.clear()
    [*_] = loop.run(loop.Turn("10 20", "c", READER, "a@1", on(context=near), 200_000, 16_384, model, client, store))
    assert store.answer and last(model, 0).endswith(prompt.BEYOND) and "these communities" not in last(model, 0)
    assert store.answer.coverage == [] and asked.count("chunks:facet") == 1  # nor at the turn's end for the same again


def test_a_profile_without_the_map_asks_for_nothing_and_says_nothing_of_it() -> None:
    sent = list[Json]()
    model = Model(calls(WIDE), calls(read(10, 20)), says("A [chunk:10]."), LACKS, says("A [chunk:10]."), ALL)
    given = on("window-32k", context=REWRITES)
    _, kept = turned(model, given, placing(tens, sent), question=ASKED, window=32_000)
    assert not sent and kept.answer and kept.answer.coverage == []
    assert not any(UNOPENED in str(one) or prompt.PLACED in str(one) for one in model.sent)


@pytest.mark.usefixtures("unsettled")
def test_a_profile_without_the_map_sends_the_bytes_that_it_sent_before_the_count() -> None:
    """Taken on the build before `coverage`, but for the word on how much to reason, which a second writing has since. A
    wording that `window-32k` is sent changes it too: if that is what was meant to change, take it anew."""
    near, draft, sent = [calls(WIDE), calls(read(10, 20))], says("A [chunk:10]."), list[Json]()
    back = [*near, draft, LACKS, calls(search(40)), draft, ALL]  # a draft goes back, and is written again at the end
    probe = Model(*back)
    turned(probe, on("window-32k"), placing(tens), question=ASKED, window=32_000)
    full = {"handoff_tokens": probe(probe.sent[1])["usage"]["prompt_tokens"] + 20}
    over = [*near, says("- A [chunk:10]"), draft, LACKS, draft, ALL]
    for script, context, codes in ((back, REWRITES, {"again"}), (over, full, {"handoff", "again"})):
        model = Model(*script)
        _, kept = turned(model, on("window-32k", context=context), placing(tens), question=ASKED, window=32_000)
        assert kept.answer and {code for _, code, _ in marks(kept)} == codes
        sent += [{key: of for key, of in one.items() if key != "effort"} for one in model.sent]
    said = re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", "then", json.dumps(sent, sort_keys=True))  # when a tool was called
    assert (
        hashlib.sha256(said.encode()).hexdigest() == "a439d6869dd01775262b5e5d8a2079774ad0712f5e468def2aa4acd8ca5a29f9"
    )


@pytest.mark.usefixtures("unsettled")
def test_a_community_that_an_answer_names_is_no_citation() -> None:
    said = "I read Part 1 (2) and Part 2 (1), and not Part 3 (6) [chunk:10]."
    model = Model(calls(WIDE), calls(read(10, 11, 20)), says("A [chunk:10]."), ALL, says(said))
    _, kept = turned(model, on(context=REWRITES), placing(tens), question=ASKED)
    assert kept.answer and kept.answer.text == said and kept.answer.grounded
    assert [one.ref for one in kept.answer.citations] == ["chunk:10"]


def test_a_turn_that_opens_with_passages_is_told_where_they_lie() -> None:
    def answer(path: str, body: Json) -> Json:
        if path == "search":
            return found(0, results=[hit(n) for n in (10, 11, 20)])
        return placing(tens)(path, body)

    nearest = {"nearest_chars": SHIPPED["window-200k"]["context"]["nearest_chars"]}
    model = Model(says("A [chunk:10]."))
    _, kept = turned(model, on(context=nearest), answer, question=ASKED)
    steps = [one for one in kept.steps if isinstance(one, ToolStep)]
    assert [(one.tool, one.call) for one in steps] == [("map", 0), ("search", 0), ("read", 0), ("facet", 0)]
    scope = {"all": [{"in": ["chunk:10", "chunk:11", "chunk:20"]}]}
    assert steps[3].input == {"scope": scope, "by": "community", "level": 1, "limit": coverage.LYING}
    line = prompt.LIE.format(places="community:1 Part 1 (2); community:2 Part 2 (1)")
    assert last(model, 0).endswith(f"{line}\n\n{prompt.BEYOND}")
    assert {"community:1", "community:2"} <= {one.ref for one in kept.refs()}  # so that an answer may cite one
    assert "`find_nodes`" in prompt.BEYOND and "`map`" in prompt.BEYOND
    assert kept.answer and [(one.listed, one.read) for one in kept.answer.coverage] == [(2, 2), (1, 1)]


def test_what_a_turn_opens_with_keeps_to_its_room() -> None:
    nearest = SHIPPED["window-200k"]["context"]["nearest_chars"]

    def taken(around: int) -> int:
        def answer(path: str, body: Json) -> Json:
            if path == "search":
                return found(0, results=[hit(n) for n in range(1, 21)])
            if path == "chunks:read":
                return extract("x" * (body["max_chars"] + around)) | {"truncated": True}
            return lying(11)

        turned(model := Model(says("A.")), on(context={"nearest_chars": nearest}), answer, question=ASKED)
        return len(last(model, 0)) - last(model, 0).index("# The passages nearest")

    assert max(map(taken, range(0, 2000, 50))) <= nearest  # with what stands around a text, up to what its room holds
