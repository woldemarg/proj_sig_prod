"""The operations API (09 §3.2) on a real PostgreSQL, as role `coordinator`, through its HTTP interface.

Each test gets corpus `c` with the growth profile `PROFILE` (the `url` fixture). Test events are validated against the
event contract before they are appended, as their producers would append them.
"""

import hashlib
import time
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from contracts import validator
from fastapi.testclient import TestClient
from ig_coordinator import api
from ig_coordinator.rules import EPOCH, RUN, SEALED
from pgtest import connect, needs_database, role_url
from pipelinetest import GROW, PROFILE, enqueue, envelope, job, publish
from psycopg.types.json import Jsonb

pytestmark = needs_database
ADMIN = {"X-User-Id": "admin-1", "X-User-Roles": "admin"}
OPERATOR = {"X-User-Id": "operator-1", "X-User-Roles": "operator"}


@pytest.fixture
def client(url: str) -> Iterator[TestClient]:
    with TestClient(api.create(role_url(url, "coordinator"))) as client:
        yield client


def seal(seq: int) -> dict[str, Any]:
    payload = {"batch_id": str(uuid.uuid4()), "batch_seq": seq, "chunks_added": 3, "chunks_retired": 0, "documents": 1}
    payload |= {"chunking_profile": "chunking:p@000000000000", "embedding_profile": "embedding:p@000000000000"}
    return envelope(SEALED, f"batch:{seq}", payload)


def sealed(url: str, seq: int) -> int:
    return publish(url, seal(seq))


def epoch(url: str, number: int, through: int) -> int:
    payload = {"epoch": number, "cause": "batch", "through_batch_seq": through, "growth_run": 1, "counts": {}}
    payload |= {"changed_concepts": 4, "changed_entities": 0}
    return publish(url, envelope(EPOCH, f"epoch:{number}", payload))


def racing(url: str, role: str, statement: str, params: tuple[Any, ...], request: Callable[[], Any]) -> Any:
    """The response to `request`, sent while another transaction holds the locks of `statement` and committed after."""
    with ThreadPoolExecutor(1) as pool:
        with connect(url, role) as holder, holder.transaction():
            holder.execute(statement, params)
            response = pool.submit(request)
            time.sleep(0.5)
            assert not response.done()  # it waits for the holder
        return response.result()


def audit(url: str) -> list[tuple[str, str, str]]:
    with connect(url) as admin:
        return admin.execute("SELECT operator, action, target FROM pipeline.audit ORDER BY audit_id").fetchall()


def error(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def test_every_operation_refuses_a_request_without_the_identity_headers(client: TestClient) -> None:
    operations = [
        (method, path.replace("{corpus_id}", "c").replace("{job_id}", str(uuid.uuid4())))
        for path, item in client.app.openapi()["paths"].items()
        if path.startswith("/v1/")
        for method in item
    ]
    assert len(operations) == 10
    for method, path in operations:
        assert error(client.request(method, path)) == (401, "unauthenticated"), (method, path)
    reader = {"X-User-Id": "reader-1", "X-User-Roles": "reader"}
    assert error(client.get("/v1/jobs", headers=reader)) == (403, "forbidden")  # operations need operator


def test_an_admin_registers_a_profile_once_per_configuration_and_the_action_is_audited(
    client: TestClient, url: str
) -> None:
    body = {"kind": "growth", "name": "test", "config": {}}
    response = client.post("/v1/profiles", json=body, headers=ADMIN)
    assert (response.status_code, response.json()) == (201, {"profile_id": PROFILE})
    assert error(client.post("/v1/profiles", json=body, headers=OPERATOR)) == (403, "forbidden")
    assert error(client.post("/v1/profiles", json=body | {"kind": "other"}, headers=ADMIN)) == (400, "invalid_request")
    assert audit(url) == [("admin-1", "register_profile", PROFILE)]


def test_a_repeated_idempotency_key_returns_the_first_response_and_another_request_with_it_conflicts(
    client: TestClient, url: str
) -> None:
    key = {"Idempotency-Key": "k-1"}
    body = {"kind": "analytics", "name": "a", "config": {"levels": 2}}
    first = client.post("/v1/profiles", json=body, headers=ADMIN | key)
    assert first.json() == {"profile_id": "analytics:a@" + hashlib.sha256(b'{"levels": 2}').hexdigest()[:12]}
    again = client.post("/v1/profiles", json=body, headers=ADMIN | key)
    assert (again.status_code, again.json()) == (201, first.json())
    assert len(audit(url)) == 1  # the repeat did not run again
    other = client.post("/v1/profiles", json=body | {"config": {"levels": 3}}, headers=ADMIN | key)
    assert error(other) == (409, "conflict")
    another_user = client.post("/v1/profiles", json=body, headers=ADMIN | key | {"X-User-Id": "admin-2"})
    assert error(another_user) == (409, "conflict")  # never the first user's response
    too_long = client.post("/v1/profiles", json=body, headers=ADMIN | {"Idempotency-Key": "k" * 129})
    assert error(too_long) == (400, "invalid_request")


def corpus(client: TestClient, corpus_id: str, profiles: dict[str, str], title: str = "T") -> Any:
    return client.put(f"/v1/corpora/{corpus_id}", json={"title": title, "profiles": profiles}, headers=ADMIN)


def test_an_admin_creates_a_corpus_binds_and_unbinds_profiles_and_reads_it_back(client: TestClient, url: str) -> None:
    created = corpus(client, "d", {"growth": PROFILE})
    assert created.status_code == 200
    assert created.json() | {"created_at": None} == {
        "corpus_id": "d",
        "title": "T",
        "status": "active",
        "aliases": [],
        "created_at": None,
        "profiles": {"growth": PROFILE},
        "last_sealed_batch": None,
        "last_epoch": None,
        "last_run": None,
    }

    def bound_at() -> list[tuple[Any, ...]]:
        with connect(url) as admin:
            return admin.execute("SELECT kind, bound_at FROM pipeline.corpus_profiles WHERE corpus_id = 'd'").fetchall()

    before = bound_at()
    assert corpus(client, "d", {"growth": PROFILE}).status_code == 200
    assert bound_at() == before  # an unchanged binding keeps its time
    changed = corpus(client, "d", {}, title="U")
    assert (changed.json()["title"], changed.json()["profiles"]) == ("U", {})
    assert client.get("/v1/corpora/d", headers=OPERATOR).json() == changed.json()
    assert [c["corpus_id"] for c in client.get("/v1/corpora", headers=OPERATOR).json()["items"]] == ["c", "d"]
    assert audit(url) == [("admin-1", "put_corpus", "d")] * 3
    refused = client.put("/v1/corpora/e", json={"title": "T", "profiles": {}}, headers=OPERATOR)
    assert error(refused) == (403, "forbidden")


def test_a_corpus_refuses_an_alias_name_an_unknown_or_mismatched_profile_and_a_bad_name(
    client: TestClient, url: str
) -> None:
    with connect(url, "coordinator") as conn:
        conn.execute("INSERT INTO pipeline.corpus_aliases (alias, corpus_id, switched_by) VALUES ('a', 'c', 't')")
    assert error(corpus(client, "a", {})) == (409, "conflict")
    assert error(corpus(client, "d", {"growth": "growth:none@000000000000"})) == (400, "invalid_request")
    assert error(corpus(client, "d", {"analytics": PROFILE})) == (400, "invalid_request")
    assert error(corpus(client, "d", {"other": PROFILE})) == (400, "invalid_request")
    assert "secret-kind" not in corpus(client, "d", {"secret-kind": PROFILE}).text  # a key is input: never echoed
    assert error(corpus(client, "Bad_Name", {})) == (400, "invalid_request")
    assert client.get("/v1/corpora/d", headers=OPERATOR).status_code == 404  # nothing was stored


def test_the_per_batch_kinds_of_a_corpus_are_fixed_from_its_first_sealed_batch(client: TestClient, url: str) -> None:
    with connect(url, "coordinator") as conn:
        [(extractor,)] = conn.execute("SELECT pipeline.register_profile('extractor', 'x', '{}')").fetchall()
        [(other,)] = conn.execute("SELECT pipeline.register_profile('extractor', 'y', '{}')").fetchall()
        [(structural,)] = conn.execute("SELECT pipeline.register_profile('structural', 's', '{}')").fetchall()
        [(resolution,)] = conn.execute("SELECT pipeline.register_profile('resolution', 'r', '{}')").fetchall()
        [(summary,)] = conn.execute("SELECT pipeline.register_profile('summary', 'm', '{}')").fetchall()
    assert corpus(client, "c", {"extractor": extractor, "growth": PROFILE}).status_code == 200  # before any batch
    sealed(url, 1)
    profiles = {"extractor": other, "growth": PROFILE, "summary": summary}  # rebinding; other kinds stay free
    assert corpus(client, "c", profiles).json()["profiles"] == profiles
    refused = corpus(client, "c", {"extractor": other, "resolution": resolution, "structural": structural})
    assert error(refused) == (409, "conflict")
    assert refused.json()["error"]["details"] == {"kinds": ["growth", "resolution", "structural"]}  # one left out
    unbinding = corpus(client, "c", {"growth": PROFILE})  # an unbound per-batch kind could never be bound again
    assert (error(unbinding), unbinding.json()["error"]["details"]) == ((409, "conflict"), {"kinds": ["extractor"]})
    kept = corpus(client, "c", {"extractor": other, "growth": PROFILE})  # another kind is unbound as before
    assert kept.json()["profiles"] == {"extractor": other, "growth": PROFILE}


def test_a_bound_growth_profile_changes_after_the_first_sealed_batch_only_with_its_campaign(
    client: TestClient, url: str
) -> None:
    # 09 §8: the change is a regrow (Stage 3). In place, the next batch's job dies with profile_mismatch, neither a
    # retry (the job keeps its profile) nor a cancel (it is ordered) mends it, and the corpus stops growing.
    with connect(url, "coordinator") as conn:
        [(other,)] = conn.execute("SELECT pipeline.register_profile('growth', 'other', '{}')").fetchall()
    assert corpus(client, "c", {"growth": other}).status_code == 200  # before any batch: free
    assert corpus(client, "c", {"growth": PROFILE}).status_code == 200
    sealed(url, 1)
    refused = corpus(client, "c", {"growth": other})
    assert (error(refused), refused.json()["error"]["details"]) == ((409, "conflict"), {"kinds": ["growth"]})
    assert corpus(client, "c", {"growth": PROFILE}, title="U").json()["profiles"] == {"growth": PROFILE}


def test_a_bound_chunking_or_embedding_profile_changes_only_with_a_new_corpus(client: TestClient, url: str) -> None:
    with connect(url, "coordinator") as conn:
        register = "SELECT pipeline.register_profile(%s, %s, '{}')"
        chunking, other, embedding = (
            conn.execute(register, given).fetchone()[0]
            for given in (("chunking", "p"), ("chunking", "q"), ("embedding", "p"))
        )
    assert corpus(client, "d", {"growth": PROFILE}).status_code == 200
    profiles = {"chunking": chunking, "embedding": embedding}
    assert corpus(client, "d", profiles).status_code == 200  # bound late: no document was registered without them
    changed, unbound = corpus(client, "d", {"chunking": other, "embedding": embedding}), corpus(client, "d", {})
    assert [(error(r), r.json()["error"]["details"]) for r in (changed, unbound)] == [
        ((409, "conflict"), {"kinds": ["chunking"]}),
        ((409, "conflict"), {"kinds": ["chunking", "embedding"]}),
    ]
    assert corpus(client, "d", profiles, title="U").json()["profiles"] == profiles  # kept: the title changes


def test_a_corpus_refuses_the_kinds_whose_jobs_the_scheduler_cannot_coalesce_yet(client: TestClient, url: str) -> None:
    with connect(url, "coordinator") as conn:
        kinds = ("analytics", "passport", "summary")
        profiles = {
            k: conn.execute("SELECT pipeline.register_profile(%s, 'p', '{}')", (k,)).fetchone()[0] for k in kinds
        }
    refused = corpus(client, "d", profiles)
    assert error(refused) == (400, "invalid_request")
    assert refused.json()["error"]["details"] == {"kinds": ["analytics", "passport"]}
    assert corpus(client, "d", {"summary": profiles["summary"]}).status_code == 200


def test_a_corpus_change_stopped_after_its_writes_stores_nothing(
    client: TestClient, url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def stopped(*args: Any) -> None:
        raise RuntimeError("stopped")

    monkeypatch.setattr(api, "_audit", stopped)  # the last write of the change
    assert error(corpus(client, "d", {"growth": PROFILE})) == (500, "internal_error")
    monkeypatch.undo()
    assert error(client.get("/v1/corpora/d", headers=OPERATOR)) == (404, "not_found")


def test_binding_a_per_batch_kind_waits_for_a_batch_being_sealed(client: TestClient, url: str) -> None:
    with connect(url, "coordinator") as conn:
        [(extractor,)] = conn.execute("SELECT pipeline.register_profile('extractor', 'x', '{}')").fetchall()
    statement, event = "SELECT pipeline.publish_event(%s)", Jsonb(seal(1))
    bind = racing(url, "ingestion", statement, (event,), lambda: corpus(client, "c", {"extractor": extractor}))
    assert error(bind) == (409, "conflict")


def test_a_corpus_is_found_by_its_alias_and_summarises_the_newest_batch_epoch_and_run(
    client: TestClient, url: str
) -> None:
    with connect(url, "coordinator") as conn:
        conn.execute("INSERT INTO pipeline.corpus_aliases (alias, corpus_id, switched_by) VALUES ('a', 'c', 't')")
    sealed(url, 1)
    sealed(url, 2)
    epoch(url, 2, 1)
    epoch(url, 3, 1)
    lineage = {"continuation": 0, "birth": 2, "expansion": 0, "contraction": 0, "split": 0, "merge": 0, "death": 0}
    for run in (str(uuid.uuid4()), str(uuid.uuid4())):  # the second is the newest
        payload = {"run_id": run, "based_on_epoch": 3, "levels": 1, "communities_by_level": {"0": 2}}
        payload |= {"lineage": lineage, "analytics_profile": "analytics:p@000000000000"}
        publish(url, envelope(RUN, f"run:{run}", payload))
    found = client.get("/v1/corpora/a", headers=OPERATOR).json()
    assert (found["corpus_id"], found["aliases"]) == ("c", ["a"])
    assert (found["last_sealed_batch"], found["last_epoch"], found["last_run"]) == (2, 3, run)
    assert error(client.get("/v1/corpora/none", headers=OPERATOR)) == (404, "not_found")


def test_progress_lists_each_sealed_batch_with_its_jobs(client: TestClient, url: str) -> None:
    with connect(url, "ingestion") as ingestion, connect(url, "coordinator") as coordinator:
        ingestion.execute(
            "INSERT INTO ingestion.batches (corpus_id, batch_seq, state, sealed_at, chunks_added, chunks_retired,"
            " documents) VALUES ('c', 1, 'sealed', now(), 3, 0, 1), ('c', 2, 'sealed', now(), 2, 0, 1)"
        )
        (job_id,) = enqueue(coordinator, job(1))
    progress = client.get("/v1/corpora/c/progress", headers=OPERATOR).json()
    assert progress["corpus_id"] == "c"
    [first, second] = progress["batches"]
    assert [(j["job_id"], j["job_type"], j["status"], j["attempt"]) for j in first["jobs"]] == [
        (job_id, GROW, "queued", 0)
    ]
    assert (first["batch_seq"], second) == (1, {"batch_seq": 2, "jobs": []})


def test_jobs_are_listed_in_enqueue_order_filtered_and_paged(client: TestClient, url: str) -> None:
    with connect(url, "coordinator") as conn:
        ids = enqueue(conn, job(1), job(2), job(3, key=None, kind="corpus", scope_id="x"))
        conn.execute("UPDATE pipeline.jobs SET status = 'dead' WHERE job_id = %s", (ids[1],))
    page = client.get("/v1/jobs", params={"limit": 2}, headers=OPERATOR).json()
    assert [j["job_id"] for j in page["items"]] == ids[:2]
    rest = client.get("/v1/jobs", params={"limit": 2, "cursor": page["next_cursor"]}, headers=OPERATOR).json()
    assert ([j["job_id"] for j in rest["items"]], rest["next_cursor"]) == (ids[2:], None)
    dead = client.get("/v1/jobs", params={"status": "dead", "corpus_id": "c", "job_type": GROW}, headers=OPERATOR)
    assert [j["job_id"] for j in dead.json()["items"]] == [ids[1]]
    for unmatched in ({"job_type": "graph.publish_epoch"}, {"corpus_id": "d"}):
        assert client.get("/v1/jobs", params=unmatched, headers=OPERATOR).json()["items"] == []
    for row in page["items"]:
        assert set(row) == set(api.Job.model_fields)
    assert error(client.get("/v1/jobs", params={"cursor": "x"}, headers=OPERATOR)) == (400, "invalid_request")
    assert error(client.get("/v1/jobs", params={"limit": 501}, headers=OPERATOR)) == (400, "invalid_request")


def test_a_job_is_read_with_its_error_and_the_events_it_emitted(client: TestClient, url: str) -> None:
    with connect(url, "coordinator") as conn:
        (job_id,) = enqueue(conn, job(1))
        failure = {"code": "internal_error", "message": "m", "retryable": True, "correlation_id": str(uuid.uuid4())}
        conn.execute("UPDATE pipeline.jobs SET status = 'dead', error = %s WHERE job_id = %s", (Jsonb(failure), job_id))
    seq = sealed(url, 1)
    sealed(url, 2)  # another job's
    with connect(url) as admin:  # as complete_job records it
        admin.execute("UPDATE pipeline.events SET job_id = %s WHERE event_seq = %s", (job_id, seq))
    read = client.get(f"/v1/jobs/{job_id}", headers=OPERATOR).json()
    assert (read["job_id"], read["status"], read["error"]) == (job_id, "dead", failure)
    assert [e["event_seq"] for e in read["events"]] == [seq]
    assert error(client.get(f"/v1/jobs/{uuid.uuid4()}", headers=OPERATOR)) == (404, "not_found")
    assert error(client.get("/v1/jobs/not-a-uuid", headers=OPERATOR)) == (400, "invalid_request")


def status(url: str, job_id: str) -> tuple[str, int]:
    with connect(url) as admin:
        row = admin.execute("SELECT status, attempt FROM pipeline.jobs WHERE job_id = %s", (job_id,)).fetchone()
    assert row is not None
    return row


def test_an_operator_retries_a_dead_job_and_nothing_else(client: TestClient, url: str) -> None:
    with connect(url, "coordinator") as conn:
        dead, queued = enqueue(conn, job(1), job(2))
        conn.execute("UPDATE pipeline.jobs SET status = 'dead', attempt = 3 WHERE job_id = %s", (dead,))
    retried = client.post(f"/v1/jobs/{dead}:retry", headers=OPERATOR)
    assert (retried.status_code, retried.json()["status"], retried.json()["attempt"]) == (200, "queued", 0)
    assert error(client.post(f"/v1/jobs/{queued}:retry", headers=OPERATOR)) == (409, "conflict")
    assert error(client.post(f"/v1/jobs/{uuid.uuid4()}:retry", headers=OPERATOR)) == (404, "not_found")
    assert audit(url) == [("operator-1", "retry_job", dead)]


def test_timestamps_are_in_utc_whatever_zone_a_session_starts_in(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PGTZ", "Etc/GMT-9")  # libpq starts every session in this zone
    with connect(url, "coordinator") as conn:
        (dead,) = enqueue(conn, job(1))
        conn.execute("UPDATE pipeline.jobs SET status = 'dead' WHERE job_id = %s", (dead,))
    with TestClient(api.create(role_url(url, "coordinator"))) as client:
        retried = client.post(f"/v1/jobs/{dead}:retry", headers=OPERATOR).json()  # a job read back as JSON
        [listed] = client.get("/v1/corpora", headers=OPERATOR).json()["items"]
    assert retried["created_at"].endswith("Z") and listed["created_at"].endswith("Z")


def test_a_retry_waits_for_a_cancel_in_progress_and_then_conflicts(client: TestClient, url: str) -> None:
    with connect(url, "coordinator") as conn:
        (job_id,) = enqueue(conn, job(1, key=None, kind="corpus", scope_id="1"))
        conn.execute("UPDATE pipeline.jobs SET status = 'dead' WHERE job_id = %s", (job_id,))
    cancel = "UPDATE pipeline.jobs SET status = 'cancelled' WHERE job_id = %s"
    retry = racing(
        url, "coordinator", cancel, (job_id,), lambda: client.post(f"/v1/jobs/{job_id}:retry", headers=OPERATOR)
    )
    assert error(retry) == (409, "conflict")


def test_an_operator_cancels_an_unordered_job_and_a_running_one_loses_its_lease(client: TestClient, url: str) -> None:
    with connect(url, "coordinator") as conn:
        ordered, queued, running, done, dead = enqueue(
            conn, job(1), *(job(n, key=None, kind="corpus", scope_id=str(n)) for n in (2, 3, 4, 5))
        )
        conn.execute("UPDATE pipeline.jobs SET status = 'succeeded' WHERE job_id = %s", (done,))
        conn.execute("UPDATE pipeline.jobs SET status = 'dead' WHERE job_id = %s", (dead,))
        conn.execute(
            "UPDATE pipeline.jobs SET status = 'running', lease_owner = 'w',"
            " lease_expires_at = now() + interval '1 min' WHERE job_id = %s",
            (running,),
        )
    assert error(client.post(f"/v1/jobs/{ordered}:cancel", headers=OPERATOR)) == (409, "conflict")
    assert error(client.post(f"/v1/jobs/{done}:cancel", headers=OPERATOR)) == (409, "conflict")
    for job_id in (queued, running, dead):
        cancelled = client.post(f"/v1/jobs/{job_id}:cancel", headers=OPERATOR)
        assert (cancelled.status_code, cancelled.json()["status"]) == (200, "cancelled")
        assert cancelled.json()["finished_at"] is not None
    with connect(url, "graph") as worker:
        [(alive,)] = worker.execute("SELECT pipeline.heartbeat(%s, 'w', 60)", (running,)).fetchall()
    assert alive is False
    assert status(url, ordered) == ("queued", 0)
    assert audit(url) == [("operator-1", "cancel_job", job_id) for job_id in (queued, running, dead)]


def test_a_cancel_waits_for_a_job_being_completed_and_then_conflicts(client: TestClient, url: str) -> None:
    with connect(url, "coordinator") as conn:
        (job_id,) = enqueue(conn, job(1, key=None, kind="corpus", scope_id="1"))
    complete = "UPDATE pipeline.jobs SET status = 'succeeded' WHERE job_id = %s"
    cancel = racing(
        url, "coordinator", complete, (job_id,), lambda: client.post(f"/v1/jobs/{job_id}:cancel", headers=OPERATOR)
    )
    assert error(cancel) == (409, "conflict")
    assert status(url, job_id) == ("succeeded", 0)


def test_a_retry_or_cancel_repeated_with_its_key_returns_the_first_response(client: TestClient, url: str) -> None:
    with connect(url, "coordinator") as conn:
        (job_id,) = enqueue(conn, job(1, key=None, kind="corpus", scope_id="1"))
    headers = OPERATOR | {"Idempotency-Key": "cancel-1"}
    assert error(client.post(f"/v1/jobs/{job_id}:retry", headers=headers)) == (409, "conflict")  # not dead
    first = client.post(f"/v1/jobs/{job_id}:cancel", headers=headers)  # the refused request kept no key
    assert first.json()["status"] == "cancelled"
    assert client.post(f"/v1/jobs/{job_id}:cancel", headers=headers).json() == first.json()
    assert len(audit(url)) == 1
    assert error(client.post(f"/v1/jobs/{job_id}:retry", headers=headers)) == (409, "conflict")  # another request


def test_events_are_read_in_sequence_order_after_a_sequence_and_paged(client: TestClient, url: str) -> None:
    seqs = [sealed(url, n) for n in (1, 2, 3)]
    page = client.get("/v1/corpora/c/events", params={"limit": 2}, headers=OPERATOR).json()
    assert ([e["event_seq"] for e in page["items"]], page["next_after_seq"]) == (seqs[:2], seqs[1])
    rest = client.get("/v1/corpora/c/events", params={"after_seq": seqs[1]}, headers=OPERATOR).json()
    assert ([e["event_seq"] for e in rest["items"]], rest["next_after_seq"]) == (seqs[2:], None)
    for event in page["items"]:
        validator("events").validate(event)
    assert error(client.get("/v1/corpora/none/events", headers=OPERATOR)) == (404, "not_found")


def test_ready_needs_the_migrations_this_release_reads(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    assert client.get("/ready").status_code == 200
    monkeypatch.setattr(api, "SCHEMA_VERSION", 10_000)
    assert error(client.get("/ready")) == (503, "dependency_unavailable")


def test_an_unreachable_database_makes_the_api_unavailable_and_the_process_stays_alive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api, "POOL_WAIT", 1)
    with TestClient(api.create("postgresql://nobody@127.0.0.1:1/none?connect_timeout=1")) as client:
        assert client.get("/health").status_code == 200
        assert error(client.get("/ready")) == (503, "dependency_unavailable")
        unavailable = client.get("/v1/jobs", headers=OPERATOR)
        assert error(unavailable) == (503, "dependency_unavailable")
        assert unavailable.json()["error"]["retryable"] is True


def test_metrics_report_the_queue_and_the_lags_from_the_database(client: TestClient, url: str) -> None:
    changes = (
        "status = 'succeeded', attempt = 2, started_at = now() - interval '3 s', finished_at = now()",
        "status = 'running', attempt = 1, lease_owner = 'w', lease_expires_at = now() + interval '1 min'",
        "available_at = now() - interval '10 min'",
        "available_at = now() + interval '1 hour'",  # backing off: not waiting yet
    )
    jobs = (job(1), job(2), job(3), job(4) | {"job_type": "graph.publish_epoch"})
    with connect(url, "coordinator") as conn:
        for job_id, change in zip(enqueue(conn, *jobs), changes, strict=True):
            conn.execute(f"UPDATE pipeline.jobs SET {change} WHERE job_id = %s", (job_id,))
        conn.execute(
            "INSERT INTO pipeline.consumer_cursors (consumer, corpus_id, event_seq) VALUES ('scheduler', 'c', 1)"
        )
    for n in (1, 2, 3):
        sealed(url, n)
    epoch(url, 5, 1)
    lines = client.get("/metrics").text.splitlines()
    assert "# TYPE pipeline_oldest_queued_seconds gauge" in lines
    metrics = {name: float(value) for name, value in (line.rsplit(" ", 1) for line in lines if line[0] != "#")}
    grow = {name.split("{")[0]: value for name, value in metrics.items() if name.endswith(f'{{job_type="{GROW}"}}')}
    assert 600 <= grow.pop("pipeline_oldest_queued_seconds") < 700
    assert grow == {
        "pipeline_jobs_queued": 1,
        "pipeline_jobs_running": 1,
        "pipeline_jobs_dead": 0,
        "pipeline_jobs_succeeded": 1,
        "pipeline_succeeded_job_seconds": 3,
        "pipeline_succeeded_job_attempts": 2,
    }
    assert metrics['pipeline_oldest_queued_seconds{job_type="graph.publish_epoch"}'] == 0  # none waits yet
    assert metrics['pipeline_jobs_queued{job_type="navigation.build_layout"}'] == 0  # every job type is reported
    assert metrics['pipeline_scheduler_lag_events{corpus_id="c"}'] == 3  # four events, the scheduler read one
    assert metrics['pipeline_lag_batches{corpus_id="c"}'] == 2  # sealed through 3, the newest epoch through 1
