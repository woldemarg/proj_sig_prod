"""A corpus's epochs and its entity types (plan demo-l4-l2, L2.1; 07 §6.1, PL-108): `GET /status/epochs` and
`GET /status/entity-types` on the small graph of `navigationtest.corpus`. An epoch names the batch it added and its
run: the served one, else a running one, else the latest finished, ties by `run_id`; a run not yet exported is on no
epoch. Pages run from the newest epoch down, and an epoch published meanwhile does not shift them."""

import uuid
from typing import Any

from ingestiontest import READER
from navigationtest import BATCH, EPOCH, C, client, corpus
from pgtest import connect, needs_database
from pipelinetest import bind

pytestmark = needs_database
RUN = (
    "INSERT INTO analytics.runs (run_id, job_id, corpus_id, analytics_profile, based_on_epoch, status, finished_at)"
    " VALUES (%s, gen_random_uuid(), 'c', %s, %s, %s, %s)"
)


def runs(url: str, *planted: tuple[str, int | None, str, str | None]) -> list[str]:
    """Runs of corpus `c` as (profile, epoch, status, finished at); their ids, in the order given."""
    ids = [str(uuid.uuid4()) for _ in planted]
    with connect(url) as admin:
        for run_id, (profile, epoch, status, finished) in zip(ids, planted, strict=True):
            admin.execute(RUN, (run_id, profile, epoch, status, finished))
    return ids


def epochs(answer: dict[str, Any]) -> list[tuple[Any, ...]]:
    """Each listed epoch as (epoch, cause, batch_seq or None, run_id or None, served or None)."""
    return [
        (
            e["epoch"],
            e["cause"],
            e["batch"] and e["batch"]["batch_seq"],
            *((e["run"] or {}).get(k) for k in ("run_id", "served")),
        )
        for e in answer["items"]
    ]


def history(url: str) -> Any:
    """`corpus` with epoch 4 of cause `consolidation`, and runs beside the served `r1` (epoch 1): on 1 a failed one
    that finished after it; on 2 a failed one and a later succeeded one; on 3 a running one and a failed one that
    finished later; on 4 two failed ones that finished together; and a running one not yet exported."""
    m = corpus(url)
    with connect(url) as admin:
        admin.execute(
            "INSERT INTO graph.epochs (corpus_id, epoch, cause, through_batch_seq, growth_run, counts, thresholds,"
            " job_id) VALUES ('c', 4, 'consolidation', 3, %s, '{}', '{}', gen_random_uuid())",
            (m.run,),
        )
    late, early, then = "2026-01-01 10:09", "2026-01-01 10:01", "2026-01-01 10:05"
    with connect(url) as admin:  # the served run finished before the failed one beside it
        admin.execute("UPDATE analytics.runs SET finished_at = %s WHERE run_id = %s", (early, m.r1))
    m.failed1, m.failed2, m.ok2, m.running3, m.failed3, m.tie_a, m.tie_b, m.unexported = runs(
        url,
        ("analytics:x", 1, "failed", late),
        ("analytics:x", 2, "failed", early),
        ("analytics:y", 2, "succeeded", late),
        ("analytics:x", 3, "running", None),
        ("analytics:x", 3, "failed", late),
        ("analytics:x", 4, "failed", then),
        ("analytics:y", 4, "failed", then),
        ("analytics:x", None, "running", None),
    )
    return m


def test_an_epoch_names_its_batch_and_its_run_the_served_one_first(url: str) -> None:
    m = history(url)
    tie = min(m.tie_a, m.tie_b)
    with client(url) as c:
        answer = c.get(f"{C}/status/epochs", headers=READER).json()
    assert epochs(answer) == [
        (4, "consolidation", None, tie, False),  # no batch; of two failed together, the first by run_id
        (3, "batch", 3, m.running3, False),  # a running run before a later failed one
        (2, "batch", 2, m.ok2, False),  # the latest finished
        (1, "batch", 1, m.r1, True),  # the served run before a later one
    ]
    assert answer["next_cursor"] is None
    [first] = [e for e in answer["items"] if e["epoch"] == 1]
    assert first["through_batch_seq"] == 1 and first["published_at"]
    assert first["batch"] | {"sealed_at": None} == {
        "batch_seq": 1,
        "sealed_at": None,
        "chunks_added": 0,
        "chunks_retired": 0,
    }
    assert first["batch"]["sealed_at"]
    assert first["run"]["status"] == "succeeded" and first["run"]["finished_at"]
    [third] = [e for e in answer["items"] if e["epoch"] == 3]
    assert third["run"] == {"run_id": m.running3, "status": "running", "finished_at": None, "served": False}


def test_an_epoch_without_a_run_has_none(url: str) -> None:
    m = corpus(url)
    with connect(url) as admin:
        admin.execute(BATCH, (4,))
        admin.execute(EPOCH, (5, 4, m.run))
    with client(url) as c:
        answer = c.get(f"{C}/status/epochs", headers=READER).json()
    assert epochs(answer)[0] == (5, "batch", 4, None, None)
    assert answer["items"][0]["run"] is None


def test_pages_run_down_from_the_newest_epoch_and_an_epoch_published_meanwhile_does_not_shift_them(url: str) -> None:
    m = history(url)
    with client(url) as c:
        first = c.get(f"{C}/status/epochs", params={"limit": 2}, headers=READER).json()
        assert [e[0] for e in epochs(first)] == [4, 3]
        assert first["next_cursor"] is not None
        with connect(url) as admin:
            admin.execute(BATCH, (4,))
            admin.execute(EPOCH, (5, 4, m.run))
        second = c.get(f"{C}/status/epochs", params={"limit": 2, "cursor": first["next_cursor"]}, headers=READER)
        assert [e[0] for e in epochs(second.json())] == [2, 1]
        assert second.json()["next_cursor"] is None  # nothing below epoch 1
        whole = c.get(f"{C}/status/epochs", params={"limit": 5}, headers=READER).json()
        assert [e[0] for e in epochs(whole)] == [5, 4, 3, 2, 1] and whole["next_cursor"] is None
        many = c.get(f"{C}/status/epochs", params={"limit": 10**6}, headers=READER)
        assert many.status_code == 200  # taken as the maximum


def test_a_page_of_epochs_is_bounded_by_the_service_maximum(url: str) -> None:
    history(url)
    with client(url, max_nodes=3) as c:
        answer = c.get(f"{C}/status/epochs", params={"limit": 50}, headers=READER).json()
    assert [e[0] for e in epochs(answer)] == [4, 3, 2] and answer["next_cursor"] is not None


def test_a_cursor_this_api_did_not_give_is_refused(url: str) -> None:
    corpus(url)
    with client(url) as c:
        for cursor in ("x", "-1", "1.5", "9" * 40, ""):
            answer = c.get(f"{C}/status/epochs", params={"cursor": cursor}, headers=READER)
            assert (answer.status_code, answer.json()["error"]["code"]) == (400, "invalid_request"), cursor


def test_a_corpus_without_an_epoch_answers_an_empty_page_and_an_unknown_one_is_not_found(url: str) -> None:
    corpus(url)
    with connect(url) as admin:
        admin.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('e', 't')")
    with client(url) as c:
        empty = c.get("/v1/corpora/e/status/epochs", headers=READER)
        assert (empty.status_code, empty.json()) == (200, {"items": [], "next_cursor": None})
        assert c.get("/v1/corpora/x/status/epochs", headers=READER).status_code == 404
        assert c.get(f"{C}/status/epochs").status_code == 401
        assert c.get(f"{C}/status/epochs", headers={"X-User-Id": "u", "X-User-Roles": "none"}).status_code == 403


EXTRACTOR = {"labels": ["place", "person", "group"], "descriptions": {"group": "a team"}, "threshold": 0.5}
NONE = {"extractor_profile": None, "labels": [], "descriptions": {}, "threshold": None}


def test_the_entity_types_are_the_bound_extractors_labels_in_its_order(url: str) -> None:
    corpus(url)
    [profile] = bind(url, extractor=EXTRACTOR).values()
    with connect(url) as admin:
        admin.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('e', 't')")
    with client(url) as c:
        answer = c.get(f"{C}/status/entity-types", headers=READER)
        assert answer.json() == {
            "extractor_profile": profile,
            "labels": ["place", "person", "group"],
            "descriptions": {"group": "a team"},
            "threshold": 0.5,
        }
        bare = c.get("/v1/corpora/e/status/entity-types", headers=READER)
        assert (bare.status_code, bare.json()) == (200, NONE)
        assert c.get("/v1/corpora/x/status/entity-types", headers=READER).status_code == 404
        assert c.get(f"{C}/status/entity-types").status_code == 401
