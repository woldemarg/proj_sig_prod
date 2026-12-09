"""The generation step (06 §7.5 steps 2 to 5; plan WP8.4, decision 24) against a gateway that answers as the gateway's
contract says. A valid answer is stored `fresh`, its links as the node references their numbers stand for; an invalid or
cut-off one is repaired once; two invalid ones are `failed`; a refusal is `failed` without a repair; the closing lines
never reach a `delta`, however the answer is cut; an answer whose sentences end in abbreviations is valid; the context
stays within the profile's input bound; links outside the list are refused, and an answer without links is valid; a
passport that moved on while the model wrote stores the summary `stale` when its members shifted."""

import datetime as dt
import json
import random
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from descriptiontest import DEMO, SIZE, described, detected, grown, key, summary
from graphtest import schedule
from ig_common import gateway
from ig_common.profiles import profile_set
from ig_description import communities, concepts, generate, passport, summaries
from jsonschema import Draft202012Validator
from pgtest import connect, held, needs_database, rows
from psycopg.types.json import Jsonb

[_, SUMMARY] = profile_set("ig_description")
CONFIG: dict[str, Any] = SUMMARY["config"]
LEASE, COOLDOWN = dt.timedelta(minutes=5), dt.timedelta(hours=1)
_contract = yaml.safe_load((Path(__file__).parents[1] / "docs/ssd/contracts/llm-gateway.openapi.yaml").read_text())
CHAT_REQUEST, CHAT_RESPONSE = (
    Draft202012Validator({"$ref": f"#/components/schemas/{name}", "components": _contract["components"]})
    for name in ("ChatRequest", "ChatResponse")
)
BODY = (
    "The passages share one subject, e.g. its parts, i.e. the whole, approx. 3 of them, etc.\n"
    "Links between them are many. They say more of it than of anything else.\n\n"
)
ANSWER = f"{BODY}Title: One subject\nLinks: 1\n"
USAGE = {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}
REJECTED = httpx.Response(422, json={"error": {"code": "content_rejected", "message": "declined", "retryable": False}})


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
    fields = {"terms": "a, b", "entities": "c", "neighbours": "1. d"}
    for passages in ([letter * 50_000] * 6, [letter * 10, letter * 90_000, letter * 300]):
        messages = generate.composed(prompt, fields, passages, 2000)
        assert sum(generate.tokens(m["content"]) for m in messages) <= 2000
        user = messages[1]["content"]
        assert all(f"[{n}] {letter}" in user for n in range(1, len(passages) + 1))  # every passage keeps a share
    short = ["one passage", "another"]
    user = generate.composed(prompt, fields, short, 2000)[1]["content"]
    assert "[1] one passage\n\n[2] another" in user  # within the bound, nothing is cut


def test_once_the_passages_are_spent_the_fields_are_cut_from_their_ends_for_the_request_and_its_repair() -> None:
    prompt = CONFIG["prompt"]
    repair = prompt | {"user": prompt["user"] + "\n\n{repair}"}
    fields = {  # the profile's caps: terms and names of 100 characters, 16 neighbour labels of 100 bytes
        "terms": ", ".join(["語" * 100] * 8),
        "entities": ", ".join(["語" * 100] * 5),
        "neighbours": "\n".join(f"{n}. {'語' * 33}" for n in range(1, 17)),
    }
    for template, more in ((prompt, {}), (repair, {"repair": "It has no `Title:` line with a title."})):
        messages = generate.composed(template, fields | more, ["語" * 5000] * 3, 2000)
        assert sum(generate.tokens(m["content"]) for m in messages) <= 2000
        user = messages[1]["content"]
        assert fields["terms"] not in user and f"Terms: {'語' * 100}, 語" in user  # the longest is cut from its end
        assert all(user.count(text) == 1 for text in more.values())  # a field within the share stays whole


class Chat:
    """The gateway's chat route: `answers` in order, each a text and its finish reason, or a response; every request
    and answer held to the gateway's contract."""

    def __init__(self, *answers: tuple[str, str] | httpx.Response) -> None:
        self.answers = list(answers)
        self.bodies: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions" and request.headers["X-Caller"] == "description"
        body = json.loads(request.content)
        CHAT_REQUEST.validate(body)
        self.bodies.append(body)
        answer = self.answers.pop(0)
        if isinstance(answer, httpx.Response):
            return answer
        text, finish = answer
        choice = {"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": finish}
        response = {"id": "x", "object": "chat.completion", "created": 0, "model": "m", "route": "summary"}
        response |= {"provider": "stub", "choices": [choice], "usage": USAGE}
        CHAT_RESPONSE.validate(response)
        return httpx.Response(200, json=response)


def asked(chat: Chat) -> generate.Ask:
    client = gateway.client("http://gateway", "token", "description", httpx.MockTransport(chat))
    return generate.asked(client, deadline=0.0)


def prepared(url: str, config: dict[str, Any] = CONFIG) -> tuple[str, tuple[str, dict[str, Any]], dt.datetime]:
    """Corpus `c` grown with its concept passports and `config` bound as its summary profile, and the concept with the
    most related concepts claimed: the node, the profile (its id and configuration) and the claim's token."""
    ids = grown(url, summary=dict(config))
    assert described(url)
    [(node,)] = rows(
        url,
        "SELECT 'concept:' || c FROM graph_api.concept_related_v1, unnest(array[concept_lo, concept_hi]) c"
        " GROUP BY c ORDER BY count(*) DESC, c LIMIT 1",
    )
    with connect(url, "description") as conn:
        token = summaries.claim(conn, "c", node, ids["summary"], LEASE, COOLDOWN)
    assert token is not None
    return node, (ids["summary"], config), token


def generated(
    url: str, node: str, profile: tuple[str, dict[str, Any]], token: dt.datetime, ask: generate.Ask, **given: Any
) -> str | None:
    with connect(url, "description") as conn:
        return generate.generate(conn, "c", node, token, profile, ask, "prewarm", **given)


def row(url: str, node: str) -> dict[str, Any]:
    [found] = rows(url, "SELECT to_jsonb(s) FROM description.summaries s WHERE node_ref = %s", node)
    return dict(found[0])


@needs_database
def test_a_valid_answer_is_stored_fresh_with_its_links_as_the_node_references_of_its_numbers(
    url: str, growth: str
) -> None:
    node, profile, token = prepared(url)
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
    assert system == CONFIG["prompt"]["system"] and f"\nNeighbouring nodes:\n1. {'T' * 100}\n2. " in user
    [(sketch, basis, medoids, terms)] = rows(
        url,
        "SELECT members_sketch, basis, medoid_chunks, top_terms FROM description.passports WHERE node_ref = %s",
        node,
    )
    chunks = [m["chunk_id"] for m in medoids[: CONFIG["context"]["chunks"]]]
    texts = rows(url, "SELECT text FROM ingestion_api.chunks_v1 WHERE chunk_id = ANY(%s)", chunks)
    assert len(texts) == len(chunks) and all(f"] {t[:40]}" in user for (t,) in texts)
    assert f"Terms: {', '.join(t['term'] for t in terms)}\n" in user
    assert generate.tokens(system) + generate.tokens(user) <= CONFIG["context"]["max_input_tokens"]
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
    url: str, growth: str, answers: tuple[Any, ...], code: str, retryable: bool, requests: int
) -> None:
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
    whole = asked(Chat(*answers))
    streams: list[bool] = []

    def streamed(body: dict[str, Any], piece: Callable[[str], None] | None) -> tuple[str, str, dict[str, int]]:
        text, finish, usage = whole(body, None)
        streams.append(piece is not None)
        if piece is not None:
            for letter in text:
                piece(letter)
        return text, finish, usage

    deltas: list[str] = []
    assert generated(url, node, profile, token, streamed, delta=deltas.append) == "fresh"
    first = answers[0][0]
    assert "".join(deltas) == first[: first.index("Title:")] and all(deltas)
    assert streams == [True, False][: len(answers)]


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
def test_a_repair_s_request_is_fitted_to_the_input_bound_as_the_first_one_is(url: str, growth: str) -> None:
    node, profile, token = prepared(url)
    [(medoids,)] = rows(url, "SELECT medoid_chunks FROM description.passports WHERE node_ref = %s", node)
    with connect(url) as admin:  # passages long enough to be cut
        admin.execute(
            "UPDATE ingestion.chunks SET text = repeat('word ', 1000) WHERE chunk_id = ANY(%s)",
            ([m["chunk_id"] for m in medoids],),
        )
    chat = Chat(("Short.\nTitle: T\nLinks:", "stop"), (ANSWER, "stop"))
    assert generated(url, node, profile, token, asked(chat)) == "fresh"
    bound = CONFIG["context"]["max_input_tokens"]
    first, repair = (sum(generate.tokens(m["content"]) for m in body["messages"]) for body in chat.bodies)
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


@needs_database
def test_a_community_s_neighbours_are_its_heaviest_bridges_then_its_largest_children(url: str, growth: str) -> None:
    grown(url, 4, analytics=dict(DEMO["config"]))
    for step in (detected, described):
        assert step(url)
        schedule(url)
    assert described(url, communities.JOB)
    count = CONFIG["context"]["neighbours"]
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
    checked = 0
    for community, _, _, _ in nodes:
        bridges = sorted((-w, hi if lo == community else lo) for lo, hi, w in edges if community in (lo, hi))
        children = sorted((-size, c, "community") for c, _, parent, size in nodes if parent == community)
        children += sorted((-n, c, "concept") for k, c, n in members if k == community)
        expected = [f"community:{c}" for _, c in bridges[:count]] + [f"{kind}:{c}" for _, c, kind in children[:count]]
        with connect(url, "description") as conn:
            built = generate.context(conn, "c", f"community:{community}", CONFIG)
        assert built is not None and built.neighbours == expected
        checked += bool(bridges) and bool(children)
    assert checked
