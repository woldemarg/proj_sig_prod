"""`description.prewarm` (06 §7.4, §10 criterion 4; plan WP8.6). On a corpus grown through the real analytics and
passport jobs, with the job the scheduler queues after a run's community passports: the run's level-2 communities and
its largest nodes below them are generated once, whole, and named by one event; a run on an epoch that changes no
concept pre-warms nothing; a summary turned stale, and every summary after a rebind of `summary`, is generated again;
a node that fails, or that another caller holds, is skipped without failing the job; generations share the process's
slots; a job whose run is no longer current claims nothing more; a corpus without a `summary` profile gets no job."""

import datetime as dt
import threading
import time
from typing import Any

import httpx
import pytest
from contracts import validate
from descriptiontest import BODY, COOLDOWN, DEMO, LEASE, SIZE, SUMMARY, TOKEN, Chat, described, detected, grown, planted
from graphtest import schedule
from ig_common import gateway
from ig_common.worker import Worker
from ig_description import api, communities, passport, prewarm, summaries
from ig_description.generate import GENERATED
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import logged_events
from psycopg.types.json import Jsonb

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


def passported(url: str) -> str:
    """The run of the corpus's newest epoch and its community passports, by the real jobs; the run's id."""
    assert detected(url)
    assert described(url)
    schedule(url)
    assert described(url, communities.JOB)
    schedule(url)
    [(run_id,)] = rows(url, "SELECT run_id::text FROM analytics.current_run")
    return str(run_id)


def warm(url: str, run_id: str, levels: tuple[int, ...] = (2,)) -> list[str]:
    """What 06 §7.4 selects, computed apart from the handler: the run's nodes of `levels` and the `TOP` largest of the
    levels below them, in the order they are asked for (level, size, reference)."""
    with connect(url) as admin:
        found = admin.execute(NODES, {"run": run_id}).fetchall()
    below = sorted((n for n in found if n[1] < min(levels)), key=lambda n: (-n[2], n[0]))[:TOP]
    return [n[0] for n in sorted([n for n in found if n[1] in levels] + below, key=lambda n: (-n[1], -n[2], n[0]))]


def generator(url: str, chat: Any, concurrency: int = 4, cooldown: dt.timedelta = COOLDOWN) -> api.Generator:
    client = gateway.client("http://gateway", "t", "description", httpx.MockTransport(chat))
    return api.Generator(role_url(url, "description"), client, 5.0, LEASE, cooldown, TOKEN.encode(), concurrency)


def prewarmed(url: str, chat: Any, concurrency: int = 4, cooldown: dt.timedelta = COOLDOWN) -> bool:
    """One pre-warm job, if one is claimable, by a description worker that validates its jobs and events."""
    handlers = {prewarm.JOB: prewarm.handler(generator(url, chat, concurrency, cooldown))}
    with Worker(role_url(url, "description"), "description", handlers, validate=validate) as worker:
        return worker.run_once()


def jobs_id(url: str) -> str:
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
    assert prewarmed(url, chat)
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
    assert prewarmed(url, chat)
    assert summaries_of(url) == {n: ("fresh", "prewarm") for n in selected}  # nothing stale
    assert len(chat.bodies) == len(selected) and generated(url) == [payload]  # nothing generated, no event
    assert [(s, r) for s, r, *_ in jobs(url)] == [("succeeded", payload), ("succeeded", None)]


def test_a_summary_turned_stale_and_every_summary_after_a_rebind_are_generated_again(url: str, growth: str) -> None:
    grown(url, 4, analytics=dict(DEMO["config"]), summary=WARM)
    run_id = passported(url)
    chat = always()
    assert prewarmed(url, chat)
    selected = warm(url, run_id)
    shifted, bare = selected[0], selected[1]
    with connect(url, "description") as conn:  # as a refresh does to a node whose members shifted (06 §7.2, §7.3)
        conn.execute("UPDATE description.summaries SET state = 'stale' WHERE node_ref IN (%s, %s)", (shifted, bare))
    with connect(url) as admin:  # a node without a passport is not selected, its summary stale or not
        admin.execute("DELETE FROM description.passports WHERE node_ref = %s", (bare,))
    job = jobs_id(url)
    with connect(url) as admin:  # the same run's job, once more
        admin.execute(AGAIN, (None, job))
    before = len(chat.bodies)
    assert prewarmed(url, chat)
    assert len(chat.bodies) - before == 1 and summaries_of(url)[shifted] == ("fresh", "prewarm")
    assert summaries_of(url)[bare] == ("stale", "prewarm")
    with connect(url, "coordinator") as conn:
        given = ("summary", "r", Jsonb(WARM | {"stale_shift": 0.3}))
        [(rebound,)] = conn.execute("SELECT pipeline.register_profile(%s, %s, %s)", given).fetchall()
    with connect(url) as admin:  # a rebind, and the job queued before it, once more
        admin.execute("UPDATE pipeline.corpus_profiles SET profile_id = %s WHERE kind = 'summary'", (rebound,))
        admin.execute(AGAIN, (None, job))
    before = len(chat.bodies)
    assert prewarmed(url, chat)  # its profile is no longer bound: nothing
    assert len(chat.bodies) == before
    with connect(url) as admin:  # the job the next run brings under the bound profile
        admin.execute(AGAIN, (rebound, job))
    assert prewarmed(url, chat)  # every row is of another profile than the bound one: `stale` in summaries_v1
    assert len(chat.bodies) - before == len(selected) - 1  # but the node without a passport
    assert rows(url, "SELECT DISTINCT summary_profile FROM description.summaries WHERE node_ref <> %s", bare) == [
        (rebound,)
    ]


def test_a_node_that_fails_or_that_another_caller_holds_is_skipped_and_generations_share_the_slots(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    grown(url, 4, analytics=dict(DEMO["config"]), summary=WARM | {"prewarm": {"levels": [1, 2], "top_n": TOP}})
    run_id = passported(url)
    selected = warm(url, run_id, (1, 2))  # both levels of communities, and the largest concepts
    assert any(n.startswith("concept:") for n in selected)
    held, refused = selected[0], selected[1]
    [(profile,)] = rows(url, "SELECT profile_id FROM pipeline.jobs WHERE job_type = %s", prewarm.JOB)
    with connect(url, "description") as conn:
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
    assert prewarmed(url, chat, concurrency=2)
    found = summaries_of(url)
    assert found[held][0] == "generating"  # untouched: another caller's
    assert [n for n, (s, _) in found.items() if s == "failed"] == [refused]  # the first one asked: declined
    stored = sorted(n for n in selected if n not in (held, refused))
    assert all(found[n] == ("fresh", "prewarm") for n in stored)
    [(status, result, _, _)] = jobs(url)
    assert status == "succeeded" and result == {"origin": "prewarm", "count": len(stored), "summary_profile": profile}
    assert busy["most"] == 2  # side by side, never more than the slots
    with connect(url) as admin:  # the job once more, the failed node's cool-down over
        admin.execute(AGAIN, (None, jobs_id(url)))
    again = always()
    assert prewarmed(url, again, cooldown=dt.timedelta(0))
    assert again.bodies == [] and summaries_of(url)[refused][0] == "failed"  # declined once, left to a reader


def test_a_job_whose_run_is_no_longer_current_claims_nothing_more(url: str, growth: str) -> None:
    grown(url, 4, analytics=dict(DEMO["config"]), summary=WARM)
    passported(url)
    ok = always()
    moved = (passport.sketch(range(10**6, 10**6 + 50), SIZE), Jsonb({"moved": True}))

    def ending(request: httpx.Request) -> httpx.Response:  # while its first node is written, the run stops being
        with connect(url) as admin:  # current and the communities' passports move on (06 §7.5)
            admin.execute("DELETE FROM analytics.current_run")
            sql = "UPDATE description.passports SET members_sketch = %s, basis = basis || %s WHERE node_ref ~ '^comm'"
            admin.execute(sql, moved)
        return ok(request)

    assert prewarmed(url, ending, concurrency=1)
    assert len(ok.bodies) == 1 and list(summaries_of(url).values()) == [("stale", "prewarm")]
    assert jobs(url)[0][1]["count"] == 1  # a summary stored stale is stored
    planted(url, {})
    passported(url)  # a later run, whose job is queued beside the first one's, which is retried
    [first, _] = rows(url, "SELECT job_id FROM pipeline.jobs WHERE job_type = %s ORDER BY enqueue_seq", prewarm.JOB)
    with connect(url) as admin:
        admin.execute(AGAIN, (None, *first))
        admin.execute("UPDATE pipeline.jobs SET available_at = now() + interval '1 hour' WHERE job_id <> %s", first)
    assert prewarmed(url, ok)  # the first run is no longer current at the start: nothing
    assert len(ok.bodies) == 1


def test_a_corpus_without_a_summary_profile_gets_no_prewarm_job(url: str, growth: str) -> None:
    grown(url, 4, analytics=dict(DEMO["config"]))
    passported(url)
    assert jobs(url) == []
