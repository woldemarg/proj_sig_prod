"""Campaigns on a migrated database (09 §6, §8; plan WP3.2): the coordinator's side of `regrow`, `restructure`,
`reresolve` and `repassport`, on stub handlers that emit what the real ones will and write nothing else. A batch job
emits its stage's event; a replay job emits nothing, also when it runs again; a switch job emits its switch event; a
publication emits its epoch, of any cause; a run and the two refreshes of passports emit theirs. The scheduler and the
operations API act as `coordinator`."""

import contextlib
import threading
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from contracts import validate
from fastapi.testclient import TestClient
from graphtest import schedule
from ig_common.worker import Handler, JobFailed, Task, Worker
from ig_coordinator import api, scheduler
from ig_coordinator.rules import (
    BUILT,
    CAMPAIGN,
    EPOCH,
    EXTRACTED,
    GROWN,
    JOB_TYPES,
    PASSPORTS,
    RESOLVED,
    RUN,
    Event,
    evaluate,
)
from ingestiontest import OPERATOR
from pgtest import connect, held, needs_database, role_url, rows
from pipelinetest import Crash, bind, envelope, job, logged_events, once, publish, sealed_event
from psycopg import errors
from psycopg.types.json import Jsonb

pytestmark = needs_database
ADMIN = {"X-User-Id": "admin-1", "X-User-Roles": "admin"}
HOLD = (scheduler.HOLD, ("c",))  # a scheduler pass, or a creation, in progress
KINDS = {"regrow": "growth", "restructure": "structural", "reresolve": "resolution"}  # the kind each rebinds
CAUSES = {"regrow": "rebuild", "restructure": "threshold_sweep", "reresolve": "reresolve"}  # its epoch's cause
STAGES = {"regrow": "graph.grow_latent", "restructure": "graph.build_structural", "reresolve": "entity.resolve"}
EVERY_KIND = {"extractor": {}, "resolution": {}, "structural": {}, "growth": {}}
JOBS = "SELECT job_type, status, campaign_id::text, profile_id, input FROM pipeline.jobs ORDER BY enqueue_seq"
STATUS = "SELECT status FROM pipeline.campaigns WHERE campaign_id = %s"
BOUND = "SELECT profile_id FROM pipeline.corpus_profiles WHERE corpus_id = 'c' AND kind = %s"
PAYLOADS = "SELECT payload FROM pipeline.events WHERE event_type = %s ORDER BY event_seq"
MADE = "SELECT job_type, ordering_key, sequence, input - 'batch_id' FROM pipeline.jobs WHERE campaign_id = %s"
CONCEPTS, COMMUNITIES = "description.refresh_concepts", "description.refresh_communities"


@pytest.fixture
def client(url: str) -> Iterator[TestClient]:
    with TestClient(api.create(role_url(url, "coordinator"))) as client:
        yield client


def stubs(fail: Callable[[dict[str, Any]], bool] = lambda job: False) -> dict[str, Handler]:
    """A handler of each job type; a job that `fail` names dies."""

    def handler(task: Task) -> None:
        job, campaign = task.job, task.job.get("campaign_id")
        if fail(job):
            raise JobFailed("invalid_request", "the stub refuses this job", retryable=False)
        seq, cause, profile = job["input"].get("batch_seq"), job["input"].get("cause", "batch"), job["profile_id"]
        subject, job_type = f"batch:{seq}" if seq else f"corpus:{job['corpus_id']}", job["job_type"]
        if job_type == "entity.extract":
            event_type, payload = EXTRACTED, {"batch_id": job["input"]["batch_id"], "batch_seq": seq}
            payload |= {"texts_extracted": 3, "texts_cached": 0, "items_failed": 0, "extractor_profile": profile}
        elif job_type == "entity.resolve":
            event_type, payload = RESOLVED, {"batch_seq": seq, "cause": cause, "through_change_seq": 10 * (seq or 10)}
            payload |= {"entities_created": 0, "entities_merged": 0, "links_added": 1, "links_removed": 0}
            payload["resolution_profile"] = profile
        elif job_type == "graph.build_structural":
            change = job["input"]["through_change_seq"]
            event_type, payload = BUILT, {"batch_seq": seq, "cause": cause, "through_change_seq": change}
            payload |= {"anchors_bridging": 0, "names_bridging": 0, "comention_edges": 0, "structural_profile": profile}
        elif job_type == "graph.grow_latent":
            if campaign and not job["input"]["switch"]:  # a replay
                with task.finish([]):
                    return
            event_type, payload = GROWN, {"batch_seq": seq, "cause": "rebuild" if campaign else "batch"}
            payload |= {"growth_run": 1, "concepts_total": 4, "concepts_minted": 4, "concepts_merged": 0}
            payload |= {"related_edges": 0, "growth_profile": profile}
        elif job_type == "analytics.detect_communities":
            basis = job["input"]["epoch"]
            event_type, payload = RUN, {"run_id": str(uuid.UUID(int=basis)), "based_on_epoch": basis, "levels": 2}
            payload |= {"communities_by_level": {}, "lineage": {}, "analytics_profile": profile}
        elif job_type in (CONCEPTS, COMMUNITIES):
            given, whole = job["input"], job_type == CONCEPTS
            basis = {"epoch": given["epoch" if whole else "based_on_epoch"], "run_id": given.get("run_id")}
            event_type, payload = PASSPORTS, {"scope": "concepts" if whole else "communities", "basis": basis}
            payload |= {"nodes_updated": 1, "summaries_staled": 0, "passport_profile": profile}
        else:  # graph.publish_epoch
            through = job["input"]["through_batch_seq"] or job["sequence"]
            number = through if cause == "batch" else 100 + job["sequence"]
            event_type, subject = EPOCH, f"epoch:{number}"
            payload = {"epoch": number, "cause": cause, "through_batch_seq": through, "growth_run": 1, "counts": {}}
            payload |= {"changed_concepts": 0, "changed_entities": 0}
        with task.finish([(event_type, subject, payload)]):
            pass

    types = ("entity.extract", "entity.resolve", "graph.build_structural", "graph.grow_latent", "graph.publish_epoch")
    return dict.fromkeys((*types, "analytics.detect_communities", CONCEPTS, COMMUNITIES), handler)


@contextlib.contextmanager
def workers(url: str, handlers: dict[str, Handler]) -> Iterator[Callable[[], bool]]:
    """A worker of each stubbed service, as its own role; a call of what it yields runs one stub job, if any."""
    with contextlib.ExitStack() as stack:
        held = []
        for role in ("entity", "graph", "analytics", "description"):
            mine = {t: h for t, h in handlers.items() if t.startswith(f"{role}.")}
            held.append(stack.enter_context(Worker(role_url(url, role), role, mine, validate=validate)))
        yield lambda: any(worker.run_once() for worker in held)


def settle(url: str, handlers: dict[str, Handler]) -> None:
    """A scheduler pass and one job, until nothing is claimable after a pass."""
    with workers(url, handlers) as one:
        while True:
            schedule(url)
            if not one():
                return


def registered(url: str, kind: str) -> str:
    """Another profile of `kind`: a campaign's `to_profile`."""
    with connect(url, "coordinator") as conn:
        query = "SELECT pipeline.register_profile(%s, 'other', '{\"other\": true}')"
        return str(conn.execute(query, (kind,)).fetchone()[0])


def start(client: TestClient, kind: str, to: str, corpus: str = "c") -> Any:
    return client.post(f"/v1/corpora/{corpus}/campaigns", json={"kind": kind, "to_profile": to}, headers=OPERATOR)


def cancel(client: TestClient, campaign: str) -> Any:
    return client.post(f"/v1/corpora/c/campaigns/{campaign}:cancel", headers=OPERATOR)


def error(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def corpus_with_batches(url: str, count: int, **kinds: dict[str, Any]) -> dict[str, str]:
    profiles = bind(url, **kinds)
    for seq in range(1, count + 1):
        publish(url, sealed_event(seq))
    settle(url, stubs())
    return profiles


@pytest.mark.parametrize("kind", list(KINDS))
def test_a_campaign_holds_its_corpus_rebinds_at_its_switch_and_ends_with_one_epoch_of_its_cause(
    url: str, client: TestClient, kind: str
) -> None:
    before = corpus_with_batches(url, 2, **EVERY_KIND)[KINDS[kind]]
    assert [p["cause"] for (p,) in rows(url, PAYLOADS, EPOCH)] == ["batch", "batch"]
    to = registered(url, KINDS[kind])
    started = start(client, kind, to)
    assert started.status_code == 202
    campaign = started.json()["campaign_id"]
    assert {k: started.json()[k] for k in ("kind", "from_profile", "to_profile", "status", "created_by")} == {
        "kind": kind,
        "from_profile": before,
        "to_profile": to,
        "status": "running",
        "created_by": "operator-1",
    }
    assert rows(url, MADE + " ORDER BY enqueue_seq", campaign) == made(kind, campaign)
    first, made_now = len(rows(url, JOBS)), len(campaign_jobs(url, campaign, ""))  # its jobs are the last made
    publish(url, sealed_event(3))  # sealed before the switch
    held = False
    with workers(url, stubs()) as one:
        for _ in range(30):  # a pass, as after a scheduler restart, then a job
            before = len(rows(url, JOBS))
            schedule(url)
            if rows(url, STATUS, campaign) != [("running",)]:
                break
            if not held and any(t == "graph.publish_epoch" and c == campaign for t, _, c, *_ in rows(url, JOBS)):
                publish(url, sealed_event(4))  # sealed between the switch event and the epoch's
                held = True
            one()
    assert held and rows(url, STATUS, campaign) == [("completed",)]
    during = rows(url, JOBS)[first - made_now : before]  # up to the pass that closed it
    assert {c for _, _, c, *_ in during} == {campaign}  # no normal job beside the campaign
    epochs = campaign_jobs(url, campaign, "graph.publish_epoch")
    assert [(status, job_input["cause"]) for status, job_input in epochs] == [("succeeded", CAUSES[kind])]
    assert [p["cause"] for (p,) in rows(url, PAYLOADS, EPOCH)][2:] == [CAUSES[kind]]  # one epoch, of its cause
    succeeded = len(campaign_jobs(url, campaign, ""))
    payload = {"campaign_id": campaign, "kind": kind, "jobs_succeeded": succeeded, "jobs_dead": 0}
    assert [e["payload"] for e in logged_events(url) if e["event_type"] == CAMPAIGN] == [payload]  # by contract
    shown = client.get(f"/v1/corpora/c/campaigns/{campaign}", headers=OPERATOR).json()
    assert (shown["status"], shown["jobs_succeeded"], shown["jobs_dead"]) == ("completed", succeeded, 0)
    assert rows(url, BOUND, KINDS[kind]) == [(to,)]
    bound = dict(rows(url, "SELECT kind, profile_id FROM pipeline.corpus_profiles WHERE corpus_id = 'c'"))
    assert {(t, p) for t, _, c, p, _ in during} == {(t, bound[JOB_TYPES[t][0]]) for t, *_ in during}
    assert error(cancel(client, campaign)) == (409, "conflict")
    settle(url, stubs())  # the seals it held, scheduled by the closing pass under the binding then in force
    later = [(p, c) for t, _, c, p, i in rows(url, JOBS) if t == STAGES[kind] and i.get("batch_seq") in (3, 4)]
    assert later == [(to, None), (to, None)]
    assert [(p["cause"], p["through_batch_seq"]) for (p,) in rows(url, PAYLOADS, EPOCH)][3:] == [
        ("batch", 3),
        ("batch", 4),
    ]


def made(kind: str, campaign: str) -> list[tuple[Any, ...]]:
    """The jobs a campaign of `kind` makes on a corpus of two batches, as (type, key, sequence, input)."""
    if kind == "regrow":  # a replay per applied batch on the campaign's key, the last its switch
        key = f"graph.grow_latent|c|{campaign}"
        return [("graph.grow_latent", key, seq, {"batch_seq": seq, "switch": seq == 2}) for seq in (1, 2)]
    if kind == "reresolve":  # one job of scope corpus on a key of its own
        return [("entity.resolve", f"entity.resolve|c|{campaign}", 2, {"cause": "reresolve"})]  # the last batch
    sweep = {"batch_seq": None, "through_change_seq": 20, "cause": "threshold_sweep"}  # the stub's offset of batch 2
    return [("graph.build_structural", "graph.build_structural|c", 20, sweep)]  # the stage's key, at its highest


def campaign_jobs(url: str, campaign: str, job_type: str) -> list[tuple[str, dict[str, Any]]]:
    """The campaign's jobs of `job_type`, or of every type for an empty one, as (status, input)."""
    return [(s, i) for t, s, c, _, i in rows(url, JOBS) if c == campaign and job_type in ("", t)]


def test_a_repassport_rebinds_at_its_concept_passports_and_its_community_passports_close_it_and_start_nothing(
    url: str, client: TestClient
) -> None:
    before = corpus_with_batches(url, 2, growth={}, analytics={}, passport={})["passport"]
    bind(url, summary={}, layout={})  # after the run: a settled corpus whose run had no pre-warm and no layout yet
    to, normal = registered(url, "passport"), len(rows(url, JOBS))
    campaign = start(client, "repassport", to).json()["campaign_id"]
    assert rows(url, MADE, campaign) == [(CONCEPTS, f"{CONCEPTS}|c", 2, {"epoch": 2})]  # the stage's key, its highest
    assert error(start(client, "repassport", to)) == (409, "conflict")  # it is open
    with workers(url, stubs()) as one:
        assert one()
    assert rows(url, BOUND, "passport") == [(before,)]
    assert error(cancel(client, campaign)) == (409, "conflict")  # the concept passports are its switch
    schedule(url)
    assert rows(url, BOUND, "passport") == [(to,)] and rows(url, STATUS, campaign) == [("running",)]
    settle(url, stubs())
    assert rows(url, STATUS, campaign) == [("completed",)]
    payload = {"campaign_id": campaign, "kind": "repassport", "jobs_succeeded": 2, "jobs_dead": 0}
    assert rows(url, PAYLOADS, CAMPAIGN) == [(payload,)]
    schedule(url)  # a later pass does not read the campaign's events
    run = {"run_id": str(uuid.UUID(int=2)), "based_on_epoch": 2}
    assert rows(url, JOBS)[normal:] == [
        (CONCEPTS, "succeeded", campaign, to, {"epoch": 2}),
        (COMMUNITIES, "succeeded", campaign, to, run),
    ]  # no layout, which reads no passport, and no pre-warm, which calls the model


def test_without_a_run_a_repassport_rebinds_and_closes_in_the_pass_that_reads_its_concept_passports(
    url: str, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = corpus_with_batches(url, 1, growth={}, passport={})["passport"]
    to = registered(url, "passport")
    campaign = start(client, "repassport", to).json()["campaign_id"]
    publish(url, sealed_event(2))  # held
    with workers(url, stubs()) as one:
        assert one()
    crashed = once(monkeypatch, scheduler, "envelope")
    with pytest.raises(Crash):
        schedule(url)  # stopped between the close and its event
    assert crashed.is_set() and rows(url, STATUS, campaign) == [("running",)]
    assert rows(url, BOUND, "passport") == [(before,)] and rows(url, PAYLOADS, CAMPAIGN) == []
    schedule(url)
    assert rows(url, STATUS, campaign) == [("completed",)] and rows(url, BOUND, "passport") == [(to,)]
    assert [p["jobs_succeeded"] for (p,) in rows(url, PAYLOADS, CAMPAIGN)] == [1]
    assert [(t, c) for t, status, c, *_ in rows(url, JOBS) if status == "queued"] == [("graph.grow_latent", None)]


def test_passports_end_a_repassport_alone_and_a_campaign_of_another_kind_reads_its_own_as_any_event(
    url: str, client: TestClient
) -> None:
    corpus_with_batches(url, 2, growth={}, analytics={}, passport={})
    campaign = start(client, "regrow", registered(url, "growth")).json()["campaign_id"]
    run = str(uuid.UUID(int=2))
    payload = {"scope": "communities", "basis": {"epoch": 2, "run_id": run}, "nodes_updated": 1, "summaries_staled": 0}
    payload["passport_profile"] = registered(url, "passport")
    for layouts in (0, 1):  # its community passports start nothing, then the layout bound meanwhile
        if layouts:
            bind(url, layout={})
        seq = publish(url, envelope(PASSPORTS, f"run:{run}", payload))
        with connect(url) as admin:  # as `complete_job` does for the event of a campaign's job
            admin.execute("UPDATE pipeline.events SET campaign_id = %s WHERE event_seq = %s", (campaign, seq))
        schedule(url)
        assert rows(url, STATUS, campaign) == [("running",)]
        assert len(campaign_jobs(url, campaign, "navigation.build_layout")) == layouts


def test_a_repassport_cancelled_before_its_switch_rebinds_nothing(url: str, client: TestClient) -> None:
    before = corpus_with_batches(url, 1, growth={}, passport={})["passport"]
    campaign = start(client, "repassport", registered(url, "passport")).json()["campaign_id"]
    assert cancel(client, campaign).json()["status"] == "cancelled"
    settle(url, stubs())
    assert rows(url, BOUND, "passport") == [(before,)]
    assert campaign_jobs(url, campaign, "") == [("cancelled", {"epoch": 1})]


def test_a_campaign_whose_replay_died_is_cancelled_and_the_seal_it_held_gets_jobs_under_the_old_profile(
    url: str, client: TestClient
) -> None:
    before = corpus_with_batches(url, 3, growth={})["growth"]
    campaign = start(client, "regrow", registered(url, "growth")).json()["campaign_id"]
    assert [job_input["switch"] for _, job_input in campaign_jobs(url, campaign, "graph.grow_latent")] == [
        False,
        False,
        True,
    ]
    publish(url, sealed_event(4))
    settle(url, stubs(lambda job: job.get("campaign_id") is not None and job["input"]["batch_seq"] == 2))
    assert [s for s, _ in campaign_jobs(url, campaign, "")] == ["succeeded", "dead", "queued"]
    [cancelled] = held(url, [HOLD], lambda: cancel(client, campaign))  # it waits for a pass, or a creation
    assert (cancelled.status_code, cancelled.json()["status"]) == (200, "cancelled")
    assert [s for s, _ in campaign_jobs(url, campaign, "")] == ["succeeded", "cancelled", "cancelled"]
    assert cancel(client, campaign).json()["status"] == "cancelled"  # returned unchanged
    assert rows(url, BOUND, "growth") == [(before,)]  # nothing rebound
    settle(url, stubs())
    later = [(p, c) for t, _, c, p, i in rows(url, JOBS) if t == "graph.grow_latent" and i["batch_seq"] == 4]
    assert later == [(before, None)]
    assert rows(url, PAYLOADS, CAMPAIGN) == []


def test_after_its_switch_job_commits_a_campaign_is_not_cancelled_and_its_dead_job_is_retried(
    url: str, client: TestClient
) -> None:
    corpus_with_batches(url, 2, growth={})
    to = registered(url, "growth")
    campaign = start(client, "regrow", to).json()["campaign_id"]
    with workers(url, stubs()) as one:
        assert one() and one()  # both replays, the switch last, and no scheduler pass yet
    assert error(cancel(client, campaign)) == (409, "conflict")
    settle(url, stubs(lambda job: job.get("campaign_id") is not None and job["job_type"] == "graph.publish_epoch"))
    [(epoch_job,)] = rows(url, "SELECT job_id FROM pipeline.jobs WHERE campaign_id = %s AND status = 'dead'", campaign)
    assert error(cancel(client, campaign)) == (409, "conflict")
    assert client.post(f"/v1/jobs/{epoch_job}:retry", headers=OPERATOR).json()["status"] == "queued"
    settle(url, stubs())
    assert rows(url, STATUS, campaign) == [("completed",)] and rows(url, BOUND, "growth") == [(to,)]
    assert [p["jobs_dead"] for (p,) in rows(url, PAYLOADS, CAMPAIGN)] == [0]


def test_a_cancel_that_commits_while_the_switch_job_runs_rolls_the_switch_back(url: str, client: TestClient) -> None:
    before = corpus_with_batches(url, 1, growth={})["growth"]
    campaign = start(client, "regrow", registered(url, "growth")).json()["campaign_id"]
    writing, cancelled = threading.Event(), threading.Event()

    def switch(task: Task) -> None:
        payload = {"batch_seq": 1, "cause": "rebuild", "growth_run": 2, "concepts_total": 4, "concepts_minted": 4}
        payload |= {"concepts_merged": 0, "related_edges": 0, "growth_profile": task.job["profile_id"]}
        with task.finish([(GROWN, "batch:1", payload)]) as conn:
            conn.execute("INSERT INTO graph.pending_changes VALUES ('c', 1, 'concept:1', 'created')")
            writing.set()
            assert cancelled.wait(10)

    def run() -> bool:
        with Worker(role_url(url, "graph"), "graph", {"graph.grow_latent": switch}, validate=validate) as worker:
            return worker.run_once()

    with ThreadPoolExecutor(1) as pool:
        running = pool.submit(run)
        assert writing.wait(10)
        assert cancel(client, campaign).json()["status"] == "cancelled"  # its jobs are not locked until they complete
        cancelled.set()
        assert running.result()  # its completion is refused: the lease is gone, and its writes with it
    assert rows(url, "SELECT count(*) FROM pipeline.events WHERE campaign_id IS NOT NULL") == [(0,)]
    assert rows(url, "SELECT count(*) FROM graph.pending_changes") == [(0,)]
    assert [s for s, _ in campaign_jobs(url, campaign, "")] == ["cancelled"]
    assert rows(url, BOUND, "growth") == [(before,)]


def test_a_cancel_sent_while_the_switch_job_completes_waits_for_its_commit_and_is_refused(
    url: str, client: TestClient
) -> None:
    corpus_with_batches(url, 1, growth={})
    to = registered(url, "growth")
    campaign = start(client, "regrow", to).json()["campaign_id"]
    with connect(url, "graph") as graph:
        [(claimed,)] = graph.execute("SELECT pipeline.claim_job(%s, 'w', 60)", (["graph.grow_latent"],)).fetchall()
    payload = {"batch_seq": 1, "cause": "rebuild", "growth_run": 2, "concepts_total": 4, "concepts_minted": 4}
    payload |= {"concepts_merged": 0, "related_edges": 0, "growth_profile": to}
    switched = [Jsonb(envelope(GROWN, "batch:1", payload))]
    complete = ("SELECT pipeline.complete_job(%s, 'w', '{}', %s::jsonb[])", (claimed["job_id"], switched))
    [refused] = held(url, [complete], lambda: cancel(client, campaign), role="graph")  # it waits on the job's row
    assert error(refused) == (409, "conflict")
    assert rows(url, STATUS, campaign) == [("running",)]
    assert [s for s, _ in campaign_jobs(url, campaign, "")] == ["succeeded"]


def test_a_creation_whose_pass_closes_the_open_campaign_is_refused_for_what_it_held_and_rolls_the_pass_back(
    url: str, client: TestClient
) -> None:
    corpus_with_batches(url, 1, growth={})
    to = registered(url, "growth")
    campaign = start(client, "regrow", to).json()["campaign_id"]
    publish(url, sealed_event(2))  # held
    with workers(url, stubs()) as one:
        assert one()  # the switch
        schedule(url)
        assert one()  # the epoch: its event is unread
    assert error(start(client, "regrow", to)) == (409, "conflict")  # batch 2's growth is unfinished work
    assert rows(url, STATUS, campaign) == [("running",)]  # the refused creation rolled its pass back
    schedule(url)  # the scheduler's pass does the same: it closes the campaign, then schedules batch 2
    assert rows(url, STATUS, campaign) == [("completed",)]
    later = [(p, c) for t, _, c, p, i in rows(url, JOBS) if t == "graph.grow_latent" and i["batch_seq"] == 2]
    assert later == [(to, None)]


def test_a_corpus_put_waits_for_a_rebinding_and_cannot_undo_it(url: str, client: TestClient) -> None:
    before = corpus_with_batches(url, 1, growth={})["growth"]
    to = registered(url, "growth")
    rebind = ("UPDATE pipeline.corpus_profiles SET profile_id = %s WHERE corpus_id = 'c' AND kind = 'growth'", (to,))
    restated = {"title": "test", "profiles": {"growth": before}}  # as read before the campaign switched
    [put] = held(url, [HOLD, rebind], lambda: client.put("/v1/corpora/c", json=restated, headers=ADMIN))
    assert error(put) == (409, "conflict")  # it reads the binding after the pass, and would change it
    assert rows(url, BOUND, "growth") == [(to,)]


def test_a_campaign_starts_only_on_a_quiet_corpus_that_binds_what_it_needs_and_whose_stage_applied_a_batch(
    url: str, client: TestClient
) -> None:
    growth, structural = registered(url, "growth"), registered(url, "structural")
    with connect(url) as admin:
        admin.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('d', 't')")
    bind(url, "d", structural={})
    assert (error(r := start(client, "restructure", structural, "d")), r.json()["error"]["details"]) == (
        (409, "conflict"),
        {"kinds": ["growth"]},  # every campaign ends with an epoch, a growth job
    )
    passport = registered(url, "passport")
    refused = start(client, "repassport", passport, "d")  # it ends with passports: it needs its own kind alone
    assert (error(refused), refused.json()["error"]["details"]) == ((409, "conflict"), {"kinds": ["passport"]})
    bind(url, "d", passport={})
    refused = start(client, "repassport", passport, "d")  # no passport written yet
    assert error(refused) == (409, "conflict") and not refused.json()["error"].get("details")
    assert error(start(client, "repassport", structural, "d")) == (400, "invalid_request")
    bind(url, growth={})
    assert error(start(client, "regrow", growth)) == (409, "conflict")  # no batch grown yet
    assert error(start(client, "reextract", growth)) == (400, "invalid_request")  # a later stage's
    assert error(start(client, "regrow", structural)) == (400, "invalid_request")  # a profile of another kind
    refused = start(client, "reresolve", registered(url, "resolution"))  # its epoch comes through the build
    assert (error(refused), refused.json()["error"]["details"]) == (
        (409, "conflict"),
        {"kinds": ["resolution", "structural"]},
    )
    publish(url, sealed_event(1))
    settle(url, stubs(lambda job: job["job_type"] == "graph.publish_epoch"))  # grown, and its epoch dead
    assert error(start(client, "regrow", growth)) == (409, "conflict")
    with connect(url) as admin:
        admin.execute("UPDATE pipeline.jobs SET status = 'cancelled' WHERE status = 'dead'")
    document = job(1, key=None, kind="document_version", scope_id="d:1") | {"job_type": "ingestion.process_document"}
    with connect(url, "ingestion") as ingestion:  # a document's processing is not the corpus's stages
        ingestion.execute("SELECT pipeline.enqueue_document_job(%s)", (Jsonb(document),))
    [started] = held(url, [HOLD], lambda: start(client, "regrow", growth))  # it waits for a pass, then makes its own
    assert started.status_code == 202
    assert error(start(client, "regrow", growth)) == (409, "conflict")  # one open campaign: its jobs are unfinished
    with connect(url) as admin, pytest.raises(errors.UniqueViolation):
        insert = "INSERT INTO pipeline.campaigns (campaign_id, corpus_id, kind, status, created_by) VALUES"
        admin.execute(insert + " (%s, 'c', 'restructure', 'running', 't')", (uuid.uuid4(),))
    assert cancel(client, started.json()["campaign_id"]).status_code == 200
    publish(url, sealed_event(2))  # not scheduled yet: the creation schedules it, and its growth is then unfinished
    assert error(start(client, "regrow", growth)) == (409, "conflict")
    settle(url, stubs())
    with connect(url) as admin:  # open with nothing left to run or read, as after a switch that emitted nothing
        admin.execute(insert + " (%s, 'c', 'regrow', 'running', 't')", (uuid.uuid4(),))
    assert error(start(client, "regrow", growth)) == (409, "conflict")


def test_a_scheduler_stopped_in_the_pass_that_reads_the_campaign_s_epoch_completes_it_once(
    url: str, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    corpus_with_batches(url, 1, growth={})
    campaign = start(client, "regrow", registered(url, "growth")).json()["campaign_id"]
    with workers(url, stubs()) as one:
        assert one()  # the switch
        schedule(url)
        assert one()  # the epoch
    crashed: list[str] = []

    def stopped(event: Event, store: Any) -> list[Any]:
        if event.event_type == EPOCH and not crashed:
            crashed.append(event.event_id)
            raise Crash
        return evaluate(event, store)

    monkeypatch.setattr(scheduler, "evaluate", stopped)
    with pytest.raises(Crash):
        schedule(url)
    assert crashed and rows(url, STATUS, campaign) == [("running",)] and rows(url, PAYLOADS, CAMPAIGN) == []
    schedule(url)
    schedule(url)
    assert rows(url, STATUS, campaign) == [("completed",)]
    payload = {"campaign_id": campaign, "kind": "regrow", "jobs_succeeded": 2, "jobs_dead": 0}
    assert rows(url, PAYLOADS, CAMPAIGN) == [(payload,)]
