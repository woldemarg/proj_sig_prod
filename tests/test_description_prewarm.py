"""`description.prewarm` (06 §7.4, §10 criterion 4; plan WP8.6). On a corpus grown through the real analytics and
passport jobs, with the job the scheduler queues after a run's community passports: the run's level-2 communities and
its largest nodes below them are generated once, whole, and named by one event; a run on an epoch that changes no
concept pre-warms nothing; a summary turned stale, an expired claim and every summary after a rebind of `summary` are
generated again; a node that fails, or that another caller holds, is skipped without failing the job, and one the
model declined is not asked for again; a node is claimed only once a generation slot, shared with readers, is free; a
job whose run is no longer current, or whose profile is no longer bound, claims nothing more; a corpus without a
`summary` profile gets no job, and a profile without levels pre-warms nothing; a node smaller than the profile's
`prewarm.min_size` is not pre-warmed (PL-102). A request takes the next free slot before the job does, and a text one of
whose parts has been described since is written again, once (PL-140)."""

import datetime as dt
import threading
import time
from typing import Any

import httpx
import pytest
from contracts import validate
from descriptiontest import (
    BODY,
    COOLDOWN,
    DEMO,
    LEASE,
    REJECTED,
    SIZE,
    SOURCED,
    SUMMARY,
    Chat,
    described,
    detected,
    generator,
    grown,
    planted,
    row,
)
from graphtest import schedule
from ig_common import gateway
from ig_common.worker import Worker
from ig_description import communities, passport, prewarm, summaries
from ig_description.generate import GENERATED
from ig_description.generator import Generator, Slots
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import logged_events
from psycopg.types.json import Jsonb
from test_description_sources import BY_FOUR, UK, paragraphs, written

pytestmark = needs_database
TOP = 2
WARM = SUMMARY | {"prewarm": {"levels": [2], "top_n": TOP}}
SAFE = f"{BODY}Title: One subject\nLinks:\n"  # valid for a node with or without neighbours
AGAIN = "UPDATE pipeline.jobs SET status = 'queued', available_at = now(), profile_id = coalesce(%s::text, profile_id)"
AGAIN += " WHERE job_id = %s"
JOBS = "SELECT status, result, scope->>'id', profile_id FROM pipeline.jobs WHERE job_type = %s ORDER BY enqueue_seq"
NODES = """
SELECT 'community:' || community_id, level, memberships FROM analytics_api.communities_v1
WHERE run_id = %(run)s AND status = 'active'
UNION ALL
SELECT 'concept:' || k.concept_id, 0, k.member_count FROM analytics_api.community_members_v1 m
JOIN graph_api.concepts_v1 k ON k.concept_id = m.concept_id WHERE m.run_id = %(run)s
"""
REBIND = "UPDATE pipeline.corpus_profiles SET profile_id = %s WHERE kind = 'summary'"


def passported(url: str) -> str:
    """The run of the corpus's newest epoch and its community passports, by the real jobs; the run's id."""
    assert detected(url)
    assert described(url)
    schedule(url)
    assert described(url, communities.JOB)
    schedule(url)
    [(run_id,)] = rows(url, "SELECT run_id::text FROM analytics.current_run")
    return str(run_id)


def warm(url: str, run_id: str, levels: tuple[int, ...] = (2,), floor: int = 0) -> list[str]:
    """What 06 §7.4 selects, computed apart from the handler: the run's nodes of `levels` and the `TOP` largest of the
    levels below them, then those of at least `floor` by the same size, in the order they are asked for (the lowest
    level first, then size, reference)."""
    with connect(url) as admin:
        found = admin.execute(NODES, {"run": run_id}).fetchall()
    below = sorted((n for n in found if n[1] < min(levels)), key=lambda n: (-n[2], n[0]))[:TOP]
    chosen = sorted([n for n in found if n[1] in levels] + below, key=lambda n: (n[1], -n[2], n[0]))
    return [n[0] for n in chosen if n[2] >= floor]


def prewarmed(url: str, made: Generator) -> bool:
    """One pre-warm job, if one is claimable, by a description worker that validates its jobs and events."""
    handlers = {prewarm.JOB: prewarm.handler(made)}
    with Worker(role_url(url, "description"), "description", handlers, validate=validate) as worker:
        return worker.run_once()


def rebound(url: str) -> str:
    """Another `summary` profile, registered and not yet bound; its id."""
    with connect(url, "coordinator") as conn:
        given = ("summary", "r", Jsonb(WARM | {"stale_shift": 0.3}))
        [(profile,)] = conn.execute("SELECT pipeline.register_profile(%s, %s, %s)", given).fetchall()
    return str(profile)


def job_id(url: str) -> str:
    [(job,)] = rows(url, "SELECT job_id::text FROM pipeline.jobs WHERE job_type = %s", prewarm.JOB)
    return str(job)


def jobs(url: str) -> list[tuple[Any, ...]]:
    return rows(url, JOBS, prewarm.JOB)


def generated(url: str) -> list[dict[str, Any]]:
    return [e["payload"] for e in logged_events(url) if e["event_type"] == GENERATED]


def summaries_of(url: str) -> dict[str, tuple[str, str]]:
    return {n: (s, o) for n, s, o in rows(url, "SELECT node_ref, state, origin FROM description.summaries")}


def always(text: str = SAFE) -> Chat:
    return Chat(*[(text, "stop")] * 200)


def test_a_run_s_top_level_and_largest_nodes_are_generated_once_and_a_run_that_changes_nothing_prewarms_nothing(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = grown(url, 4, analytics=dict(DEMO["config"]), summary=WARM)
    run_id = passported(url)
    [(status, _, scope, profile)] = jobs(url)
    assert (status, scope, profile) == ("queued", run_id, ids["summary"])
    chat = always()
    selected = warm(url, run_id)
    monkeypatch.setattr(prewarm, "NAMED", len(selected))  # as many as it stores: the event names them
    assert prewarmed(url, generator(url, chat))
    assert len(selected) > TOP and any(n.startswith("community:") for n in selected)
    assert summaries_of(url) == {n: ("fresh", "prewarm") for n in selected}
    assert len(chat.bodies) == len(selected)
    payload = {
        "origin": "prewarm",
        "count": len(selected),
        "summary_profile": ids["summary"],
        "node_refs": sorted(selected),
    }
    [(status, result, _, _)] = jobs(url)
    assert (status, result) == ("succeeded", payload) and generated(url) == [payload]
    assert [e["subject"] for e in logged_events(url) if e["event_type"] == GENERATED] == [f"run:{run_id}"]
    planted(url, {})  # an epoch that changes no concept: a run of equal membership (06 §10 criterion 4)
    second = passported(url)
    assert second != run_id and warm(url, second) == selected
    made = generator(url, chat, concurrency=1)
    assert made.slots.acquire(timeout=0)  # every slot busy with readers: a job with nothing to write does not wait
    done: list[bool] = []
    job = threading.Thread(target=lambda: done.append(prewarmed(url, made)), daemon=True)
    job.start()
    job.join(timeout=30)
    assert done == [True]
    assert summaries_of(url) == {n: ("fresh", "prewarm") for n in selected}  # nothing stale
    assert len(chat.bodies) == len(selected) and generated(url) == [payload]  # nothing generated, no event
    assert [(s, r) for s, r, *_ in jobs(url)] == [("succeeded", payload), ("succeeded", None)]


def test_a_node_smaller_than_the_floor_is_not_prewarmed_and_the_floor_reaches_no_further_down(
    url: str, growth: str
) -> None:
    both = {"levels": [1, 2], "top_n": TOP}
    grown(url, 4, analytics=dict(DEMO["config"]), summary=WARM | {"prewarm": both})
    run_id = passported(url)
    every = warm(url, run_id, (1, 2))
    with connect(url) as admin:
        sizes = {node: size for node, _, size in admin.execute(NODES, {"run": run_id})}
    floor = sorted({sizes[n] for n in every})[1]  # the smallest size of those chosen is below it
    with connect(url, "coordinator") as conn:  # a profile with the floor, bound to the corpus and to its queued job
        given = ("summary", "floor", Jsonb(WARM | {"prewarm": both | {"min_size": floor}}))
        [(profile,)] = conn.execute("SELECT pipeline.register_profile(%s, %s, %s)", given).fetchall()
    with connect(url) as admin:
        admin.execute(REBIND, (profile,))
        admin.execute("UPDATE pipeline.jobs SET profile_id = %s WHERE job_type = %s", (profile, prewarm.JOB))
    assert prewarmed(url, generator(url, always()))
    kept = warm(url, run_id, (1, 2), floor)
    assert set(summaries_of(url)) == set(kept) and 0 < len(kept) < len(every)  # only of those the `top_n` chose


def test_a_summary_turned_stale_an_expired_claim_and_every_summary_after_a_rebind_are_generated_again(
    url: str, growth: str
) -> None:
    grown(url, 4, analytics=dict(DEMO["config"]), summary=WARM)
    run_id = passported(url)
    chat = always()
    assert prewarmed(url, generator(url, chat))
    selected = warm(url, run_id)
    shifted, bare, expired = selected[:3]
    with connect(url, "description") as conn:  # as a refresh does to a node whose members shifted (06 §7.2, §7.3)
        conn.execute("UPDATE description.summaries SET state = 'stale' WHERE node_ref IN (%s, %s)", (shifted, bare))
        conn.execute(  # a claim that a stopped process left behind
            "UPDATE description.summaries SET state = 'generating', generating_until = now() - interval '1 second'"
            " WHERE node_ref = %s",
            (expired,),
        )
    with connect(url) as admin:  # a node without a passport is not selected, its summary stale or not
        admin.execute("DELETE FROM description.passports WHERE node_ref = %s", (bare,))
    job = job_id(url)
    with connect(url) as admin:  # the same run's job, once more
        admin.execute(AGAIN, (None, job))
    before = len(chat.bodies)
    assert prewarmed(url, generator(url, chat))
    assert len(chat.bodies) - before == 2
    assert [summaries_of(url)[n] for n in (shifted, bare, expired)] == [("fresh", "prewarm"), ("stale", "prewarm")] + [
        ("fresh", "prewarm")
    ]
    profile = rebound(url)
    with connect(url) as admin:  # a rebind, and the job queued before it, once more
        admin.execute(REBIND, (profile,))
        admin.execute(AGAIN, (None, job))
    before = len(chat.bodies)
    assert prewarmed(url, generator(url, chat))  # its profile is no longer bound: nothing
    assert len(chat.bodies) == before
    with connect(url) as admin:  # the job the next run brings under the bound profile
        admin.execute(AGAIN, (profile, job))
    assert prewarmed(url, generator(url, chat))  # every row is of another profile than the bound one: `stale`
    assert len(chat.bodies) - before == len(selected) - 1  # but the node without a passport
    found = rows(url, "SELECT DISTINCT summary_profile FROM description.summaries WHERE node_ref <> %s", bare)
    assert found == [(profile,)]


def test_a_node_that_fails_or_that_another_caller_holds_is_skipped_and_one_the_model_declined_is_not_asked_again(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    grown(url, 4, analytics=dict(DEMO["config"]), summary=WARM | {"prewarm": {"levels": [1, 2], "top_n": TOP}})
    run_id = passported(url)
    selected = warm(url, run_id, (1, 2))  # both levels of communities, and the largest concepts
    assert any(n.startswith("concept:") for n in selected)
    held = selected[0]
    [(profile,)] = rows(url, "SELECT profile_id FROM pipeline.jobs WHERE job_type = %s", prewarm.JOB)
    with connect(url, "description") as conn:  # selected, and refused by the claim: another caller's
        assert summaries.claim(conn, "c", held, profile, LEASE, COOLDOWN) is not None
    busy = {"now": 0, "most": 0}
    lock = threading.Lock()
    ok = always()
    rejected = {"error": {"code": "content_rejected", "message": "declined", "retryable": False}}
    first = {"done": False}

    def chat(request: httpx.Request) -> httpx.Response:
        with lock:
            busy["now"] += 1
            busy["most"] = max(busy["most"], busy["now"])
            refuse, first["done"] = not first["done"], True
        time.sleep(0.2)
        with lock:
            busy["now"] -= 1
        return httpx.Response(422, json=rejected) if refuse else ok(request)

    monkeypatch.setattr(prewarm, "NAMED", 1)  # fewer than it stores: the event names none
    assert prewarmed(url, generator(url, chat, concurrency=2))
    found = summaries_of(url)
    assert found[held][0] == "generating"  # untouched
    [refused] = [n for n, (s, _) in found.items() if s == "failed"]  # whichever was asked first: declined
    stored = sorted(n for n in selected if n not in (held, refused))
    assert refused in selected and all(found[n] == ("fresh", "prewarm") for n in stored)
    [(status, result, _, _)] = jobs(url)
    assert status == "succeeded" and result == {"origin": "prewarm", "count": len(stored), "summary_profile": profile}
    assert busy["most"] == 2  # side by side, never more than the slots
    with connect(url) as admin:  # the job once more, the failed node's cool-down over
        admin.execute(AGAIN, (None, job_id(url)))
    again = always()
    assert prewarmed(url, generator(url, again, cooldown=dt.timedelta(0)))
    assert again.bodies == [] and summaries_of(url)[refused][0] == "failed"  # declined: left to a reader
    with connect(url) as admin:  # a failure of the deployment, not retryable, and the job once more
        failed = '{"code": "upstream_error", "message": "the key was refused", "retryable": false}'
        admin.execute("UPDATE description.summaries SET error = %s WHERE node_ref = %s", (failed, refused))
        admin.execute(AGAIN, (None, job_id(url)))
    assert prewarmed(url, generator(url, again, cooldown=dt.timedelta(0)))
    assert len(again.bodies) == 1 and summaries_of(url)[refused] == ("fresh", "prewarm")


@pytest.mark.parametrize("status, code, retryable", [(502, "upstream_error", True), (404, "not_found", False)])
def test_a_failure_of_the_gateway_stops_the_job_claiming_more_and_its_calls_carry_the_job_s_correlation_id(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch, status: int, code: str, retryable: bool
) -> None:  # a provider that is down, or a route the gateway lacks
    grown(url, 4, analytics=dict(DEMO["config"]), summary=WARM | {"prewarm": {"levels": [1, 2], "top_n": TOP}})
    selected = warm(url, passported(url), (1, 2))
    assert len(selected) > 2
    down = {"error": {"code": code, "message": "the gateway failed", "retryable": retryable}}
    sent: list[str] = []

    def chat(request: httpx.Request) -> httpx.Response:
        sent.append(request.headers["X-Correlation-Id"])
        return httpx.Response(status, json=down)

    monkeypatch.setattr(gateway, "PAUSE", 60.0)  # each call fails once: its pause would end past the deadline
    made = generator(url, chat, concurrency=2)
    slots = asking(made, monkeypatch)
    assert prewarmed(url, made)
    found = summaries_of(url)
    assert len(slots) == len(found) + 1  # the job ends there: no level above asks for a slot, or claims once more
    assert len(sent) == len(found) <= 2 and all(s == "failed" for s, _ in found.values())  # the slots, no more
    codes = rows(url, "SELECT DISTINCT error->>'code' FROM description.summaries")
    assert codes == [("upstream_error",)]  # the gateway's failure, never the node's own not_found
    [(status, result, _, _)] = jobs(url)
    [(correlation,)] = rows(url, "SELECT correlation_id::text FROM pipeline.jobs WHERE job_type = %s", prewarm.JOB)
    assert (status, result, generated(url), set(sent)) == ("succeeded", None, [], {correlation})


def test_a_node_whose_passport_went_before_it_was_asked_for_fails_alone(url: str, growth: str) -> None:
    grown(url, 4, analytics=dict(DEMO["config"]), summary=WARM | {"prewarm": {"levels": [1, 2], "top_n": TOP}})
    selected = warm(url, passported(url), (1, 2))
    assert len(selected) > 2
    ok, gone = always(), selected[1]

    def meanwhile(request: httpx.Request) -> httpx.Response:  # while the first node is written, the next one's goes
        with connect(url) as admin:
            admin.execute("DELETE FROM description.passports WHERE node_ref = %s", (gone,))
        return ok(request)

    assert prewarmed(url, generator(url, meanwhile, concurrency=1))
    found = summaries_of(url)
    assert found.pop(gone)[0] == "failed" and found == {n: ("fresh", "prewarm") for n in selected if n != gone}


@pytest.mark.parametrize("closing", [False, True], ids=["written", "closed meanwhile"])
def test_a_node_that_failed_for_the_gateway_before_is_asked_again_and_its_old_error_stops_nothing(
    url: str, growth: str, closing: bool
) -> None:
    grown(url, 4, analytics=dict(DEMO["config"]), summary=WARM | {"prewarm": {"levels": [1, 2], "top_n": TOP}})
    selected = warm(url, passported(url), (1, 2))
    [(profile,)] = rows(url, "SELECT profile_id FROM pipeline.jobs WHERE job_type = %s", prewarm.JOB)
    down = {"code": "upstream_error", "message": "the provider is down", "retryable": True}
    with connect(url, "description") as conn:  # an earlier failure of the gateway: a claim keeps the row's error
        token = summaries.claim(conn, "c", selected[0], profile, LEASE, COOLDOWN)
        assert token is not None and summaries.fail(conn, "c", selected[0], token, down)
    ok = always()

    def slow(request: httpx.Request) -> httpx.Response:  # the first node is still written when the next is claimed
        time.sleep(0.5 if not ok.bodies else 0)
        if closing and not ok.bodies:  # by another process's refresh: the row keeps the error of the earlier failure
            with connect(url) as admin:
                admin.execute("UPDATE description.summaries SET state = 'closed' WHERE node_ref = %s", selected[:1])
        return ok(request)

    assert prewarmed(url, generator(url, slow, concurrency=2, cooldown=dt.timedelta(0)))
    first = ("closed", None) if closing else ("fresh", "prewarm")
    assert summaries_of(url) == {n: ("fresh", "prewarm") for n in selected} | {selected[0]: first}


def test_a_node_is_claimed_only_once_a_generation_slot_shared_with_readers_is_free(url: str, growth: str) -> None:
    grown(url, 4, analytics=dict(DEMO["config"]), summary=WARM)
    run_id = passported(url)
    chat = always()
    made = generator(url, chat, concurrency=1)
    assert made.slots.acquire(timeout=0)  # a reader's generation holds the one slot
    done: list[bool] = []
    job = threading.Thread(target=lambda: done.append(prewarmed(url, made)))
    job.start()
    time.sleep(0.5)
    assert summaries_of(url) == {} and chat.bodies == []  # nothing claimed while it waits
    made.slots.release()
    job.join(timeout=60)
    assert done == [True] and summaries_of(url) == {n: ("fresh", "prewarm") for n in warm(url, run_id)}
    assert made.slots.acquire(timeout=0)  # the slot is free again


@pytest.mark.parametrize("ending", ["run", "rebind"])
def test_a_job_whose_run_is_no_longer_current_or_whose_profile_is_no_longer_bound_claims_nothing_more(
    url: str, growth: str, ending: str
) -> None:
    grown(url, 4, analytics=dict(DEMO["config"]), summary=WARM)
    passported(url)
    ok = always()
    moved = (passport.sketch(range(10**6, 10**6 + 50), SIZE), Jsonb({"moved": True}))
    end = ("DELETE FROM analytics.current_run", ()) if ending == "run" else (REBIND, (rebound(url),))

    def meanwhile(request: httpx.Request) -> httpx.Response:  # while its first node is written, the run stops being
        with connect(url) as admin:  # current or another profile is bound, and the communities' passports move on
            admin.execute(*end)
            sql = "UPDATE description.passports SET members_sketch = %s, basis = basis || %s WHERE node_ref ~ '^comm'"
            admin.execute(sql, moved)
        return ok(request)

    assert prewarmed(url, generator(url, meanwhile, concurrency=1))
    assert len(ok.bodies) == 1 and list(summaries_of(url).values()) == [("stale", "prewarm")]
    assert jobs(url)[0][1]["count"] == 1  # a summary stored stale is stored
    planted(url, {})
    passported(url)  # a later run, whose job is queued beside the first one's, which is retried
    [first, _] = rows(url, "SELECT job_id FROM pipeline.jobs WHERE job_type = %s ORDER BY enqueue_seq", prewarm.JOB)
    with connect(url) as admin:
        admin.execute(AGAIN, (None, *first))
        admin.execute("UPDATE pipeline.jobs SET available_at = now() + interval '1 hour' WHERE job_id <> %s", first)
    assert prewarmed(url, generator(url, ok))  # the first run is no longer current: nothing
    assert len(ok.bodies) == 1


@pytest.mark.parametrize("given", [None, {"levels": [], "top_n": 0}])
def test_a_corpus_without_a_summary_profile_gets_no_job_and_a_profile_without_levels_prewarms_nothing(
    url: str, growth: str, given: dict[str, Any] | None
) -> None:
    grown(
        url, 4, analytics=dict(DEMO["config"]), **({} if given is None else {"summary": SUMMARY | {"prewarm": given}})
    )
    passported(url)
    if given is None:
        assert jobs(url) == []
    else:
        chat = always()
        assert prewarmed(url, generator(url, chat))
        assert (
            chat.bodies == [] and generated(url) == [] and [(s, r) for s, r, *_ in jobs(url)] == [("succeeded", None)]
        )


def test_a_job_writes_a_domain_once_from_the_descriptions_it_gave_its_parts_first(url: str, growth: str) -> None:
    config = SOURCED | {"prewarm": {"levels": [2], "top_n": TOP}}
    grown(url, 4, analytics=dict(DEMO["config"]), summary=config)
    selected = warm(url, passported(url))
    chat = Chat(*[(paragraphs(*BY_FOUR), "stop")] * 40)

    def slow(request: httpx.Request) -> httpx.Response:
        time.sleep(0.3)
        return chat(request)

    [(profile,)] = rows(url, "SELECT profile_id FROM pipeline.jobs WHERE job_type = %s", prewarm.JOB)
    upgradable, calls = "SELECT node_ref FROM description_api.summaries_v1 WHERE upgradable", list[int]()
    for _ in range(3):  # the cold nodes; a community and its domain, since a topic below is described; none
        before = len(chat.bodies)
        assert prewarmed(url, generator(url, slow))
        calls.append(len(chat.bodies) - before)
        read = {s["ref"]: s["as"] for n in selected[TOP:] for s in row(url, n)["sources"]}
        assert {read[n] for n in selected[:TOP]} == {"description"} and rows(url, upgradable) == []
        if len(calls) == 1:
            topic = row(url, selected[0])["sources"][0]["ref"]
            assert written(url, topic, config, (paragraphs(*BY_FOUR), "stop"), profile=profile)[0] == "fresh"
        with connect(url) as admin:
            admin.execute(AGAIN, (None, job_id(url)))
    assert calls == [len(selected), 1, 0]


@pytest.mark.parametrize("down", [True, False])
def test_an_upgrade_that_fails_keeps_the_text_and_one_the_model_declined_is_not_tried_at_every_run(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch, down: bool
) -> None:
    config = SOURCED | {"prewarm": {"levels": [2], "top_n": 0}}
    grown(url, 4, analytics=dict(DEMO["config"]), summary=config)
    domains = warm(url, passported(url))[TOP:]
    [(profile,)] = rows(url, "SELECT profile_id FROM pipeline.jobs WHERE job_type = %s", prewarm.JOB)
    answer = (paragraphs(*BY_FOUR), "stop")
    assert prewarmed(url, generator(url, Chat(*[answer] * 20))) and len(domains) > 1
    for domain in domains:
        assert written(url, row(url, domain)["sources"][0]["ref"], config, answer, profile=profile)[0] == "fresh"
    monkeypatch.setattr(gateway, "PAUSE", 60.0)
    error = {"code": "upstream_error", "message": "down", "retryable": True}
    refusal, asked, again = httpx.Response(502, json={"error": error}) if down else REJECTED, list[int](), Chat(answer)
    before = rows(url, "SELECT node_ref, state, text FROM description_api.summaries_v1 ORDER BY 1")
    for chat in (lambda _: asked.append(1) or refusal, Chat(*[answer] * 20) if down else again):
        with connect(url) as admin:
            admin.execute(AGAIN, (None, job_id(url)))
        assert prewarmed(url, generator(url, chat, concurrency=1))
        served = rows(url, "SELECT node_ref, state, text FROM description_api.summaries_v1 ORDER BY 1")
        assert served == before
    assert len(asked) == (1 if down else len(domains))  # the gateway's failure ends the job, the model's does not
    kinds = {source["as"] for domain in domains for source in row(url, domain)["sources"][:1]}
    assert kinds == {"description" if down else "passport"} and again.bodies == []


def asking(made: Generator, monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """Whether each slot taken from `made` is asked for as a reader's request."""
    kinds, acquire = list[bool](), made.slots.acquire

    def noted(timeout: float | None = None, request: bool = True) -> bool:
        kinds.append(request)
        return acquire(timeout, request)

    monkeypatch.setattr(made.slots, "acquire", noted)
    return kinds


def test_a_request_takes_the_next_free_slot_before_the_job(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    grown(url, 4, analytics=dict(DEMO["config"]), summary=WARM)
    selected = warm(url, passported(url))
    assert len(selected) > 2
    [(profile,)] = rows(url, "SELECT profile_id FROM pipeline.jobs WHERE job_type = %s", prewarm.JOB)
    ok, last = always(), selected[-1]

    def chat(request: httpx.Request) -> httpx.Response:  # while the first node is written, a reader opens the last one
        if not ok.bodies:
            with connect(url, "description") as conn:
                token = summaries.claim(conn, "c", last, profile, LEASE, COOLDOWN)
            assert token is not None
            made.start("c", last, token, (profile, WARM))
            deadline = time.monotonic() + 10
            while not made.slots.requests:
                assert time.monotonic() < deadline
                time.sleep(0.01)
        return ok(request)

    made = generator(url, chat, concurrency=1)
    kinds = asking(made, monkeypatch)
    assert prewarmed(url, made)
    assert sorted(kinds) == [False] * len(selected) + [True]
    order = rows(url, "SELECT node_ref, origin FROM description.summaries ORDER BY generated_at")
    assert order == [(selected[0], "prewarm"), (last, "on_demand"), *((n, "prewarm") for n in selected[1:-1])]


def test_the_job_takes_a_slot_no_request_waits_for() -> None:
    slots, order = Slots(2), []
    assert slots.acquire(timeout=0) and slots.acquire(timeout=0, request=False)
    assert not slots.acquire(timeout=0) and not slots.requests  # a request that gave up is not waited for

    def take(name: str, request: bool) -> None:
        assert slots.acquire(request=request, timeout=30)
        order.append(name)

    threads = [threading.Thread(target=take, args=given) for given in (("job", False), ("reader", True))]
    for thread in threads:
        thread.start()
    while not slots.requests:
        time.sleep(0.01)
    slots.release()
    threads[1].join(timeout=30)
    time.sleep(0.1)
    assert order == ["reader"]  # though the job waited first
    slots.release()
    threads[0].join(timeout=30)
    assert order == ["reader", "job"] and slots.free == 0
    job = threading.Thread(target=take, args=("job", False), daemon=True)
    job.start()
    time.sleep(0.1)
    with slots.changed:
        slots.requests += 1  # a request not served yet, as two slots come free
        slots.release()
        slots.release()
    time.sleep(0.1)
    assert order[2:] == [] and slots.free == 2  # the job woke, and found it waiting
    with slots.changed:
        slots.requests -= 1
        assert slots.acquire(timeout=0)  # the request served: the job is woken again
    job.join(timeout=5)
    assert order[2:] == ["job"] and slots.free == 0


def test_a_domain_is_written_again_once_after_its_parts_are_described_and_all_after_a_rebind_to_another_language(
    url: str, growth: str
) -> None:
    config = SOURCED | {"prewarm": {"levels": [2], "top_n": 0}}
    grown(url, 4, analytics=dict(DEMO["config"]), summary=config)
    domains = warm(url, passported(url))[TOP:]
    [(profile,)] = rows(url, "SELECT profile_id FROM pipeline.jobs WHERE job_type = %s", prewarm.JOB)
    answer = (paragraphs(*BY_FOUR), "stop")
    chat = Chat(*[answer] * 20)
    assert prewarmed(url, generator(url, chat)) and len(chat.bodies) == len(domains)
    job = job_id(url)
    [part, *_] = [source["ref"] for source in row(url, domains[0])["sources"]]
    assert written(url, part, config, answer, profile=profile)[0] == "fresh"
    calls = []
    for _ in range(2):  # the domain whose part is described now, and then none
        with connect(url) as admin:
            admin.execute(AGAIN, (None, job))
        before = len(chat.bodies)
        assert prewarmed(url, generator(url, chat))
        calls.append(len(chat.bodies) - before)
    assert calls == [1, 0]
    read = [source["as"] for source in row(url, domains[0])["sources"]]
    assert read == ["description"] + ["passport"] * (len(read) - 1)
    texts = dict(rows(url, "SELECT node_ref, text FROM description_api.summaries_v1"))
    with connect(url, "coordinator") as conn:
        given = ("summary", "uk", Jsonb(config | {"language": UK}))
        [(other,)] = conn.execute("SELECT pipeline.register_profile(%s, %s, %s)", given).fetchall()
    with connect(url) as admin:
        admin.execute(REBIND, (other,))
    served = rows(url, "SELECT node_ref, state, text, upgradable FROM description_api.summaries_v1")
    assert sorted(served) == sorted((n, "stale", text, False) for n, text in texts.items())
