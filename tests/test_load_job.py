"""A load (02 §7.7, PL-99) on a real PostgreSQL: `submissions:load` opens a submission with its titles and enqueues
`ingestion.load_articles`; the job's handler, the loader, fetches the titles from a recorded source, registers them
through the API with an operator's identity, waits for their document jobs and seals the corpus."""

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from contracts import validate, validator
from fastapi.testclient import TestClient
from ig_common.worker import Task, Worker
from ig_coordinator.api import UNFINISHED
from ig_ingestion import api, loader
from ingestiontest import OPERATOR, READER, ROUTED, SPLITTING, STAND_IN, Gateway, page, run
from pgtest import connect, held, needs_database, role_url
from pipelinetest import bind, logged_events

pytestmark = needs_database
LOAD = "/v1/corpora/c/submissions:load"
SUBMISSIONS = "/v1/corpora/c/submissions"
Pause = Callable[[Task, float], None]


@pytest.fixture
def client(url: str, blobs: Path) -> Iterator[TestClient]:
    """The ingestion API of corpus `c`; its requests carry the load job's identity unless they name another."""
    bind(url, chunking=SPLITTING, embedding=ROUTED)
    app = api.create(role_url(url, "ingestion"), blobs, 2**16, {"text/plain"}, 400)
    with TestClient(app, headers=loader.IDENTITY) as client:
        yield client


def article(title: str) -> httpx.Response:
    return page(title, pageid=1, extract=f"Synthetic text of {title}, ü.")


def error(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def start(client: TestClient, titles: list[str]) -> tuple[str, str]:
    """An operator's load of `titles`: its submission and its job."""
    answer = client.post(LOAD, json={"label": "load", "titles": titles}, headers=OPERATOR)
    assert answer.status_code == 202, answer.text
    return answer.json()["submission_id"], answer.json()["job_id"]


def source(
    answers: dict[str, list[Any]], asked: list[str], during: Callable[[str], None] = lambda title: None
) -> httpx.Client:
    """The article source at `STAND_IN`, answering each title in turn from `answers`; an exception there is raised."""

    def answer(request: httpx.Request) -> httpx.Response:
        assert str(request.url.copy_with(query=None)) == STAND_IN
        asked.append(title := request.url.params["titles"])
        during(title)
        given = answers[title].pop(0)
        if isinstance(given, Exception):
            raise given
        return given

    return httpx.Client(transport=httpx.MockTransport(answer))


def working(url: str, blobs: Path, slept: list[float], stop: float | None = None, max_chunks: int = 400) -> Pause:
    """A pause of the load job, recorded, in which the document worker runs every job it can, sealing by
    `max_chunks`; a pause of `stop` seconds ends the run as a crash would."""

    def pause(task: Task, seconds: float) -> None:
        slept.append(seconds)
        if seconds == stop:
            raise RuntimeError("the process stops")
        while run(url, blobs, Gateway(), max_chunks=max_chunks):
            pass

    return pause


def load(
    url: str,
    api: httpx.Client,
    fetch: httpx.Client,
    pause: Pause,
    lease_seconds: int | None = None,
    ready: loader.Listening | None = None,
) -> bool:
    """One run of the load job on the ingestion API `api`, if it is claimable, by a worker that validates its jobs and
    events."""
    handler = loader.handler(api, fetch, STAND_IN, ready or loader.Listening(api), pause)
    jobs = {loader.JOB: handler}
    with Worker(role_url(url, "ingestion"), "ingestion", jobs, lease_seconds=lease_seconds, validate=validate) as one:
        return one.run_once()


def job(url: str) -> tuple[Any, ...]:
    """The load job's status, attempt, result and error code."""
    with connect(url) as conn:
        query = "SELECT status, attempt, result, error->>'code' FROM pipeline.jobs WHERE job_type = %s"
        return conn.execute(query, (loader.JOB,)).fetchone()


def again(url: str) -> None:
    """The load job's retry due at once, not after its back-off."""
    with connect(url) as conn:
        conn.execute("UPDATE pipeline.jobs SET available_at = now() WHERE job_type = %s", (loader.JOB,))


def titles(url: str, submission: str) -> list[tuple[Any, ...]]:
    """The submission's titles: ordinal, title, its document's external id, why it has none."""
    with connect(url) as conn:
        return conn.execute(
            "SELECT t.ordinal, t.title, d.external_id, t.skipped FROM ingestion.submission_titles t"
            " LEFT JOIN ingestion.documents d USING (document_id) WHERE t.submission_id = %s ORDER BY t.ordinal",
            (submission,),
        ).fetchall()


def documents(url: str) -> list[tuple[Any, ...]]:
    """Every document of the corpus: external id, its versions, its current state, its submission."""
    with connect(url) as conn:
        return conn.execute(
            "SELECT d.external_id, d.current_version, v.state, d.submission_id::text FROM ingestion.documents d"
            " JOIN ingestion.document_versions v"
            " ON (v.document_id, v.document_version) = (d.document_id, d.current_version)"
            " ORDER BY d.external_id"
        ).fetchall()


def test_a_load_request_opens_a_submission_with_its_titles_and_its_job_and_another_conflicts(
    client: TestClient, url: str
) -> None:
    submission, job_id = start(client, ["Beta", "alpha", "Beta"])
    with connect(url) as conn:
        assert conn.execute("SELECT label, declared_documents, job_id::text FROM ingestion.submissions").fetchall() == [
            ("load", 3, job_id)
        ]
        [(queued,)] = conn.execute("SELECT to_jsonb(j) - 'enqueue_seq' FROM pipeline.jobs j").fetchall()
        query = "SELECT profile_id FROM pipeline.corpus_profiles WHERE corpus_id = 'c' AND kind = 'chunking'"
        [(chunking,)] = conn.execute(query).fetchall()
    assert titles(url, submission) == [(1, "Beta", None, None), (2, "alpha", None, None), (3, "Beta", None, None)]
    validator("jobs").validate(queued)
    expected = {
        "job_id": job_id,
        "job_type": loader.JOB,
        "scope": {"kind": "corpus", "id": submission},  # 10 §5: the submission the request opened
        "profile_id": chunking,
        "input": {"submission_id": submission},  # the titles are the service's data, not the job's
        "status": "queued",
    }
    assert {key: queued[key] for key in expected} == expected
    second = client.post(LOAD, json={"label": "again", "titles": ["Gamma"]}, headers=OPERATOR)
    assert (error(second), second.json()["error"]["details"]) == ((409, "conflict"), {"job_id": job_id})
    for body in (
        {"label": "l", "titles": []},
        {"label": "l", "titles": ["t"] * 1001},
        {"label": "l", "titles": [""]},
        {"label": "l", "titles": ["a\x00"]},
        {"label": "l", "titles": ["t" * 1001]},
        {"label": "", "titles": ["t"]},
    ):
        assert error(client.post(LOAD, json=body, headers=OPERATOR)) == (400, "invalid_request"), body
    body = {"label": "l", "titles": ["t"]}
    assert error(client.post(LOAD, json=body, headers={"X-User-Id": "c-1", "X-User-Roles": "curator"})) == (
        403,
        "forbidden",
    )
    assert error(client.post(LOAD.replace("/c/", "/d/"), json=body, headers=OPERATOR)) == (404, "not_found")


def test_a_load_of_a_corpus_without_a_chunking_or_an_embedding_profile_conflicts(url: str, blobs: Path) -> None:
    app = api.create(role_url(url, "ingestion"), blobs, 2**16, {"text/plain"}, 400)
    with TestClient(app) as client:
        refused = client.post(LOAD, json={"label": "l", "titles": ["t"]}, headers=OPERATOR)
        bind(url, chunking=SPLITTING)  # each registration needs the embedding profile too
        again = client.post(LOAD, json={"label": "l", "titles": ["t"]}, headers=OPERATOR)
    assert error(refused) == error(again) == (409, "conflict")
    with connect(url) as conn:
        assert conn.execute("SELECT count(*) FROM ingestion.submissions").fetchone() == (0,)


def test_two_load_requests_at_once_start_one_load(client: TestClient, url: str) -> None:
    lock = "SELECT pg_advisory_xact_lock(hashtext('ingestion.documents'), hashtext('c'))"  # registration's
    body = {"label": "load", "titles": ["Alpha"]}
    responses = held(url, [lock], *[lambda: client.post(LOAD, json=body, headers=OPERATOR)] * 2)
    assert sorted(response.status_code for response in responses) == [202, 409]
    with connect(url) as conn:
        assert conn.execute("SELECT count(*) FROM pipeline.jobs").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM ingestion.submissions").fetchone() == (1,)


def test_a_load_fetches_and_registers_its_titles_waits_for_their_jobs_and_seals_the_corpus(
    client: TestClient, url: str, blobs: Path
) -> None:
    submission, job_id = start(client, ["alpha", "Beta", "Gamma"])
    answers = {
        "alpha": [article("Alpha")],  # the source resolves the title
        "Beta": [httpx.Response(429, headers={"Retry-After": "7"}), article("Beta")],  # waited, no try spent
        "Gamma": [page("Gamma", missing=True)] * 3,
    }

    def during(title: str) -> None:  # the documents are processed while the load still fetches
        if title == "Gamma":
            assert [(external_id, state) for external_id, _, state, _ in documents(url)] == [
                ("Alpha", "ready"),
                ("Beta", "ready"),
            ]
            second = client.post(LOAD, json={"label": "again", "titles": ["Delta"]}, headers=OPERATOR)
            assert (error(second), second.json()["error"]["details"]) == ((409, "conflict"), {"job_id": job_id})

    asked: list[str] = []
    slept: list[float] = []
    with source(answers, asked, during) as fetch:
        assert load(url, client, fetch, working(url, blobs, slept))
    assert asked == ["alpha", "Beta", "Beta", "Gamma", "Gamma", "Gamma"]
    assert slept == [1.5, 7.0, 1.5, 3.0, 6.0]  # every job was done by the end of the fetches: no wait for them
    assert job(url) == ("succeeded", 1, {"documents": 2, "skipped": 1, "batches": [1]}, None)
    skipped = "no article under this title"
    assert titles(url, submission) == [
        (1, "alpha", "Alpha", None),
        (2, "Beta", "Beta", None),
        (3, "Gamma", None, skipped),
    ]
    assert documents(url) == [("Alpha", 1, "ready", submission), ("Beta", 1, "ready", submission)]
    with connect(url) as conn:
        assert conn.execute("SELECT batch_seq, documents FROM ingestion.batches").fetchall() == [(1, 2)]
        chains = "SELECT correlation_id FROM pipeline.jobs UNION SELECT correlation_id FROM pipeline.events"
        assert len(conn.execute(chains).fetchall()) == 1  # its documents' jobs and events and its seal: the load's
    [listed] = client.get(SUBMISSIONS, headers=READER).json()["items"]
    assert (listed["declared_documents"], listed["documents"], listed["job"]) == (
        3,
        {"ready": 2},
        {"job_id": job_id, "status": "succeeded", "result": {"documents": 2, "skipped": 1, "batches": [1]}},
    )
    assert start(client, ["Delta"])  # a finished load holds no other back


def test_a_load_ended_by_its_last_document_is_sealed_in_that_finish_and_completes_with_its_event(
    client: TestClient, url: str, blobs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, job_id = start(client, ["Alpha", "Beta"])
    left: list[int] = []
    seal = loader.seal
    monkeypatch.setattr(loader, "seal", lambda *args: left.extend(seal(*args)))  # what the loader itself seals
    with source({"Alpha": [article("Alpha")], "Beta": [article("Beta")]}, []) as fetch:
        assert load(url, client, fetch, working(url, blobs, []))
    assert left == []  # the last document's finish sealed the rest (02 §7.3)
    result = {"documents": 2, "skipped": 0, "batches": [1]}  # its documents' batches are the load's
    assert job(url) == ("succeeded", 1, result, None)
    [loaded] = [event for event in logged_events(url) if event["event_type"] == loader.LOADED]
    assert (loaded["subject"], loaded["payload"]) == (f"job:{job_id}", result)


def test_a_loads_documents_seal_full_batches_while_it_still_fetches(client: TestClient, url: str, blobs: Path) -> None:
    start(client, ["Alpha", "Beta"])

    def during(title: str) -> None:
        if title == "Beta":  # Alpha's finish filled a batch of the cap while the load runs (02 §7.3)
            with connect(url) as conn:
                assert conn.execute("SELECT batch_seq FROM ingestion.batches").fetchall() == [(1,)]

    with source({"Alpha": [article("Alpha")], "Beta": [article("Beta")]}, [], during) as fetch:
        assert load(url, client, fetch, working(url, blobs, [], max_chunks=1))
    assert job(url)[:3] == ("succeeded", 1, {"documents": 2, "skipped": 0, "batches": [1, 2]})


def test_a_load_run_again_fetches_only_the_titles_without_a_document_and_a_cancelled_job_does_not_hold_it(
    client: TestClient, url: str, blobs: Path
) -> None:
    submission, _ = start(client, ["alpha", "Beta", "Gamma", "Delta"])
    stopped = RuntimeError("the process stops")
    answers = {
        "alpha": [article("Alpha")],
        "Beta": [article("Beta")],
        "Gamma": [stopped, article("Gamma")],
        "Delta": [article("Delta")],
    }
    asked: list[str] = []
    slept: list[float] = []
    with source(answers, asked) as fetch:
        assert load(url, client, fetch, working(url, blobs, slept))  # stopped while it fetches Gamma
        assert job(url)[:2] == ("queued", 1)
        assert [row[2] for row in titles(url, submission)] == ["Alpha", "Beta", None, None]
        again(url)
        assert load(url, client, fetch, working(url, blobs, slept, stop=loader.POLL))  # stopped while it waits
        assert job(url)[:2] == ("queued", 2)
        with connect(url, "ingestion") as conn:  # another worker runs Delta's job: the load waits for it
            claim = "SELECT pipeline.claim_job(%s, 'elsewhere', 60)->>'job_id'"
            [(delta,)] = conn.execute(claim, (["ingestion.process_document"],)).fetchall()

        def cancelled(task: Task, seconds: float) -> None:  # meanwhile an operator cancels it: finished, for the load
            slept.append(seconds)
            with connect(url, "coordinator") as conn:
                assert conn.execute("SELECT pipeline.cancel_job(%s)->>'status'", (delta,)).fetchone() == ("cancelled",)

        again(url)
        assert load(url, client, fetch, cancelled)
    # the source was asked only for the titles without a document, "alpha" not again under its own name
    assert asked == ["alpha", "Beta", "Gamma", "Gamma", "Delta"]
    assert slept == [1.5, 1.5, 1.5, loader.POLL, loader.POLL]
    assert job(url) == ("succeeded", 3, {"documents": 4, "skipped": 0, "batches": [1]}, None)
    assert documents(url) == [
        ("Alpha", 1, "ready", submission),
        ("Beta", 1, "ready", submission),
        ("Delta", 1, "registered", submission),
        ("Gamma", 1, "ready", submission),
    ]
    with connect(url) as conn:
        assert conn.execute("SELECT count(*) FROM ingestion.submissions").fetchone() == (1,)
        assert conn.execute("SELECT batch_seq, documents FROM ingestion.batches").fetchall() == [(1, 3)]


def test_a_title_whose_article_the_corpus_holds_already_counts_in_its_load(
    client: TestClient, url: str, blobs: Path
) -> None:
    plain = client.post(SUBMISSIONS, json={"label": "plain", "declared_documents": 1}, headers=OPERATOR).json()
    fields = {"external_id": "Alpha", "title": "Alpha", "submission_id": plain["submission_id"]}
    upload = {"file": ("source", "Synthetic text of Alpha, ü.".encode(), "text/plain")}  # the article's own text
    assert client.post("/v1/corpora/c/documents", data=fields, files=upload, headers=OPERATOR).status_code == 202
    submission, _ = start(client, ["Alpha"])
    with source({"Alpha": [article("Alpha")]}, []) as fetch:
        assert load(url, client, fetch, working(url, blobs, []))
    assert job(url)[2] == {"documents": 1, "skipped": 0, "batches": [1]}
    assert documents(url) == [("Alpha", 1, "ready", plain["submission_id"])]  # a repeat registers nothing (ING-1)
    listed = client.get(SUBMISSIONS, headers=READER).json()["items"]
    assert [(item["submission_id"], item["documents"]) for item in listed] == [
        (submission, {"ready": 1}),  # held by its title
        (plain["submission_id"], {"ready": 1}),
    ]


def test_a_title_whose_registration_the_api_refuses_is_skipped_and_the_load_goes_on(
    client: TestClient, url: str, blobs: Path
) -> None:
    submission, _ = start(client, ["Alpha", "Empty", "Beta"])
    answers = {"Alpha": [article("Alpha")], "Empty": [page("Empty", pageid=2, extract="")], "Beta": [article("Beta")]}
    with source(answers, []) as fetch:
        assert load(url, client, fetch, working(url, blobs, []))
    assert job(url) == ("succeeded", 1, {"documents": 2, "skipped": 1, "batches": [1]}, None)
    [(_, _, document, reason)] = [row for row in titles(url, submission) if row[1] == "Empty"]
    assert document is None and reason.startswith("POST /v1/corpora/c/documents: 400")  # an empty file


def test_a_registration_that_fails_on_the_services_side_fails_the_attempt_and_records_nothing(
    client: TestClient, url: str, blobs: Path
) -> None:
    submission, _ = start(client, ["Alpha"])
    down = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(503)), base_url="http://api.test")
    with source({"Alpha": [article("Alpha")]}, []) as fetch, down:
        assert load(url, down, fetch, working(url, blobs, []))
    assert job(url)[:2] == ("queued", 1)  # retried after its back-off
    assert titles(url, submission) == [(1, "Alpha", None, None)]  # fetched again then


def test_a_load_that_finds_the_services_own_api_gone_goes_back_unspent_and_waits_for_it(
    client: TestClient, url: str, blobs: Path
) -> None:
    submission, _ = start(client, ["Alpha"])
    asked: list[str] = []

    def closed(request: httpx.Request) -> httpx.Response:  # the listener closed, as at shutdown, then back
        asked.append(request.url.path)
        if request.url.path != "/health":
            raise httpx.ConnectError("connection refused")
        return httpx.Response(200)

    gone = httpx.Client(transport=httpx.MockTransport(closed), base_url="http://api.test")
    ready = loader.Listening(gone)
    ready.up = True  # it had answered before
    with source({"Alpha": [article("Alpha")]}, []) as fetch, gone:
        assert load(url, gone, fetch, working(url, blobs, []), ready=ready)
        assert job(url)[:2] == ("queued", 0)  # back with its attempt unspent
        assert titles(url, submission) == [(1, "Alpha", None, None)]
        assert not ready.up and asked == ["/v1/corpora/c/documents"]
        assert ready() and asked[-1] == "/health"  # claimed again once the API answers


def test_a_seal_that_finds_the_services_own_api_gone_gives_the_load_back_unspent(
    client: TestClient, url: str, blobs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    submission, _ = start(client, ["Alpha"])

    def closed(*args: Any) -> list[int]:
        raise httpx.RemoteProtocolError("server disconnected")

    monkeypatch.setattr(loader, "seal", closed)
    ready = loader.Listening(client)
    ready.up = True  # it had answered before
    with source({"Alpha": [article("Alpha")]}, []) as fetch:
        assert load(url, client, fetch, working(url, blobs, []), ready=ready)
    assert job(url)[:2] == ("queued", 0) and not ready.up
    assert titles(url, submission) == [(1, "Alpha", "Alpha", None)]  # kept: the attempt again only seals


def test_a_load_stopped_after_a_seal_reports_the_batches_an_earlier_attempt_sealed(
    client: TestClient, url: str, blobs: Path
) -> None:
    start(client, ["Alpha", "Gone"])  # Gone is skipped after Alpha finished: the loader seals the rest

    def stopped(response: httpx.Response) -> None:  # the process stops once a seal has committed
        if response.request.url.path.endswith("/batches:seal") and response.status_code == 200:
            raise RuntimeError("the process stops")

    with source({"Alpha": [article("Alpha")], "Gone": [page("Gone", missing=True)] * 6}, []) as fetch:
        client.event_hooks = {"response": [stopped]}
        assert load(url, client, fetch, working(url, blobs, []))
        client.event_hooks = {"response": []}
        assert job(url)[:2] == ("queued", 1)
        again(url)
        assert load(url, client, fetch, working(url, blobs, []))  # nothing is left to seal
    assert job(url) == ("succeeded", 2, {"documents": 1, "skipped": 1, "batches": [1]}, None)


def test_a_load_in_which_no_title_holds_a_document_fails_for_good(client: TestClient, url: str, blobs: Path) -> None:
    submission, _ = start(client, ["Gamma", "Delta"])
    answers = {"Gamma": [page("Gamma", missing=True)] * 3, "Delta": [httpx.ConnectError("no route")] * 3}
    with source(answers, []) as fetch:
        assert load(url, client, fetch, working(url, blobs, []))
    assert job(url) == ("dead", 1, None, "not_found")  # an operator retries it: POST /v1/jobs/{job_id}:retry
    assert titles(url, submission) == [
        (1, "Gamma", None, "no article under this title"),
        (2, "Delta", None, "no route"),
    ]
    with connect(url) as conn:
        assert conn.execute("SELECT count(*) FROM ingestion.batches").fetchone() == (0,)


def test_a_wait_longer_than_the_lease_keeps_the_job(client: TestClient, url: str, blobs: Path) -> None:
    start(client, ["Alpha"])
    answers = {"Alpha": [httpx.Response(429, headers={"Retry-After": "4"}), article("Alpha")]}

    def pause(task: Task, seconds: float) -> None:
        loader.pause(task, seconds)  # a real wait, which the heartbeat outlives
        while run(url, blobs, Gateway()):
            pass

    with source(answers, []) as fetch:
        assert load(url, client, fetch, pause, lease_seconds=2)
    assert job(url)[:2] == ("succeeded", 1)


def test_a_reader_lists_the_submissions_newest_first_and_may_not_start_a_load(client: TestClient, url: str) -> None:
    plain = client.post(SUBMISSIONS, json={"label": "plain", "declared_documents": 1}, headers=OPERATOR)
    submission, job_id = start(client, ["Alpha", "Beta"])
    first = client.get(SUBMISSIONS, params={"limit": 1}, headers=READER).json()
    [newest] = first["items"]
    assert newest | {"created_at": None} == {
        "submission_id": submission,
        "corpus_id": "c",
        "label": "load",
        "declared_documents": 2,
        "created_at": None,
        "documents": {},
        "job": {"job_id": job_id, "status": "queued", "result": None},
    }
    second = client.get(SUBMISSIONS, params={"limit": 1, "cursor": first["next_cursor"]}, headers=READER).json()
    assert [(item["submission_id"], item["job"]) for item in second["items"]] == [(plain.json()["submission_id"], None)]
    last = client.get(SUBMISSIONS, params={"limit": 1, "cursor": second["next_cursor"]}, headers=READER).json()
    assert last == {"items": [], "next_cursor": None}
    refused = client.post(LOAD, json={"label": "l", "titles": ["t"]}, headers=READER)
    assert error(refused) == (403, "forbidden")


def test_a_load_that_is_not_finished_keeps_the_corpus_from_a_campaign(client: TestClient, url: str) -> None:
    start(client, ["Alpha"])
    with connect(url) as conn:
        assert conn.execute(UNFINISHED, ("c",)).fetchone() == (1,)  # 09 §8: the corpus is not quiet
