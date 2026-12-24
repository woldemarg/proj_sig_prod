"""The generation step (06 §7.5 steps 2 to 5; plan WP8.4, decision 24) against a gateway that answers as the gateway's
contract says. A valid answer is stored `fresh`, its links as the node references their numbers stand for; an invalid or
cut-off one is repaired once; two invalid ones are `failed`; a refusal is `failed` without a repair; the closing lines
never reach a `delta`, however the answer is cut; an answer whose sentences end in abbreviations is valid; the context
stays within the profile's input bound; links outside the list are refused, and an answer without links is valid; a
passport that moved on while the model wrote stores the summary `stale` when its members shifted. Under the prompt's
version 2 (PL-102) a community's largest children are its parts, named by their terms and numbered before its bridges,
its passages are its parts' chunks in turn, each once, then its own, and a passage below the floor of words is passed
over, the longest kept when every one is; a profile without `context.children` keeps version 1's context. An answer
in another script than most of the passages placed in the prompt is repaired once, stating the miss, unless the
profile names a language other than the passages' or the passages are tied (D-2)."""

import datetime as dt
import random
import re
import time
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from descriptiontest import (
    ANSWER,
    BODY,
    COOLDOWN,
    DEMO,
    LEASE,
    REJECTED,
    SIZE,
    SOURCED,
    USAGE,
    Chat,
    asked,
    described,
    detected,
    grown,
    key,
    prepared,
    ready,
    row,
    summary,
)
from descriptiontest import (
    SUMMARY as CONFIG,
)
from fastapi.responses import Response
from graphtest import schedule
from ig_common import gateway
from ig_description import communities, concepts, generate, passport, summaries
from ig_llm_gateway import stub
from pgtest import connect, held, needs_database, rows
from psycopg.types.json import Jsonb

RATIO = CONFIG["context"]["chars_per_token"]  # the default summary profile's


@pytest.mark.parametrize(
    "answer",
    [
        ANSWER,
        f"{BODY}**Title:** One subject\n**Links:** 1",
        f"{BODY}  title: One subject\r\n  LINKS: 1, 2",
        f"{BODY.rstrip()}\nTitle: One subject\nLinks:",
        f"{BODY}### Title: One subject\nLinks: none\nThat is all.",
        f"{BODY}LinKs: 1\nTitle: One subject\nLinks: 1",  # a look-alike `Links` line is body, as `valid` reads it
    ],
)
def test_the_closing_lines_never_reach_a_delta_however_the_answer_is_cut(answer: str) -> None:
    body = answer[: generate.LINE.search(answer).start()]  # type: ignore[union-attr]
    draw = random.Random(answer)
    cuts = [[answer[:i], answer[i:]] for i in range(len(answer) + 1)] + [list(answer)]
    cuts += [
        [answer[i:j] for i, j in zip([0, *c], [*c, len(answer)], strict=True)]
        for c in (sorted(draw.sample(range(len(answer)), 9)) for _ in range(200))
    ]
    for pieces in cuts:
        split = generate.Split()
        assert "".join(split.feed(p) for p in pieces) == body


def test_a_body_line_goes_out_as_it_comes_and_a_line_is_held_only_while_it_may_still_close() -> None:
    split = generate.Split()
    pieces = ["They share", " one subject.", "\nTi", "me passes.", "\nLinK", "s: 1", "\n**Li", "nks:", " 1"]
    sent = ["They share", " one subject.", "\n", "Time passes.", "\nLinK", "s: 1", "\n", "", ""]
    assert [split.feed(p) for p in pieces] == sent  # a look-alike letter can make no closing line, so it goes at once


@pytest.mark.parametrize(
    ("text", "finish", "found"),
    [
        (ANSWER, "stop", ("One subject", BODY.strip(), [1])),
        (f"{BODY}Title: One subject\nLinks: 2, 1, 2", "stop", ("One subject", BODY.strip(), [2, 1])),
        (f"{BODY}Title: One subject\nLinks:", "stop", ("One subject", BODY.strip(), [])),
        (f"{BODY}Title: One subject\nLinks: none", "stop", ("One subject", BODY.strip(), [])),
        (f"{BODY}**Title:** One subject**\n**Links:** [1]", "stop", ("One subject", BODY.strip(), [1])),
        (f"{BODY}Title: One subject\r\nLinks: 1\r\n", "stop", ("One subject", BODY.strip(), [1])),
        (ANSWER, "length", "cut off"),
        (f"{BODY}Links: 1", "stop", "no `Title:`"),
        (f"{BODY}Title:  \nLinks: 1", "stop", "no `Title:`"),
        (f"{BODY}Title:\r\nLinks: 1", "stop", "no `Title:`"),
        (f"{BODY}Title: One subject\nLinKs: 1", "stop", "no `Links:`"),  # the Kelvin sign lowers to k
        (f"{BODY}Title: One subject", "stop", "no `Links:`"),
        (f"{BODY}Title: One subject\nLinks: 1, 3", "stop", "names [3]"),
        (f"{BODY}Title: One subject\nLinks: 0", "stop", "names [0]"),
        ("Short.\nTitle: One subject\nLinks: 1", "stop", "6 characters"),
        (f"{BODY * 20}Title: One subject\nLinks: 1", "stop", "characters, not 20 to 600"),
    ],
)
def test_an_answer_is_valid_with_a_title_a_body_within_its_bounds_and_links_from_the_list(
    text: str, finish: str, found: tuple[str, str, list[int]] | str
) -> None:
    if isinstance(found, str):
        with pytest.raises(generate.Invalid, match=found.replace("[", r"\[").replace("]", r"\]")):
            generate.valid(text, finish, 2, [20, 600])
    else:
        assert generate.valid(text, finish, 2, [20, 600]) == found


@pytest.mark.parametrize("letter", ["a", "ж", "語"])
def test_the_passages_are_cut_to_an_equal_share_so_that_the_request_stays_within_its_bound(letter: str) -> None:
    prompt = CONFIG["prompt"]
    fields = {"terms": "a, b", "entities": "c", "parts": "none", "neighbours": "1. d"}
    for passages in ([letter * 50_000] * 6, [letter * 10, letter * 90_000, letter * 300]):
        messages = generate.composed(prompt, fields, passages, 2000, RATIO)
        assert sum(generate.tokens(m["content"], RATIO) for m in messages) <= 2000
        user = messages[1]["content"]
        assert all(f"[{n}] {letter}" in user for n in range(1, len(passages) + 1))  # every passage keeps a share
    short = ["one passage", "another"]
    user = generate.composed(prompt, fields, short, 2000, RATIO)[1]["content"]
    assert "[1] one passage\n\n[2] another" in user  # within the bound, nothing is cut


def test_a_cyrillic_and_a_latin_text_of_one_length_are_estimated_and_cut_alike() -> None:
    assert RATIO == 2.2 and generate.tokens("ж" * 23, RATIO) == generate.tokens("a" * 23, RATIO) == 11  # rounded up
    assert generate.tokens("a" * 23, 1.0) == 23  # the ratio given
    assert generate.tokens("ж" * 10_285, RATIO) >= 4_595  # not below the route's count of Ukrainian passages (PL-114)
    fields = {"terms": "a, b", "entities": "c", "parts": "none", "neighbours": "1. d"}
    empty = sum(
        generate.tokens(m["content"], RATIO) for m in generate.composed(CONFIG["prompt"], fields, [""], 10**6, RATIO)
    )
    for length, count, bound in ((50_000, 6, 2000), (200, 1, empty + 50)):  # one bound: Cyrillic passages keep as
        kept = {}  # many characters as Latin ones, long or short
        for letter in ("a", "ж"):
            user = generate.composed(CONFIG["prompt"], fields, [letter * length] * count, bound, RATIO)[1]["content"]
            kept[letter] = [len(run) for run in re.findall(rf"\[\d\] ({letter}+)", user)]
        assert kept["a"] == kept["ж"] and len(kept["a"]) == count and 0 < min(kept["a"]) < length


def test_once_the_passages_are_spent_the_fields_are_cut_from_their_ends_for_the_request_and_its_repair() -> None:
    prompt = CONFIG["prompt"]
    repair = prompt | {"user": prompt["user"] + "\n\n{repair}"}
    fields = {  # the profile's caps: terms, names and the 6 part and 16 neighbour labels of 100 characters each
        "terms": ", ".join(["語" * 100] * 8),
        "entities": ", ".join(["語" * 100] * 5),
        "parts": "\n".join(f"{n}. {'語' * 100}" for n in range(1, 7)),
        "neighbours": "\n".join(f"{n}. {'語' * 100}" for n in range(1, 17)),
    }
    for template, more in ((prompt, {}), (repair, {"repair": "It has no `Title:` line with a title."})):
        messages = generate.composed(template, fields | more, ["語" * 5000] * 3, 800, RATIO)  # below what the caps hold
        assert sum(generate.tokens(m["content"], RATIO) for m in messages) <= 800
        user = messages[1]["content"]
        assert fields["terms"] not in user and f"Terms: {'語' * 100}, 語" in user  # the longest is cut from its end
        assert all(user.count(text) == 1 for text in more.values())  # a field within the share stays whole


V1 = CONFIG | {"context": {k: v for k, v in CONFIG["context"].items() if k not in ("children", "min_words")}}
LONG = "UPDATE ingestion.chunks SET text = 'passage ' || chunk_id || ' ' || repeat('word ', 30)"  # above the floor


def lengthened(url: str) -> None:
    """Every chunk's text long enough for the profile's floor of words, and its own."""
    with connect(url) as admin:
        admin.execute(LONG)


def generated(
    url: str, node: str, profile: tuple[str, dict[str, Any]], token: dt.datetime, ask: generate.Ask, **given: Any
) -> str | None:
    with connect(url, "description") as conn:
        return generate.generate(conn, "c", node, token, profile, ask, "prewarm", **given)


@needs_database
def test_a_valid_answer_is_stored_fresh_with_its_links_as_the_node_references_of_its_numbers(
    url: str, growth: str
) -> None:
    node, profile, token = prepared(url)
    lengthened(url)
    id_ = key(node)
    pairs = rows(url, "SELECT concept_lo, concept_hi, weight FROM graph_api.concept_related_v1")
    by_weight = sorted((-w, hi if lo == id_ else lo) for lo, hi, w in pairs if id_ in (lo, hi))
    related = [f"concept:{c}" for _, c in by_weight][: CONFIG["context"]["neighbours"]]
    assert len(related) > 2
    summary(url, related[1], [1])
    with connect(url) as admin:  # the heaviest neighbour without a passport, the next with a long summary's title
        admin.execute("DELETE FROM description.passports WHERE node_ref = %s", (related[0],))
        admin.execute("UPDATE description.summaries SET title = repeat('T', 300) WHERE node_ref = %s", (related[1],))
    chat = Chat((ANSWER.replace("Links: 1", "Links: 2"), "stop"))
    assert generated(url, node, profile, token, asked(chat)) == "fresh"
    [body] = chat.bodies
    assert (body["model"], body["max_tokens"], "stream" in body) == ("summary", 600, False)
    system, user = (m["content"] for m in body["messages"])
    assert (
        system == CONFIG["prompt"]["system"]
        and f"\nParts:\nnone\n\nNeighbouring subjects:\n1. {'T' * 100}\n2. " in user
    )
    [(sketch, basis, medoids, terms)] = rows(
        url,
        "SELECT members_sketch, basis, medoid_chunks, top_terms FROM description.passports WHERE node_ref = %s",
        node,
    )
    chunks = [m["chunk_id"] for m in medoids[: CONFIG["context"]["chunks"]]]
    texts = rows(url, "SELECT text FROM ingestion_api.chunks_v1 WHERE chunk_id = ANY(%s)", chunks)
    assert len(texts) == len(chunks) and all(f"] {t[:40]}" in user for (t,) in texts)
    assert f"Terms: {', '.join(t['term'] for t in terms)}\n" in user
    assert generate.tokens(system, RATIO) + generate.tokens(user, RATIO) <= CONFIG["context"]["max_input_tokens"]
    stored = row(url, node)
    assert {
        k: stored[k]
        for k in ("state", "title", "text", "links", "members_sketch", "basis", "summary_profile", "origin")
    } == {
        "state": "fresh",
        "title": "One subject",
        "text": BODY.strip(),
        "links": [related[2]],  # the second of the neighbours listed
        "members_sketch": sketch,
        "basis": basis,
        "summary_profile": profile[0],
        "origin": "prewarm",
    }
    assert stored["usage"] == USAGE | {"requests": 1} and stored["generating_until"] is None and stored["error"] is None


@needs_database
@pytest.mark.parametrize(
    ("first", "error"),
    [
        ((ANSWER, "length"), "cut off"),
        ((ANSWER.replace("Links: 1", "Links: 99"), "stop"), "names [99]"),
        ((BODY, "stop"), "no `Title:`"),
        (("Short.\nTitle: T\nLinks:", "stop"), "6 characters"),
    ],
)
def test_an_invalid_or_cut_off_answer_is_repaired_once(
    url: str, growth: str, first: tuple[str, str], error: str
) -> None:
    node, profile, token = prepared(url)
    chat = Chat(first, (ANSWER, "stop"))
    assert generated(url, node, profile, token, asked(chat)) == "fresh"
    original, repair = (body["messages"] for body in chat.bodies)
    assert repair[0] == original[0] and repair[1]["content"].startswith(original[1]["content"])
    assert error in repair[1]["content"][len(original[1]["content"]) :]
    stored = row(url, node)
    assert (
        stored["usage"] == {k: 2 * v for k, v in USAGE.items()} | {"requests": 2} and stored["title"] == "One subject"
    )


@needs_database
@pytest.mark.parametrize(
    ("answers", "code", "retryable", "requests"),
    [
        (((BODY, "stop"), (ANSWER, "length")), "content_rejected", False, 2),
        ((REJECTED,), "content_rejected", False, 1),
        (
            (
                httpx.Response(
                    503, json={"error": {"code": "dependency_unavailable", "message": "down", "retryable": True}}
                ),
            ),
            "dependency_unavailable",
            True,
            1,
        ),
    ],
)
def test_two_invalid_answers_or_a_refusal_or_a_failure_are_failed_and_a_refusal_takes_no_repair(
    url: str,
    growth: str,
    answers: tuple[Any, ...],
    code: str,
    retryable: bool,
    requests: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gateway, "PAUSE", 120.0)  # a retryable failure's pause ends past the deadline: sent once
    node, profile, token = prepared(url)
    chat = Chat(*answers)
    assert generated(url, node, profile, token, asked(chat)) == "failed"
    stored = row(url, node)
    error = stored["error"]
    assert (len(chat.bodies), stored["state"], error["code"], error["retryable"]) == (
        requests,
        "failed",
        code,
        retryable,
    )
    assert stored["text"] is None and stored["usage"] is None and stored["generating_until"] is None


@needs_database
@pytest.mark.parametrize("answers", [[(ANSWER, "stop")], [("Short.\nTitle: T\nLinks:", "stop"), (ANSWER, "stop")]])
def test_a_streamed_answer_lets_out_its_body_only_and_a_repair_is_not_streamed(
    url: str, growth: str, answers: list[tuple[str, str]]
) -> None:
    node, profile, token = prepared(url)
    chat = Chat(*answers)
    deltas: list[str] = []
    assert generated(url, node, profile, token, asked(chat), delta=deltas.append) == "fresh"
    first = answers[0][0]
    assert "".join(deltas) == first[: first.index("Title:")] and all(deltas)
    assert [body.get("stream", False) for body in chat.bodies] == [True, False][: len(answers)]


@needs_database
@pytest.mark.parametrize("writer", ["concepts", "communities"])
def test_the_store_waits_for_a_passport_writer_and_reads_what_it_wrote(url: str, growth: str, writer: str) -> None:
    """A passport writer as the refresh jobs write: the term-count lock first, then a concept's new passport, or, as
    the community refresh's last transaction, the summary closed before the passport is deleted."""
    node, profile, token = prepared(url)
    whole = asked(Chat((ANSWER, "stop")))
    moved = passport.sketch(range(10**6, 10**6 + 50), SIZE)
    statements: list[tuple[str, Any]] = [(concepts.LOCK, {"corpus": "c"})]
    if writer == "concepts":
        write = "UPDATE description.passports SET members_sketch = %s, basis = %s WHERE node_ref = %s"
        statements.append((write, (moved, Jsonb({"epoch": 2}), node)))
    else:
        statements.append(("UPDATE description.summaries SET state = 'closed' WHERE node_ref = %s", (node,)))
        statements.append(("DELETE FROM description.passports WHERE node_ref = %s", (node,)))
    written = held(url, statements, lambda: generated(url, node, profile, token, whole), role="description")
    expected = ("stale", "stale") if writer == "concepts" else (None, "closed")
    assert (written[0], row(url, node)["state"]) == expected


@needs_database
@pytest.mark.parametrize("ratio", [RATIO, 1.0, None])  # the profile's ratio, whatever it is; None: one before PL-114
def test_a_repair_s_request_is_fitted_to_the_input_bound_as_the_first_one_is(
    url: str, growth: str, ratio: float
) -> None:
    given = CONFIG["context"] | {"chars_per_token": ratio}
    node, profile, token = prepared(url, CONFIG | {"context": {k: v for k, v in given.items() if v is not None}})
    [(medoids,)] = rows(url, "SELECT medoid_chunks FROM description.passports WHERE node_ref = %s", node)
    with connect(url) as admin:  # passages long enough to be cut
        admin.execute(
            "UPDATE ingestion.chunks SET text = repeat('word ', 1000) WHERE chunk_id = ANY(%s)",
            ([m["chunk_id"] for m in medoids],),
        )
    chat = Chat(("Short.\nTitle: T\nLinks:", "stop"), (ANSWER, "stop"))
    assert generated(url, node, profile, token, asked(chat)) == "fresh"
    bound = CONFIG["context"]["max_input_tokens"]
    by_hand = ratio or 3  # an older profile's context: its bytes over three, as Latin text's characters
    first, repair = (sum(len(m["content"]) for m in body["messages"]) / by_hand for body in chat.bodies)
    assert 0.9 * bound < first <= bound and 0.9 * bound < repair <= bound  # cut, not emptied
    assert "6 characters" in chat.bodies[1]["messages"][1]["content"]


@needs_database
@pytest.mark.parametrize(
    ("members", "epoch", "state"), [("other", 2, "stale"), ("same", 2, "fresh"), ("other", 1, "fresh")]
)
def test_a_passport_that_moved_on_while_the_model_wrote_stores_the_summary_stale_when_its_members_shifted(
    url: str, growth: str, members: str, epoch: int, state: str
) -> None:
    node, profile, token = prepared(url)
    whole = asked(Chat((ANSWER, "stop")))
    [(sketch,)] = rows(url, "SELECT members_sketch FROM description.passports WHERE node_ref = %s", node)
    moved = sketch if members == "same" else passport.sketch(range(10**6, 10**6 + 50), SIZE)

    def meanwhile(body: dict[str, Any], piece: Callable[[str], None] | None) -> tuple[str, str, dict[str, int]]:
        with connect(url) as admin:  # the concept refresh of a later epoch, as it writes the passport
            admin.execute(
                "UPDATE description.passports SET members_sketch = %s, basis = %s WHERE node_ref = %s",
                (moved, Jsonb({"epoch": epoch}), node),
            )
        return whole(body, piece)

    assert generated(url, node, profile, token, meanwhile) == state
    stored = row(url, node)
    assert (stored["state"], stored["members_sketch"]) == (state, sketch)  # the passport the text was written from


@needs_database
def test_a_writer_whose_claim_was_taken_over_while_the_model_wrote_stores_nothing(url: str, growth: str) -> None:
    node, profile, token = prepared(url)
    whole = asked(Chat((ANSWER, "stop")))

    def meanwhile(body: dict[str, Any], piece: Callable[[str], None] | None) -> tuple[str, str, dict[str, int]]:
        with connect(url) as admin:
            admin.execute("UPDATE description.summaries SET generating_until = generating_until + interval '1 minute'")
        return whole(body, piece)

    assert generated(url, node, profile, token, meanwhile) is None
    assert row(url, node)["state"] == "generating"


@needs_database
def test_a_node_without_a_passport_is_failed_without_a_request(url: str, growth: str) -> None:
    node, profile, token = prepared(url)
    with connect(url) as admin:
        admin.execute("DELETE FROM description.passports WHERE node_ref = %s", (node,))
    chat = Chat()
    assert generated(url, node, profile, token, asked(chat)) == "failed"
    assert not chat.bodies and row(url, node)["error"] == generate.NO_PASSPORT


def communities_of(url: str, **profiles: dict[str, Any]) -> list[tuple[str, list[str], list[str]]]:
    """Corpus `c` grown to a run with its community passports: each community, its bridges by weight and its children
    by size (a level-1 community's concepts by member count), as node references."""
    grown(url, 4, analytics=dict(DEMO["config"]), **profiles)
    for step in (detected, described):
        assert step(url)
        schedule(url)
    assert described(url, communities.JOB)
    [(run,)] = rows(url, "SELECT run_id FROM analytics_api.runs_v1 WHERE current")
    nodes = rows(
        url, "SELECT community_id, level, parent_id, size FROM analytics_api.communities_v1 WHERE run_id = %s", run
    )
    edges = rows(
        url, "SELECT community_lo, community_hi, weight FROM analytics_api.community_edges_v1 WHERE run_id = %s", run
    )
    members = rows(
        url,
        "SELECT m.community_id, m.concept_id, c.member_count FROM analytics_api.community_members_v1 m"
        " JOIN graph_api.concepts_v1 c USING (concept_id) WHERE m.run_id = %s",
        run,
    )
    found = []
    for community, _, _, _ in nodes:
        bridges = sorted((-w, hi if lo == community else lo) for lo, hi, w in edges if community in (lo, hi))
        children = sorted((-size, c, "community") for c, _, parent, size in nodes if parent == community)
        children += sorted((-n, c, "concept") for k, c, n in members if k == community)
        parts = [f"{kind}:{c}" for _, c, kind in children]
        found.append((f"community:{community}", [f"community:{c}" for _, c in bridges], parts))
    return found


def built(url: str, node: str, config: dict[str, Any]) -> generate.Context:
    with connect(url, "description") as conn:
        made = generate.context(conn, "c", node, config)
    assert made is not None
    return made


def medoids_of(url: str) -> dict[str, list[int]]:
    found = rows(url, "SELECT node_ref, medoid_chunks FROM description.passports")
    return {node: [m["chunk_id"] for m in medoids] for node, medoids in found}


@needs_database
@pytest.mark.parametrize("version", [1, 2, 3])
def test_a_community_lists_its_largest_children_as_its_parts_before_its_bridges_or_after_them_under_version_1(
    url: str, growth: str, version: int
) -> None:
    found = communities_of(url)
    count, many = CONFIG["context"]["neighbours"], CONFIG["context"]["children"]
    terms = {
        node: ", ".join(t["term"] for t in top[:3])
        for node, top in rows(url, "SELECT node_ref, top_terms FROM description.passports")
    }
    titled = next(child for _, _, children in found for child in children)
    summary(url, titled, [1])
    with connect(url) as admin:
        admin.execute("UPDATE description.summaries SET title = 'A titled node' WHERE node_ref = %s", (titled,))
    checked = 0
    for community, bridges, children in found:
        made = built(url, community, {1: V1, 2: CONFIG, 3: SOURCED}[version])
        if version == 3:  # its bridges alone, numbered after its sources
            assert made.neighbours == bridges[:count] and made.fields["parts"] == "none"
            assert not bridges or made.fields["neighbours"].startswith(f"{len(made.sources or []) + 1}. ")
        elif version == 1:  # its children among its neighbours, after its bridges, each named by a title it has
            assert made.neighbours == bridges[:count] + children[:count] and made.fields["parts"] == "none"
        else:  # its parts first, named by their terms, then its bridges, in one numbering
            parts = children[:many]
            assert made.neighbours == parts + bridges[:count]
            assert made.fields["parts"] == "\n".join(f"{n}. {terms[p]}" for n, p in enumerate(parts, 1))
            assert not bridges or made.fields["neighbours"].startswith(f"{len(parts) + 1}. ")
            assert "A titled node" not in made.fields["parts"]
        checked += bool(bridges) and len(children) > (count if version == 1 else many)
    assert checked  # a community with bridges and more children than are listed


@needs_database
def test_a_community_s_links_name_its_parts_and_then_its_bridges_in_one_numbering(url: str, growth: str) -> None:
    found = communities_of(url, summary=dict(CONFIG))
    lengthened(url)
    community, bridges, children = next((c, b, k) for c, b, k in found if b and k)
    parts, listed = children[: CONFIG["context"]["children"]], bridges[: CONFIG["context"]["neighbours"]]
    [(profile,)] = rows(url, "SELECT profile_id FROM pipeline_api.corpus_profiles_v1 WHERE kind = 'summary'")
    with connect(url, "description") as conn:
        token = summaries.claim(conn, "c", community, profile, LEASE, COOLDOWN)
    assert token is not None
    beyond = len(parts) + len(listed) + 1
    chat = Chat(
        (ANSWER.replace("Links: 1", f"Links: {beyond}"), "stop"),
        (ANSWER.replace("Links: 1", f"Links: 1, {len(parts) + 1}"), "stop"),
    )
    assert generated(url, community, (profile, CONFIG), token, asked(chat)) == "fresh"
    assert f"names [{beyond}]" in chat.bodies[1]["messages"][1]["content"]  # past the parts and the bridges: repaired
    assert row(url, community)["links"] == [parts[0], listed[0]]  # 1 is the first part, the next the first bridge


@needs_database
def test_a_community_s_passages_are_its_parts_chunks_in_turn_each_once_then_its_own(url: str, growth: str) -> None:
    found = communities_of(url)
    lengthened(url)
    community, _, children = next(f for f in found if f[2])
    with connect(url) as admin:  # a chunk that represents both a community and its first part
        [(own, first)] = admin.execute(
            "SELECT c.medoid_chunks, p.medoid_chunks->0 FROM description.passports c, description.passports p"
            " WHERE c.node_ref = %s AND p.node_ref = %s",
            (community, children[0]),
        ).fetchall()
        admin.execute(
            "UPDATE description.passports SET medoid_chunks = %s WHERE node_ref = %s", (Jsonb([*own, first]), community)
        )
    medoids = medoids_of(url)
    texts = dict(rows(url, "SELECT chunk_id, text FROM ingestion_api.chunks_v1"))
    chunks = CONFIG["context"]["chunks"]
    drawn = shared = topped = 0
    for many in (CONFIG["context"]["children"], 1):  # with one part, its own chunks top the passages up
        config = CONFIG | {"context": CONFIG["context"] | {"children": many}}
        for community, _, children in found:
            parts = children[:many]
            turns: list[int] = []
            for k in range(max((len(medoids[p]) for p in parts), default=0)):  # the first chunk of each, the second...
                turns += [medoids[p][k] for p in parts if k < len(medoids[p])]
            order = list(dict.fromkeys(turns + medoids[community]))
            assert built(url, community, config).passages == [texts[c] for c in order[:chunks]]
            drawn += len(parts) > 1 and len(medoids[parts[0]]) > 1  # in turn, not one part after another
            shared += len(order) < len(turns) + len(medoids[community])
            topped += many == 1 and bool(parts) and len(order) > len(medoids[parts[0]])
    assert drawn and shared and topped, (drawn, shared, topped)


@needs_database
def test_a_passage_below_the_floor_is_passed_over_and_the_longest_is_kept_when_every_one_is(
    url: str, growth: str
) -> None:
    ready(url)
    node, own = min((n, m) for n, m in medoids_of(url).items() if n.startswith("concept:") and len(m) > 1)
    texts = dict(rows(url, "SELECT chunk_id, text FROM ingestion_api.chunks_v1 WHERE chunk_id = ANY(%s)", own))
    floor = CONFIG["context"]["min_words"]
    assert len(own) > 1 and all(len(texts[c].split()) < floor for c in own)  # the fixture's chunks are short
    assert built(url, node, CONFIG).passages == [max((texts[c] for c in own), key=len)]  # of equals, the first
    assert built(url, node, V1).passages == [texts[c] for c in own]  # version 1 has no floor
    with connect(url) as admin:  # the last one made the longest, still below the floor
        admin.execute("UPDATE ingestion.chunks SET text = text || ' one two three' WHERE chunk_id = %s", (own[-1],))
    longest = texts[own[-1]] + " one two three"
    assert len(longest.split()) < floor and built(url, node, CONFIG).passages == [longest]
    with connect(url) as admin:
        admin.execute(LONG + " WHERE chunk_id = %s", (own[1],))
        [(long,)] = admin.execute("SELECT text FROM ingestion.chunks WHERE chunk_id = %s", (own[1],)).fetchall()
    assert built(url, node, CONFIG).passages == [long]  # the one above the floor; the others passed over


@pytest.mark.parametrize(
    ("passages", "found"),
    [
        (["word " * 9, "слово " * 9, "word " * 9], "LATIN"),
        (["a слово слово", "слово 12"], "CYRILLIC"),  # each passage by most of its letters, not its first
        (["語語語 ab", "語語"], "CJK"),
        (["word", "слово"], None),  # as many of each: a tie
        (["123", "— …"], None),  # no letters
    ],
)
def test_the_passages_language_is_the_script_most_of_them_are_written_in(
    passages: list[str], found: str | None
) -> None:
    assert generate.most(generate.script(p) for p in passages) == found


def test_an_answer_in_another_script_than_most_of_the_passages_is_invalid() -> None:
    cyrillic = "Слово про одну річ, її частини та ціле. Їх багато, і кажуть вони більше про неї, ніж про інше.\n"
    with pytest.raises(generate.Invalid, match="in Cyrillic script, not in the Latin script most of the passages"):
        generate.valid(f"{cyrillic}Title: One subject\nLinks: 1", "stop", 2, [20, 600], "LATIN")
    assert generate.valid(ANSWER, "stop", 2, [20, 600], "LATIN")[1] == BODY.strip()
    assert generate.valid(f"{cyrillic}Title: T\nLinks:", "stop", 2, [20, 600], None)  # a tie, or a named language


@needs_database
@pytest.mark.parametrize(("language", "again"), [("passages", "same"), ("passages", "other"), ("the reader's", "")])
def test_a_summary_in_another_script_than_most_of_its_passages_is_repaired_once_unless_the_profile_names_one(
    url: str, growth: str, language: str, again: str
) -> None:
    node, profile, token = prepared(url, CONFIG | {"language": language})
    lengthened(url)  # every passage in Latin script
    assert built(url, node, profile[1]).script == ("LATIN" if language == "passages" else None)
    other = "Слово про одну річ, її частини та ціле. Їх багато, і всі вони про неї. " * 2
    cyrillic = ANSWER.replace(BODY.strip(), other)
    chat = Chat((cyrillic, "stop"), (cyrillic if again == "other" else ANSWER, "stop"))
    assert generated(url, node, profile, token, asked(chat)) == "fresh"
    stored = row(url, node)
    if language == "passages":  # the repair states the miss; its answer is stored in either script, never failed
        assert "not in the Latin script most of the passages" in chat.bodies[1]["messages"][1]["content"]
        assert stored["usage"]["requests"] == 2
        assert stored["text"] == (other.strip() if again == "other" else BODY.strip())
    else:  # a profile that names its language is not held to the passages' script
        assert len(chat.bodies) == 1 and stored["usage"]["requests"] == 1


def test_the_stub_s_summary_answer_is_a_valid_summary_whole_and_streamed() -> None:  # the stack's dev and ci model
    body = {
        "model": "summary",
        "max_tokens": CONFIG["output"]["max_tokens"],
        "messages": [{"role": "user", "content": "a b"}],
    }
    answer = stub.message(body)
    assert not isinstance(answer, Response)
    [text] = [block["text"] for block in answer["content"]]
    title, body_text, links = generate.valid(text, "stop", 0, CONFIG["output"]["body_chars"])
    pieces = [
        data["delta"]["text"] for _, data in stub.events(answer) if data.get("delta", {}).get("type") == "text_delta"
    ]
    split = generate.Split()
    assert ("".join(split.feed(piece) for piece in pieces).strip(), title, links) == (
        body_text,
        "A summary of 2 words",
        [],
    )


def test_each_call_of_a_generation_is_given_what_is_left_of_its_deadline() -> None:
    timeouts: list[float] = []
    chat = Chat((ANSWER, "stop"), (ANSWER, "stop"))

    def answer(request: httpx.Request) -> httpx.Response:
        timeouts.append(request.extensions["timeout"]["read"])
        return chat(request)

    client = gateway.client("http://gateway", "token", "description", httpx.MockTransport(answer))
    ask = generate.asked(client, time.monotonic() + 2)
    body = {"model": "summary", "max_tokens": 600, "messages": [{"role": "user", "content": "a b"}]}
    ask(body, None)
    ask(body, [].append)
    assert len(timeouts) == 2 and all(0 < t <= 2 for t in timeouts)  # whole and streamed; not the client's own 90 s
