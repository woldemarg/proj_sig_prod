"""A description whose parts are written first (06 §7.5, PL-142), under a profile whose `context.missing_parts` is
`generate`: a cold domain costs one call for each topic and community it rests on and one for itself, lowest first,
whoever asks and however many slots there are; its stream says how many of the texts are done. A part the model
declined leaves its parent written from its passport and is not asked for again; a failure of the gateway's, whoever met
it, fails the node without another call. The node is claimed all the while, so a second reader starts nothing, and is
let go when another profile is bound. A part that another caller writes is waited for, and taken up once its claim ends.
The pre-warm writes the same texts, and its event counts the parts."""

import contextlib
import datetime as dt
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from descriptiontest import (
    COOLDOWN,
    JSON,
    LEASE,
    REJECTED,
    SOURCED,
    Chat,
    communities_of,
    generator,
    parsed,
    row,
    settled,
    shape,
)
from graphtest import schedule
from ig_description import __main__ as description
from ig_description import api, prewarm, sources, summaries
from ig_description.generate import GENERATED
from ig_description.generator import FAULT, Generator
from jsonschema import Draft202012Validator
from loopback import serving
from pgtest import connect, needs_database, rows
from pipelinetest import logged_events
from psycopg.types.json import Jsonb
from test_description_prewarm import AGAIN, REBIND, asking, job_id, prewarmed
from test_description_sources import BY_FOUR, paragraphs

pytestmark = needs_database
CLIMBED = SOURCED | {
    "context": SOURCED["context"] | {"missing_parts": "generate"},
    "prewarm": {"levels": [1, 2], "top_n": 0},  # a domain's communities are its parts and nodes of their own
}
ANSWER = (paragraphs(*BY_FOUR), "stop")
UNROUTED = httpx.Response(404, json={"error": {"code": "not_found", "message": "no such route", "retryable": False}})
STREAM = JSON | {"Accept": "text/event-stream"}
EVENTS = {"meta": "SummaryMeta", "progress": "SummaryProgress", "delta": "SummaryDelta", "summary": "Summary"}
_contract = yaml.safe_load(
    (Path(__file__).parents[1] / "docs/ssd/contracts/description.openapi.yaml").read_text(encoding="utf-8")
)
UPSTREAM = {"code": "upstream_error", "message": "the model is down", "retryable": True}
LET_GO = {  # what happens to the node while its first part is written, and the error its reader gets
    "another profile is bound": (REBIND, "upstream_timeout"),
    "another caller holds it": (
        "UPDATE description.summaries SET generating_until = clock_timestamp() + interval '1 s' WHERE node_ref = %s",
        "upstream_timeout",
    ),
    "it is closed": (
        "UPDATE description.summaries SET state = 'closed', generating_until = NULL WHERE node_ref = %s",
        "not_found",
    ),
}
STATES = "SELECT node_ref, state FROM description.summaries"
WRITTEN = "SELECT node_ref FROM description.summaries WHERE text IS NOT NULL ORDER BY generated_at"


def cold(url: str) -> tuple[str, list[str], list[str]]:
    """A domain without a description below it: itself, the communities it is described from, and their topics."""
    found = {node: parts for node, _, parts in communities_of(url, summary=CLIMBED)}
    domain = max((n for n, parts in found.items() if parts[0].startswith("community")), key=lambda n: len(found[n]))
    assert 1 < len(found[domain]) <= CLIMBED["context"]["parts"]
    return domain, found[domain], [t for c in found[domain] for t in found[c][: CLIMBED["context"]["parts"]]]


def test_the_parts_to_write_are_those_without_a_text_to_read_each_once_and_none_unless_asked(
    url: str, growth: str
) -> None:
    domain, communities, topics = cold(url)
    profile = bound(url)

    def missing(*nodes: str, config: dict[str, Any] = CLIMBED) -> list[list[str]]:
        with connect(url, "description") as conn:
            return [sorted(level) for level in sources.missing(conn, "c", nodes, (profile, config))]

    every = [sorted(topics), sorted(communities)]
    assert missing(domain) == missing(domain, *communities) == every
    assert missing(topics[0]) == missing(domain, config=SOURCED) == missing(domain, config={}) == []
    assert missing(domain, config=CLIMBED | {"prompt": {"version": 2}}) == []  # the option is version 3's
    states = {
        topics[0]: ("fresh", profile, None),
        topics[1]: ("fresh", "summary:other@x", None),
        topics[2]: ("failed", profile, {"code": "content_rejected"}),
        topics[3]: ("failed", profile, {"code": "upstream_error"}),
        communities[0]: ("stale", profile, None),
    }
    with connect(url) as admin:
        for node, (state, under, error) in states.items():
            admin.execute(
                "INSERT INTO description.summaries (corpus_id, node_ref, state, title, text, links, summary_profile,"
                " sources, error) VALUES ('c', %s, %s, 'T', 'x', '[]', %s, '[]', %s)",
                (node, state, under, error and Jsonb(error)),
            )
    assert missing(domain) == [sorted({*topics} - {topics[0], topics[2]}), sorted(communities)]


@contextlib.contextmanager
def opened(made: Generator) -> Iterator[Callable[..., httpx.Response]]:
    """The description API over the generator `made`: a call for a node's summary."""
    with serving(description.create(made.url, made)) as address, httpx.Client(base_url=address, timeout=30) as caller:
        yield lambda node, headers=JSON, **body: caller.post(
            f"/v1/corpora/c/nodes/{node}/summary", headers=headers, json=body
        )


def until(met: Callable[[], Any]) -> None:
    deadline = time.monotonic() + 60
    while not met():
        assert time.monotonic() < deadline
        time.sleep(0.02)


def renewed(url: str, node: str) -> None:
    """Waits until the node's claim has been renewed twice: the first time may be the one its climb begins with."""
    for _ in range(2):
        before = row(url, node)["generating_until"]
        until(lambda: row(url, node)["generating_until"] > before)  # noqa: B023  # called at once


def bound(url: str) -> str:
    [(profile,)] = rows(url, "SELECT profile_id FROM pipeline_api.corpus_profiles_v1 WHERE kind = 'summary'")
    return str(profile)


@pytest.mark.parametrize("slots", [1, 4])
def test_a_cold_domain_costs_a_call_for_each_text_it_rests_on_and_its_own_for_two_readers_at_once(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch, slots: int
) -> None:
    domain, communities, topics = cold(url)
    chat, tried, claim = Chat(*[ANSWER] * 40), list[str](), summaries.claim

    def noted(conn: Any, corpus: str, node: str, *rest: Any, **more: Any) -> summaries.Claim | None:
        found = claim(conn, corpus, node, *rest, **more)
        tried.append(node)
        return found

    monkeypatch.setattr(summaries, "claim", noted)

    def answer(request: httpx.Request) -> httpx.Response:  # none before both readers have asked
        until(lambda: tried.count(domain) == 2)
        return chat(request)

    made, streams = generator(url, answer, concurrency=slots), list[str]()
    with opened(made) as ask:
        readers = [threading.Thread(target=lambda: streams.append(ask(domain, STREAM).text)) for _ in range(2)]
        for reader in readers:
            reader.start()
        for reader in readers:
            reader.join()
    order, first, second = [n for (n,) in rows(url, WRITTEN)], len(topics), len(topics) + len(communities)
    assert len(chat.bodies) == len(order) == second + 1
    assert (set(order[:first]), set(order[first:second]), order[-1]) == (set(topics), set(communities), domain)
    for node in (domain, *communities):
        assert {source["as"] for source in row(url, node)["sources"]} == {"description"}
    told = [{"done": done, "of": second + 1} for done in (0, first, second)]
    shapes = []
    for events in sorted(map(parsed, streams), key=len):
        assert [data for name, data in events if name == "progress"] == (told if shapes else [])
        assert events[-2][1]["text"] == row(url, domain)["text"]
        shapes.append(shape(events))
        for name, data in events[:-1]:
            schema = {"$ref": f"#/components/schemas/{EVENTS[name]}", "components": _contract["components"]}
            Draft202012Validator(schema).validate(data)
    waiting = ["meta", "summary", "done"]
    assert shapes == [waiting, ["meta", *["progress"] * 3, "delta", *waiting[1:]]]  # one writes, the other waits for it


def test_a_json_request_answers_at_once_and_its_repeat_starts_no_second_climb(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    domain, communities, topics = cold(url)
    chat, gate, claims, renew = Chat(*[ANSWER] * 40), threading.Event(), list[str](), summaries.renew

    def noted(conn: Any, corpus: str, node: str, *rest: Any) -> summaries.Claim | None:
        claims.append(node)
        return renew(conn, corpus, node, *rest)

    monkeypatch.setattr(summaries, "renew", noted)

    def answer(request: httpx.Request) -> httpx.Response:
        assert gate.wait(timeout=30)
        return chat(request)

    made = generator(url, answer)
    kinds = asking(made, monkeypatch)
    with opened(made) as ask:
        for _ in range(3):
            found = ask(domain)
            assert (found.status_code, found.json()["state"]) == (202, "generating")
        gate.set()
        settled(url, domain)
        assert ask(domain).json()["state"] == "fresh"
    assert len(chat.bodies) == len(topics) + len(communities) + 1 and all(kinds)  # a reader's parts are a request's
    assert claims == [domain] * 2  # as the climb begins and as it ends, and each quarter of the lease between


@pytest.mark.parametrize("ends", ["while the others are written", "while it is waited for"])
def test_a_part_whose_writer_went_away_is_written_once_its_claim_ends(url: str, growth: str, ends: str) -> None:
    domain, communities, topics = cold(url)
    chat = Chat(*[ANSWER] * 40)
    with connect(url, "description") as conn:
        first = sources.missing(conn, "c", [domain], (bound(url), CLIMBED))[0][0]
        held = summaries.claim(conn, "c", first, bound(url), LEASE, COOLDOWN)
        assert held is not None

        def answer(request: httpx.Request) -> httpx.Response:
            if ends == "while the others are written":
                summaries.renew(conn, "c", first, held, dt.timedelta(0))
            return chat(request)

        with opened(generator(url, answer, lease=dt.timedelta(seconds=6))) as ask:
            assert ask(domain).json()["state"] == "generating"
            if ends == "while it is waited for":
                until(lambda: len(rows(url, WRITTEN)) == len(topics) - 1)
                renewed(url, domain)
                assert len(chat.bodies) == len(topics) - 1
                summaries.renew(conn, "c", first, held, dt.timedelta(0))
            assert settled(url, domain)["state"] == "fresh"
    order = [n for (n,) in rows(url, WRITTEN)]
    assert len(chat.bodies) == len(order) == len(topics) + len(communities) + 1
    assert order[len(topics) - 1] == first  # the last of its level, and before the next one


def test_a_node_stays_claimed_while_its_parts_wait_for_a_slot_and_no_stream_of_it_is_quiet(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    domain, communities, topics = cold(url)
    monkeypatch.setattr(api.http, "QUIET", 0.1)
    chat, found = Chat(*[ANSWER] * 40), list[str]()
    made = generator(url, chat, concurrency=1, lease=dt.timedelta(seconds=6))
    with opened(made) as ask:
        assert made.slots.acquire(timeout=0)
        readers = [threading.Thread(target=lambda: found.append(ask(domain, STREAM).text)) for _ in range(2)]
        for reader in readers:
            reader.start()
        until(lambda: rows(url, "SELECT FROM description.summaries WHERE node_ref = %s", domain))
        renewed(url, domain)
        assert chat.bodies == []
        made.slots.release()
        for reader in readers:
            reader.join()
    assert len(found) == 2
    assert all(shape(parsed(stream))[-1] == "done" and api.http.COMMENT in stream for stream in found)
    assert len(chat.bodies) == len(topics) + len(communities) + 1


def test_a_node_stays_claimed_while_the_last_of_its_parts_are_written(url: str, growth: str) -> None:
    domain, communities, topics = cold(url)
    chat, gate = Chat(*[ANSWER] * 40), threading.Event()

    def answer(request: httpx.Request) -> httpx.Response:
        assert gate.wait(60)
        return chat(request)

    made = generator(url, answer, concurrency=len(topics), lease=dt.timedelta(seconds=6))
    with opened(made) as ask:
        assert ask(domain).json()["state"] == "generating"
        until(lambda: len(rows(url, STATES)) == len(topics) + 1)  # the whole level is with the model
        try:
            renewed(url, domain)
        finally:
            gate.set()
        assert settled(url, domain)["state"] == "fresh"
    assert len(chat.bodies) == len(topics) + len(communities) + 1


def test_a_node_whose_turn_does_not_come_is_given_up_without_a_call_and_gives_no_turn_back(
    url: str, growth: str
) -> None:
    domain, *_ = cold(url)
    chat = Chat(ANSWER)
    made = generator(url, chat, concurrency=1, lease=dt.timedelta(seconds=6))
    turn = made.climbs["community"]
    assert turn.acquire(blocking=False)  # another domain's
    with opened(made) as ask:
        closing = parsed(ask(domain, STREAM).text)[-1]
    assert (closing[0], closing[1]["error"]["code"]) == ("error", "upstream_timeout")
    assert chat.bodies == [] and rows(url, STATES) == [(domain, "generating")]  # for its next reader to take over
    turn.release()
    assert [turn.acquire(blocking=False) for _ in range(2)] == [True, False]


@pytest.mark.parametrize("why", LET_GO)
def test_a_node_no_longer_to_be_written_is_let_go_without_another_call(url: str, growth: str, why: str) -> None:
    domain, *_ = cold(url)
    with connect(url, "coordinator") as conn:
        given = ("summary", "other", Jsonb(CLIMBED))
        [(other,)] = conn.execute("SELECT pipeline.register_profile(%s, %s, %s)", given).fetchall()
    (change, code), chat = LET_GO[why], Chat(*[ANSWER] * 40)

    def meanwhile(request: httpx.Request) -> httpx.Response:
        with connect(url) as admin:
            admin.execute(change, (other if change == REBIND else domain,))
        return chat(request)

    with opened(generator(url, meanwhile, concurrency=1)) as ask:
        events = parsed(ask(domain, STREAM).text)
        assert shape(events) == ["meta", "progress", "error"] and len(chat.bodies) == 1
        assert events[-1][1]["error"]["code"] == code
        if change == REBIND:  # claimed at once by the next reader, under the profile bound now
            assert ask(domain).json()["state"] == "generating"
            assert settled(url, domain)["summary_profile"] == other


def test_as_many_domains_have_their_parts_written_at_once_as_there_are_slots(url: str, growth: str) -> None:
    domain, communities, topics = cold(url)
    chat = Chat(*[ANSWER] * 40)
    made = generator(url, chat, concurrency=1)
    turn = made.climbs["community"]
    with opened(made) as ask:
        assert turn.acquire(blocking=False)  # another domain's
        for node in (domain, topics[0], communities[0]):
            assert ask(node).json()["state"] == "generating"
        assert settled(url, topics[0])["state"] == "fresh"  # it has no parts to wait for
        assert settled(url, communities[0])["state"] == "fresh"  # a domain may be waiting for it: it has its own turn
        assert row(url, domain)["state"] == "generating" and communities[1] not in dict(rows(url, STATES))
        turn.release()
        assert settled(url, domain)["state"] == "fresh"
    assert all(turn.acquire(blocking=False) for turn in made.climbs.values())  # each one given back
    assert len(chat.bodies) == len(topics) + len(communities) + 1


def test_a_part_the_model_declined_is_read_as_its_passport_and_not_asked_for_again(url: str, growth: str) -> None:
    domain, communities, topics = cold(url)
    chat = Chat(REJECTED, *[ANSWER] * 40)
    made = generator(url, chat, concurrency=1, cooldown=COOLDOWN * 0)  # it could be claimed again at once
    with opened(made) as ask:
        assert shape(parsed(ask(domain, STREAM).text))[-1] == "done"
        [(declined,)] = rows(url, "SELECT node_ref FROM description.summaries WHERE state = 'failed'")
        parent = next(c for c in communities if declined in [s["ref"] for s in row(url, c)["sources"]])
        assert declined in topics and row(url, domain)["state"] == "fresh"
        assert {s["ref"] for s in row(url, parent)["sources"] if s["as"] == "passport"} == {declined}
        calls = len(chat.bodies)
        assert calls == len(topics) + len(communities) + 1
        assert shape(parsed(ask(parent, STREAM, refresh=True).text)) == ["summary", "delta", "summary", "done"]
        assert len(chat.bodies) == calls + 1
        [part, *_] = [s["ref"] for s in row(url, parent)["sources"] if s["as"] == "description"]
        with connect(url) as admin:
            admin.execute("UPDATE description.summaries SET state = 'stale' WHERE node_ref = %s", (part,))
        assert shape(parsed(ask(parent, STREAM, refresh=True).text))[-1] == "done"
    assert len(chat.bodies) == calls + 3  # the part, and the node that was asked for anew


def test_a_failure_of_the_gateway_s_among_the_parts_fails_the_node_without_another_call(url: str, growth: str) -> None:
    domain, _, topics = cold(url)
    chat = Chat(UNROUTED)
    made = generator(url, chat, concurrency=1)
    with opened(made) as ask:
        events = parsed(ask(domain, STREAM).text)
        assert shape(events)[-1] == "error" and events[-1][1]["error"]["code"] == "upstream_error"
        assert (len(chat.bodies), row(url, domain)["state"]) == (1, "failed")
        again = ask(domain)  # within its cool-down: the stored error, and no climb
        assert (again.status_code, again.json()["error"]["code"]) == (502, "upstream_error")
        with connect(url) as admin:
            admin.execute("DELETE FROM description.summaries WHERE node_ref = %s", (domain,))
        chat.answers[:] = [ANSWER] * 40
        assert shape(parsed(ask(domain, STREAM).text)) == ["meta", "progress", "error"]  # the part has not cooled down
        failed = dict[str, Any](rows(url, "SELECT node_ref, error FROM description.summaries WHERE state = 'failed'"))
        [part] = {*failed} & {*topics}
        assert failed == {part: failed[part], domain: failed[part]}
    assert {n for (n,) in rows(url, WRITTEN)} == {*topics} - {part} and len(chat.bodies) == len(topics)
    with connect(url) as admin:
        admin.execute(
            "UPDATE description.summaries SET state = 'stale' WHERE node_ref = ANY(%s)", ([*{*topics} - {part}],)
        )
    with opened(generator(url, chat, cooldown=COOLDOWN * 0)) as ask:  # all cooled down: the part's error is an old one
        assert shape(parsed(ask(domain, STREAM).text))[-1] == "done"


@pytest.mark.parametrize("left", ["failed", "fresh"])  # `fresh`: a rewrite that failed over a text still to be read
def test_a_failure_of_another_caller_s_at_a_part_already_written_is_the_node_s_when_no_text_is_left(
    url: str, growth: str, left: str
) -> None:
    domain, _, topics = cold(url)
    chat = Chat(*[ANSWER] * 40)

    def meanwhile(request: httpx.Request) -> httpx.Response:  # a reader has a topic written again as a community is
        if len(chat.bodies) == len(topics):
            with connect(url) as admin:
                failed = "UPDATE description.summaries SET state = %s, error = %s WHERE node_ref = %s"
                admin.execute(failed, (left, Jsonb(UPSTREAM), topics[0]))
        return chat(request)

    with opened(generator(url, meanwhile, concurrency=1)) as ask:
        assert ask(domain).json()["state"] == "generating"
        assert settled(url, domain)["error"] == (UPSTREAM if left == "failed" else None)
    assert (len(chat.bodies) == len(topics) + 1) == (left == "failed")


def test_a_climb_that_breaks_is_recorded_and_its_stream_ends(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    domain, *_ = cold(url)

    def broken(*_: Any) -> None:
        raise RuntimeError("no connection")  # before a part's generation could record it

    monkeypatch.setattr(Generator, "generated", broken)
    chat = Chat(ANSWER)
    made = generator(url, chat, concurrency=1)
    with opened(made) as ask:
        assert shape(parsed(ask(domain, STREAM).text))[-1] == "error"
    assert (row(url, domain)["error"], made.slots.free, chat.bodies) == (FAULT, 1, [])
    assert made.climbs["community"].acquire(blocking=False)


def test_the_prewarm_writes_the_parts_first_waits_for_another_caller_s_and_counts_them(url: str, growth: str) -> None:
    domain, communities, topics = cold(url)
    schedule(url)
    [(profile,)] = rows(url, "SELECT profile_id FROM pipeline.jobs WHERE job_type = %s", prewarm.JOB)
    chat = Chat(*[ANSWER] * 80)
    made = generator(url, chat)
    with connect(url, "description") as conn:
        token = summaries.claim(conn, "c", topics[0], profile, LEASE, COOLDOWN)
    assert token is not None
    job = threading.Thread(target=prewarmed, args=(url, made))
    job.start()
    until(lambda: set(topics[1:]) <= {n for (n,) in rows(url, WRITTEN)})
    time.sleep(3 * api.POLL)
    assert not {n for (n,) in rows(url, WRITTEN)} & {domain, *communities} and made.slots.free == 4
    assert made.generated("c", topics[0], token, (profile, CLIMBED), "on_demand") == "fresh"
    job.join(timeout=60)
    order = [n for (n,) in rows(url, WRITTEN)]
    assert {domain, *communities, *topics} <= set(order) and len(chat.bodies) == len(order)
    kinds = [n.split(":")[0] for n in order]
    assert kinds == sorted(kinds, reverse=True)  # every topic before any community
    for node in (domain, *communities):
        assert {source["as"] for source in row(url, node)["sources"]} == {"description"}
    [event] = [e for e in logged_events(url) if e["event_type"] == GENERATED and e["payload"]["origin"] == "prewarm"]
    assert (event["payload"]["count"], event["payload"]["node_refs"]) == (
        len(order) - 1,
        sorted(set(order) - {topics[0]}),
    )
    with connect(url) as admin:
        admin.execute(AGAIN, (None, job_id(url)))
    assert prewarmed(url, made) and len(chat.bodies) == len(order)  # nothing is left to write
    assert made.slots.free == 4


def test_the_prewarm_stops_at_a_failure_of_the_gateway_s_among_the_parts(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    cold(url)
    schedule(url)
    chat = Chat(UNROUTED)
    made = generator(url, chat, concurrency=1)
    kinds = asking(made, monkeypatch)
    assert prewarmed(url, made)
    assert len(chat.bodies) == 1 and rows(url, WRITTEN) == []
    assert kinds and not any(kinds)  # its parts let a reader's request go first too


def test_the_prewarm_stops_after_a_level_with_a_part_that_failed_so_for_another_caller(url: str, growth: str) -> None:
    _, _, topics = cold(url)
    schedule(url)
    with connect(url) as admin:
        admin.execute(
            "INSERT INTO description.summaries (corpus_id, node_ref, state, summary_profile, error)"
            " VALUES ('c', %s, 'failed', %s, %s)",
            (topics[0], bound(url), Jsonb(UPSTREAM)),
        )
    chat = Chat(*[ANSWER] * 80)
    assert prewarmed(url, generator(url, chat))
    written = [n for (n,) in rows(url, WRITTEN)]
    assert set(topics[1:]) <= set(written) and len(chat.bodies) == len(written)
    assert not [n for n in written if n.startswith("community")]


def test_the_prewarm_goes_on_after_a_part_whose_generation_left_no_record(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    domain, _, topics = cold(url)
    schedule(url)
    generated = Generator.generated

    def broken(made: Generator, corpus: str, node: str, *rest: Any, **more: Any) -> str | None:
        if node == topics[0]:
            raise RuntimeError("no connection")
        return generated(made, corpus, node, *rest, **more)

    monkeypatch.setattr(Generator, "generated", broken)
    assert prewarmed(url, generator(url, Chat(*[ANSWER] * 80)))
    states = dict(rows(url, STATES))
    assert (states[topics[0]], states[domain]) == ("generating", "fresh")
