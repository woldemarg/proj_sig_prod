"""The operations API (09 §3.2) on a real PostgreSQL, as role `coordinator`, through its HTTP interface.

Each test gets corpus `c` with the growth profile `PROFILE` (the `url` fixture). Test events are validated against the
event contract before they are appended, as their producers would append them.
"""

import hashlib
import uuid
from collections.abc import Iterator
from typing import Any, get_args

import pytest
from contracts import validator
from fastapi.testclient import TestClient
from ig_coordinator import api, scheduler
from ig_coordinator.rules import EPOCH, RUN
from ingestiontest import OPERATOR, READER
from pgtest import connect, held, needs_database, role_url
from pipelinetest import GROW, PROFILE, bind, claim_run, enqueue, envelope, job, publish, sealed_event
from psycopg.types.json import Jsonb

pytestmark = needs_database
ADMIN = {"X-User-Id": "admin-1", "X-User-Roles": "admin"}


@pytest.fixture
def client(url: str) -> Iterator[TestClient]:
    with TestClient(api.create(role_url(url, "coordinator"))) as client:
        yield client


def sealed(url: str, seq: int) -> int:
    return publish(url, sealed_event(seq))


def epoch(url: str, number: int, through: int) -> int:
    payload = {"epoch": number, "cause": "batch", "through_batch_seq": through, "growth_run": 1, "counts": {}}
    payload |= {"changed_concepts": 4, "changed_entities": 0}
    return publish(url, envelope(EPOCH, f"epoch:{number}", payload))


def audit(url: str) -> list[tuple[str, str, str]]:
    with connect(url) as admin:
        return admin.execute("SELECT operator, action, target FROM pipeline.audit ORDER BY audit_id").fetchall()


def error(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def test_every_operation_refuses_a_request_without_the_identity_headers(client: TestClient) -> None:
    operations = [
        (
            method,
            path.replace("{corpus_id}", "c")
            .replace("{job_id}", str(uuid.uuid4()))
            .replace("{campaign_id}", str(uuid.uuid4())),
        )
        for path, item in client.app.openapi()["paths"].items()
        if path.startswith("/v1/")
        for method in item
    ]
    assert len(operations) == 14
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


def test_a_summary_profile_of_version_3_without_its_language_is_not_registered(client: TestClient, url: str) -> None:
    def registered(config: dict[str, Any]) -> Any:
        return client.post("/v1/profiles", json={"kind": "summary", "name": "s", "config": config}, headers=ADMIN)

    language = {"tag": "en", "name": "English", "script": "LATIN"}
    for wrong in ({}, {"language": "passages"}, {"language": language | {"script": None}}):
        refused = registered({"prompt": {"version": 3}} | wrong)
        assert error(refused) == (400, "invalid_request") and "`language`" in refused.json()["error"]["message"]
    refused = registered({"prompt": {"version": 4}, "language": language})
    assert error(refused) == (400, "invalid_request") and "`prompt.version`" in refused.json()["error"]["message"]
    assert audit(url) == []  # nothing was stored
    assert registered({"prompt": {"version": 3}, "language": language}).status_code == 201
    assert registered({"prompt": {"version": 2}, "language": "passages"}).status_code == 201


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


def test_a_corpus_created_without_profiles_binds_the_newest_registered_default_of_each_kind(url: str) -> None:
    bind(url, growth=PROFILE)
    with TestClient(api.create(role_url(url, "coordinator"), {"growth": "test", "analytics": "p"})) as client:

        def put(corpus_id: str) -> Any:
            return client.put(f"/v1/corpora/{corpus_id}", json={"title": "T"}, headers=ADMIN)

        unregistered = put("d")
        assert (error(unregistered), unregistered.json()["error"]["details"]) == (
            (409, "conflict"),
            {"kinds": ["analytics"]},
        )
        assert client.get("/v1/corpora/d", headers=OPERATOR).status_code == 404  # nothing was stored
        analytics = register(url, "analytics")["analytics"]
        [newer] = register(url, "growth", name="test", config='{"other": 1}').values()  # the same kind and name, later
        assert put("d").json()["profiles"] == {"growth": newer, "analytics": analytics}
        sealed(url, 1)  # where a binding request that left a kind out would unbind it, and be refused (09 §6)
        assert put("c").json()["profiles"] == {"growth": PROFILE}  # a corpus that exists keeps its bindings
    assert audit(url) == [("admin-1", "put_corpus", "d"), ("admin-1", "put_corpus", "c")]


def test_a_reader_lists_and_reads_the_corpora_and_may_not_create_one(client: TestClient, url: str) -> None:
    bind(url, growth=PROFILE)
    assert [c["corpus_id"] for c in client.get("/v1/corpora", headers=READER).json()["items"]] == ["c"]
    assert client.get("/v1/corpora/c", headers=READER).json()["profiles"] == {"growth": PROFILE}
    assert error(client.put("/v1/corpora/d", json={"title": "T"}, headers=READER)) == (403, "forbidden")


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


def test_a_chunking_profile_longer_than_the_bound_extractor_reads_whole_is_not_bound(url: str) -> None:
    chunks = {
        n: register(url, "chunking", name=f"c{n}", config=f'{{"chunk_size": {n}}}')["chunking"] for n in (960, 961)
    }
    [bounded] = register(url, "extractor", name="m", config='{"max_chunk_chars": 960}').values()
    [unbounded] = register(url, "extractor", name="u").values()  # without the field: not checked (03 §3.1)
    with TestClient(api.create(role_url(url, "coordinator"), {"chunking": "c961", "extractor": "m"})) as client:
        refused = corpus(client, "d", {"chunking": chunks[961], "extractor": bounded})
        assert error(refused) == (400, "invalid_request")
        said = refused.json()["error"]
        assert said["details"] == {
            "chunking": chunks[961],
            "chunk_size": 961,
            "extractor": bounded,
            "max_chunk_chars": 960,
        }
        assert all(str(part) in said["message"] for part in said["details"].values())  # both profiles, both numbers
        assert corpus(client, "d", {"chunking": chunks[960], "extractor": bounded}).status_code == 200
        rebound = corpus(client, "d", {"chunking": chunks[961], "extractor": bounded})
        assert error(rebound) == (409, "conflict")  # the history's refusal first: no shorter chunking gets past it
        assert corpus(client, "e", {"chunking": chunks[961], "extractor": unbounded}).status_code == 200
        assert error(corpus(client, "e", {"chunking": chunks[961], "extractor": bounded})) == (400, "invalid_request")
        assert corpus(client, "f", {"chunking": chunks[961]}).status_code == 200  # no extractor to read the chunks
        assert corpus(client, "h", {}).status_code == 200
        earlier = bind(url, "h", chunking=chunks[961], extractor=bounded)  # as a release before the check bound it
        assert corpus(client, "h", earlier | {"growth": PROFILE}).status_code == 200  # its other kinds still change
        defaults = client.put("/v1/corpora/g", json={"title": "T"}, headers=ADMIN)
        assert error(defaults) == (400, "invalid_request")  # the deployment's defaults are held to it too
        assert client.get("/v1/corpora/g", headers=OPERATOR).status_code == 404  # nothing was stored


TYPES = {"entities": [{"label": " code ", "description": "a serial number"}, {"label": "place"}], "threshold": 0.3}


def test_a_corpus_created_with_its_own_entity_types_binds_the_default_extractor_under_them(url: str) -> None:
    base = '{"models": {"default": {"name": "m"}}, "routing": {}, "labels": ["person"], "threshold": 0.5}'
    [default] = register(url, "extractor", name="m", config=base).values()
    with TestClient(api.create(role_url(url, "coordinator"), {"extractor": "m"})) as client:

        def put(corpus_id: str, **body: Any) -> Any:
            return client.put(f"/v1/corpora/{corpus_id}", json={"title": "T", **body}, headers=ADMIN)

        bound = put("d", entity_types=TYPES).json()["profiles"]["extractor"]
        assert bound.startswith("extractor:custom@")
        with connect(url) as conn:
            [(config,)] = conn.execute(
                "SELECT config FROM pipeline.profiles WHERE profile_id = %s", (bound,)
            ).fetchall()
        assert config == {
            "models": {"default": {"name": "m"}},
            "routing": {},
            "labels": ["code", "place"],
            "descriptions": {"code": "a serial number"},
            "threshold": 0.3,
        }
        assert put("e").json()["profiles"] == {"extractor": default}  # another corpus keeps the default
        assert error(put("d", entity_types=TYPES)) == (409, "conflict")  # only at the creation
        assert error(put("f", entity_types=TYPES, profiles={"extractor": default})) == (400, "invalid_request")
        for wrong in (
            {"entities": []},
            {"entities": [{"label": f"l{n}"} for n in range(26)]},
            {"entities": [{"label": "a"}, {"label": "a "}]},
            {"entities": [{"label": "a"}, {"label": "b", "description": "a"}]},  # the model would read `a` twice
            {"entities": [{"label": " "}]},
            {"entities": [{"label": "a", "description": "x" * 300}, {"label": "b", "description": "y" * 201}]},
            {"entities": [{"label": "a", "examples": ["x"]}]},
            {"entities": [{"label": "a"}], "threshold": 1},
        ):
            assert error(put("f", entity_types=wrong)) == (400, "invalid_request")
        assert client.get("/v1/corpora/f", headers=OPERATOR).status_code == 404  # nothing was stored
        longest = {"entities": [{"label": "a", "description": "x" * 300}, {"label": "b", "description": "y" * 200}]}
        assert put("g", entity_types=longest).status_code == 200
    assert audit(url)[:2] == [("admin-1", "register_profile", bound), ("admin-1", "put_corpus", "d")]


def test_entity_types_need_a_default_extractor(client: TestClient) -> None:
    answer = client.put("/v1/corpora/d", json={"title": "T", "entity_types": TYPES}, headers=ADMIN)
    assert error(answer) == (400, "invalid_request")


def test_the_per_batch_kinds_of_a_corpus_are_fixed_from_its_first_sealed_batch(client: TestClient, url: str) -> None:
    with connect(url, "coordinator") as conn:
        [(extractor,)] = conn.execute("SELECT pipeline.register_profile('extractor', 'x', '{}')").fetchall()
        [(other,)] = conn.execute("SELECT pipeline.register_profile('extractor', 'y', '{}')").fetchall()
        [(structural,)] = conn.execute("SELECT pipeline.register_profile('structural', 's', '{}')").fetchall()
        [(resolution,)] = conn.execute("SELECT pipeline.register_profile('resolution', 'r', '{}')").fetchall()
        [(summary,)] = conn.execute("SELECT pipeline.register_profile('summary', 'm', '{}')").fetchall()
    assert corpus(client, "c", {"extractor": extractor, "growth": PROFILE}).status_code == 200  # before any batch
    sealed(url, 1)
    swapped = corpus(client, "c", {"extractor": other, "growth": PROFILE})  # a bound one changes by a campaign
    assert (error(swapped), swapped.json()["error"]["details"]) == ((409, "conflict"), {"kinds": ["extractor"]})
    profiles = {"extractor": extractor, "growth": PROFILE, "summary": summary}  # other kinds stay free
    assert corpus(client, "c", profiles).json()["profiles"] == profiles
    refused = corpus(client, "c", {"extractor": extractor, "resolution": resolution, "structural": structural})
    assert error(refused) == (409, "conflict")
    assert refused.json()["error"]["details"] == {"kinds": ["growth", "resolution", "structural"]}  # one left out
    unbinding = corpus(client, "c", {"growth": PROFILE})  # an unbound per-batch kind could never be bound again
    assert (error(unbinding), unbinding.json()["error"]["details"]) == ((409, "conflict"), {"kinds": ["extractor"]})
    kept = corpus(client, "c", {"extractor": extractor, "growth": PROFILE})  # another kind is unbound as before
    assert kept.json()["profiles"] == {"extractor": extractor, "growth": PROFILE}


def test_a_sealed_corpus_binds_windows_beside_all_that_it_binds(client: TestClient, url: str) -> None:
    ids = {}
    with connect(url, "coordinator") as conn:
        for kind in get_args(api.ProfileKind):
            [(ids[kind],)] = conn.execute("SELECT pipeline.register_profile(%s, 'x', '{}')", (kind,)).fetchall()
    before = {kind: profile for kind, profile in ids.items() if kind != "windows"}
    assert corpus(client, "c", before).json()["profiles"] == before
    sealed(url, 1)
    read = client.get("/v1/corpora/c", headers=OPERATOR).json()  # as an operator binds it: the whole map, and one more
    assert corpus(client, "c", read["profiles"] | {"windows": ids["windows"]}).json()["profiles"] == ids
    assert corpus(client, "c", before).json()["profiles"] == before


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


def register(url: str, *kinds: str, name: str = "p", config: str = "{}") -> dict[str, str]:
    with connect(url, "coordinator") as conn:
        query = "SELECT pipeline.register_profile(%s, %s, %s)"
        return {k: conn.execute(query, (k, name, config)).fetchone()[0] for k in kinds}


def completed(url: str, based_on: int) -> str:
    """Appends a run's completion on epoch `based_on`; the run's id."""
    run = str(uuid.uuid4())
    lineage = {"continuation": 0, "birth": 2, "expansion": 0, "contraction": 0, "split": 0, "merge": 0, "death": 0}
    payload = {"run_id": run, "based_on_epoch": based_on, "levels": 1, "communities_by_level": {"0": 2}}
    payload |= {"lineage": lineage, "analytics_profile": "analytics:p@000000000000"}
    publish(url, envelope(RUN, f"run:{run}", payload))
    return run


def test_analytics_and_passport_are_fixed_each_from_its_own_first_job(client: TestClient, url: str) -> None:
    profiles = register(url, "analytics", "passport", "summary")
    others = register(url, "analytics", "passport", name="q")
    bound = {"analytics": profiles["analytics"], "growth": PROFILE}
    assert corpus(client, "c", bound).status_code == 200
    sealed(url, 1)  # fixes the per-batch kinds, not these two
    assert corpus(client, "c", bound | {"analytics": others["analytics"]}).status_code == 200  # before its job: free
    assert corpus(client, "c", bound).status_code == 200

    def asked(number: int) -> list[tuple[str, str, str, int]]:
        epoch(url, number, 1)
        with connect(url, "coordinator") as conn:
            scheduler.schedule(conn, "c")
        with connect(url) as admin:
            query = "SELECT job_type, profile_id, status, sequence FROM pipeline.jobs WHERE job_type <> %s ORDER BY 1"
            return admin.execute(query, (GROW,)).fetchall()

    def refused(kind: str, kept: dict[str, str]) -> None:
        unbound = {name: profile for name, profile in kept.items() if name != kind}
        for change in (kept | {kind: others[kind]}, unbound):  # changed, or omitted and so unbound
            answer = corpus(client, "c", change)
            assert (error(answer), answer.json()["error"]["details"]) == ((409, "conflict"), {"kinds": [kind]})

    assert asked(1) == [("analytics.detect_communities", profiles["analytics"], "queued", 1)]  # under the bound one
    refused("analytics", bound)
    for passport in (others["passport"], profiles["passport"]):  # a run's job does not fix the passport profile
        assert corpus(client, "c", bound | {"passport": passport}).status_code == 200
    bound |= {"passport": profiles["passport"]}
    assert asked(2) == [  # the run raised to the newer epoch; the refresh asked under the bound passport profile
        ("analytics.detect_communities", profiles["analytics"], "queued", 2),
        ("description.refresh_concepts", profiles["passport"], "queued", 2),
    ]
    refused("analytics", bound)
    refused("passport", bound)
    kept = bound | {"summary": profiles["summary"]}  # other kinds stay free
    assert corpus(client, "c", kept).json()["profiles"] == kept


def run_analytics(client: TestClient, corpus_id: str = "c") -> Any:
    return client.post(f"/v1/corpora/{corpus_id}/analytics:run", headers=OPERATOR)


def test_an_operator_s_run_is_the_key_s_job_for_the_newest_epoch_enqueued_raised_or_found(
    client: TestClient, url: str
) -> None:
    analytics = register(url, "analytics")["analytics"]
    unbound = run_analytics(client)
    assert error(unbound) == (409, "conflict") and "unbound" in unbound.json()["error"]["message"]
    corpus(client, "c", {"analytics": analytics, "growth": PROFILE})
    no_epoch = run_analytics(client)
    assert error(no_epoch) == (409, "conflict") and "epoch" in no_epoch.json()["error"]["message"]
    epoch(url, 1, 1)
    first = run_analytics(client)
    shown = (first.status_code, first.json()["scope"], first.json()["status"], first.json()["input"])
    assert shown == (202, {"kind": "epoch", "id": "1"}, "queued", {"epoch": 1})
    epoch(url, 2, 1)
    raised = run_analytics(client).json()
    assert (raised["job_id"], raised["scope"]["id"]) == (first.json()["job_id"], "2")
    assert run_analytics(client).json()["job_id"] == raised["job_id"]  # already there: found
    with connect(url, "coordinator") as conn:
        conn.execute(
            "INSERT INTO pipeline.campaigns (campaign_id, corpus_id, kind, from_profile, to_profile, status,"
            " created_by) VALUES (gen_random_uuid(), 'c', 'regrow', %s, %s, 'running', 't')",
            (PROFILE, PROFILE),
        )
        beside = run_analytics(client)
        assert error(beside) == (409, "conflict") and "campaign" in beside.json()["error"]["message"]
        conn.execute("UPDATE pipeline.campaigns SET status = 'cancelled'")
    with connect(url) as admin:
        admin.execute("UPDATE pipeline.jobs SET status = 'dead'")
    dead = run_analytics(client)
    assert (error(dead), dead.json()["error"]["details"]) == ((409, "conflict"), {"job_id": raised["job_id"]})
    assert [a for a in audit(url) if a[1] == "run_analytics"] == [("operator-1", "run_analytics", "c")] * 3
    assert error(run_analytics(client, "none")) == (404, "not_found")


def test_an_operator_s_run_waits_for_a_run_being_failed_and_then_conflicts(client: TestClient, url: str) -> None:
    corpus(client, "c", {"analytics": register(url, "analytics")["analytics"], "growth": PROFILE})
    epoch(url, 1, 1)
    run_analytics(client)
    claimed = claim_run(url)
    epoch(url, 2, 1)
    failure = {"retryable": False, "code": "internal_error", "message": "failed"}
    failing = ("SELECT pipeline.fail_job(%s, 'w', %s)", (claimed, Jsonb(failure)))
    [answer] = held(url, [failing], lambda: run_analytics(client), role="analytics")
    assert (error(answer), answer.json()["error"]["details"]) == ((409, "conflict"), {"job_id": claimed})


def test_an_operator_s_run_waits_for_a_scheduler_pass_and_returns_the_job_it_enqueued(
    client: TestClient, url: str
) -> None:
    analytics = register(url, "analytics")["analytics"]
    corpus(client, "c", {"analytics": analytics, "growth": PROFILE})
    epoch(url, 1, 1)
    run_analytics(client)
    epoch(url, 2, 1)
    key = "analytics.detect_communities|c"
    second = {"job_type": "analytics.detect_communities", "corpus_id": "c", "scope": {"kind": "epoch", "id": "2"}}
    second |= {"profile_id": analytics, "ordering_key": key, "sequence": 2, "input": {"epoch": 2}}
    second |= {"correlation_id": str(uuid.uuid4()), "causation_id": str(uuid.uuid4())}
    a_pass = [(scheduler.HOLD, ("c",)), ("SELECT pipeline.enqueue_job(%s)", (Jsonb(second),))]
    [answer] = held(url, a_pass, lambda: run_analytics(client), role="coordinator")
    with connect(url) as admin:
        [(enqueued,)] = admin.execute("SELECT job_id::text FROM pipeline.jobs WHERE sequence = 2").fetchall()
    assert (answer.status_code, answer.json()["job_id"]) == (202, enqueued)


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
    sealing = ("SELECT pipeline.publish_event(%s)", (Jsonb(sealed_event(1)),))
    [bind] = held(url, [sealing], lambda: corpus(client, "c", {"extractor": extractor}), role="ingestion")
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
    completed(url, 3)
    run = completed(url, 3)  # the newest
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
    cancel = ("UPDATE pipeline.jobs SET status = 'cancelled' WHERE job_id = %s", (job_id,))
    [retry] = held(url, [cancel], lambda: client.post(f"/v1/jobs/{job_id}:retry", headers=OPERATOR))
    assert error(retry) == (409, "conflict")


def test_an_operator_cancels_an_unordered_job_and_a_running_one_loses_its_lease(client: TestClient, url: str) -> None:
    with connect(url, "coordinator") as conn:
        ordered, queued, running, done, dead, batch = enqueue(
            conn, job(1), *(job(n, key=None, kind="corpus", scope_id=str(n)) for n in (2, 3, 4, 5)), job(6, key=None)
        )
        conn.execute("UPDATE pipeline.jobs SET status = 'succeeded' WHERE job_id = %s", (done,))
        conn.execute("UPDATE pipeline.jobs SET status = 'dead' WHERE job_id = %s", (dead,))
        conn.execute(
            "UPDATE pipeline.jobs SET status = 'running', lease_owner = 'w',"
            " lease_expires_at = now() + interval '1 min' WHERE job_id = %s",
            (running,),
        )
    for refused in (ordered, batch, done):  # a later stage waits for a batch's job, ordered or not (an extraction)
        assert error(client.post(f"/v1/jobs/{refused}:cancel", headers=OPERATOR)) == (409, "conflict")
    for job_id in (queued, running, dead):
        cancelled = client.post(f"/v1/jobs/{job_id}:cancel", headers=OPERATOR)
        assert (cancelled.status_code, cancelled.json()["status"]) == (200, "cancelled")
        assert cancelled.json()["finished_at"] is not None
    with connect(url, "graph") as worker:
        [(alive,)] = worker.execute("SELECT pipeline.heartbeat(%s, 'w', 60)", (running,)).fetchall()
    assert alive is False
    assert status(url, ordered) == status(url, batch) == ("queued", 0)
    assert audit(url) == [("operator-1", "cancel_job", job_id) for job_id in (queued, running, dead)]


def test_a_cancel_waits_for_a_job_being_completed_and_then_conflicts(client: TestClient, url: str) -> None:
    with connect(url, "coordinator") as conn:
        (job_id,) = enqueue(conn, job(1, key=None, kind="corpus", scope_id="1"))
    complete = ("UPDATE pipeline.jobs SET status = 'succeeded' WHERE job_id = %s", (job_id,))
    [cancel] = held(url, [complete], lambda: client.post(f"/v1/jobs/{job_id}:cancel", headers=OPERATOR))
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
