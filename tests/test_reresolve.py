"""A `reresolve` campaign on the real resolver (03 §7.4, PL-23; 09 §8, criterion 5 of §11; plan WP3.10). Its one job
replays every resolved batch under the new profile into temporary copies of `forms` and `links`, and at its commit
applies the net change to the live tables, appended to the feed; the closing build applies that change, and its epoch
closes the campaign. The operations API starts and cancels it, the scheduler runs it, and entity and graph workers
that validate their jobs and events run its jobs."""

import json
import os
from pathlib import Path
from typing import Any

import pytest
from contracts import validate
from entitytest import CONFIGS, bound, document, links, projection, replayed, settle
from entitytest import sealed as sealed_in
from fastapi.testclient import TestClient
from graphtest import EPOCHS, around, run, schedule, sealed, write
from ig_common.profiles import profile_set
from ig_common.worker import Worker
from ig_coordinator import api
from ig_entity import mentions, resolve
from ig_graph import epochs, structural
from ig_ingestion import journal
from ingestiontest import bind_parity
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import CORRELATION, Crash, enqueue, once, reclaim
from psycopg.types.json import Jsonb

pytestmark = needs_database
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "reference"
JOURNAL = os.environ.get("IG_REFERENCE_JOURNAL", "")
OPERATOR = {"X-User-Id": "operator-1", "X-User-Roles": "operator"}
ABSOLUTE = next(p["config"] for p in profile_set("ig_graph") if p["kind"] == "structural")
SHORT = CONFIGS["exact"] | {"max_form_words": 1, "min_form_chars": 2}  # one-word forms only, two-letter ones too
RESOLUTION = "SELECT profile_id FROM pipeline_api.corpus_profiles_v1 WHERE corpus_id = %s AND kind = 'resolution'"
STAMPED = "SELECT DISTINCT resolution_profile FROM entity_api.entities_v1 WHERE corpus_id = 'c'"
NAMED = """
SELECT c.text, e.canonical_key, l.link_type FROM entity.links l
JOIN ingestion.chunks c USING (chunk_id) JOIN entity.entities e USING (entity_id) WHERE l.corpus_id = %s
"""  # comparable across corpora
FORMS = """
SELECT f.form_words, e.canonical_key, f.resolution_profile FROM entity_api.forms_v1 f JOIN entity.entities e
USING (entity_id) WHERE f.corpus_id = %s
"""
FEED = "SELECT * FROM entity.link_changes WHERE corpus_id = %s ORDER BY change_seq"
INCIDENCE = "SELECT chunk_id, entity_id, link_type FROM graph.chunk_entities WHERE corpus_id = %s"
LAST_BUILT = "SELECT counts FROM graph.structural_log WHERE corpus_id = %s ORDER BY through_change_seq DESC LIMIT 1"
TEMPORARY = "SELECT count(*) FROM pg_class WHERE relpersistence = 't'"
STATE = "SELECT applied_batch_seq, current_chunks FROM graph.structural_state WHERE corpus_id = 'c'"
REPLAYED_OPS = "SELECT DISTINCT op FROM entity.link_changes WHERE corpus_id = 'c' AND batch_seq IS NULL ORDER BY 1"
STEPS = [
    [("a", 1, ["Ada Ito met Bo Lund.", "Ito walked home.", "Bo waits."]), ("b", 1, ["The Oslo Fjord is cold."])],
    [("c", 1, ["bo lund and ada ito sail the oslo fjord.", "Cy Dee arrives."])],  # names only, and a new entity
    [("c", 2, ["bo lund and ada ito sail the oslo fjord!", "Nobody arrives."]), ("d", 1, ["Ito's boat; cy dee."])],
    [("a", 2, ["Ada Ito rests.", "nobody walked home."])],  # retires chunks that hold mentions
]


def named(url: str, corpus: str) -> set[tuple[str, str, str]]:
    return set(rows(url, NAMED, corpus))


def forms(url: str, corpus: str) -> set[tuple[str, str, str]]:
    return set(rows(url, FORMS, corpus))


def written(url: str, step: list[tuple[str, int, list[str]]], seed: int) -> None:
    """The step's documents ready in corpus `c`, a vector a row, and in the entity-only corpora `d` and `f`; each
    document has six rows, the given texts and plain ones, so that a batch grows concepts."""
    for n, (name, version, texts) in enumerate(step):
        texts = texts + [f"plain row {name} {version} {i}." for i in range(6 - len(texts))]
        write(url, (name, around(n % 3, seed + n), texts), version=version)
        for corpus in ("d", "f"):
            document(url, name, texts, version, corpus)


def applied(url: str) -> None:
    """The batch sealed in `d` and `f` and applied by every layer of every corpus, and `c`'s epoch published."""
    for corpus in ("d", "f"):
        sealed_in(url, corpus)
    assert run(url)
    settle(url, corpora=("c", "d", "f"))
    schedule(url)
    assert run(url, epochs.JOB)
    schedule(url)


def started(url: str, profile: str) -> str:
    """A `reresolve` campaign of corpus `c` to `profile`, started by an operator; its id."""
    with TestClient(api.create(role_url(url, "coordinator"))) as client:
        response = client.post(
            "/v1/corpora/c/campaigns", json={"kind": "reresolve", "to_profile": profile}, headers=OPERATOR
        )
    assert response.status_code == 202, response.text
    return str(response.json()["campaign_id"])


def finished(url: str, campaign: str, resolver: Worker, builder: Worker) -> None:
    """The campaign's job run by `resolver`, its closing build by `builder`, its epoch, and the pass that closes it."""
    assert resolver.run_once()
    schedule(url)  # rebinds the corpus; queues the closing build
    assert builder.run_once()
    schedule(url)
    assert run(url, epochs.JOB)
    schedule(url)
    assert rows(url, "SELECT status FROM pipeline.campaigns WHERE campaign_id = %s", campaign) == [("completed",)]


def reresolved(url: str) -> None:
    """A `reresolve` job of corpus `c` to the profile it binds, queued without a campaign: what the campaign's job
    does, on a corpus that needs no growth profile."""
    [(profile,)] = rows(url, RESOLUTION, "c")
    job = {"job_type": resolve.JOB, "corpus_id": "c", "scope": {"kind": "corpus", "id": "reresolve"}}
    job |= {"profile_id": profile, "ordering_key": "entity.resolve|c|reresolve", "sequence": 0}
    job |= {"input": {"cause": "reresolve"}, "correlation_id": CORRELATION, "causation_id": CORRELATION}
    with connect(url, "coordinator") as conn:
        enqueue(conn, job)


def corpora(url: str) -> tuple[str, str]:
    """Corpus `c` with every layer and the entity-only corpora `d`, under `exact`, and `f`, under `SHORT`, each with
    the structural `absolute` profile, through the first three steps; the two resolution profiles' ids."""
    bound(url, structural=ABSOLUTE)
    bound(url, corpus="d", structural=ABSOLUTE)
    bound(url, corpus="f", resolution=SHORT, structural=ABSOLUTE)
    for seq, step in enumerate(STEPS[:3], start=1):
        written(url, step, seq)
        sealed(url)
        applied(url)
    [(exact,)], [(short,)] = rows(url, RESOLUTION, "c"), rows(url, RESOLUTION, "f")
    return exact, short


def test_a_reresolve_to_another_profile_equals_a_fresh_resolution_under_it_and_the_way_back_the_original(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    exact, short = corpora(url)
    assert named(url, "c") == named(url, "d") != named(url, "f"), "premise: the other profile links otherwise"
    original, state = (named(url, "c"), forms(url, "c")), rows(url, STATE)
    others = [(rows(url, FEED, corpus), forms(url, corpus)) for corpus in ("d", "f")]
    commit = resolve._finish

    def unchanged(*args: Any) -> None:  # the job's last step, inside its transaction
        assert (named(url, "c"), forms(url, "c")) == original  # readers see the old profile until the commit
        commit(*args)

    with (
        Worker(role_url(url, "entity"), "entity", {resolve.JOB: resolve.resolve}, validate=validate) as resolver,
        Worker(role_url(url, "graph"), "graph", {structural.JOB: structural.build}, validate=validate) as builder,
    ):
        campaign = started(url, short)
        written(url, STEPS[3], 4)
        sealed(url)  # held by the campaign: its retirements are not replayed
        with monkeypatch.context() as patched:
            patched.setattr(resolve, "_finish", unchanged)
            finished(url, campaign, resolver, builder)
        assert rows(url, RESOLUTION, "c") == [(short,)] == rows(url, STAMPED)
        assert rows(url, REPLAYED_OPS) == [("add",), ("remove",)]  # premise: names of one word gained, others lost
        assert (named(url, "c"), forms(url, "c")) == (named(url, "f"), forms(url, "f"))  # a fresh resolution's
        assert links(url, "c") == replayed(url, "c")  # the projection oracle would read the held batch too
        assert set(rows(url, INCIDENCE, "c")) == links(url, "c")  # the closing build applied the net change
        assert rows(url, LAST_BUILT, "c") == rows(url, LAST_BUILT, "f") and rows(url, STATE) == state
        [last] = [row for row in rows(url, EPOCHS) if row[1] != "batch"]
        assert last[1:3] == ("reresolve", 3)
        assert rows(url, TEMPORARY) == [(0,)]  # the copies went with the commit
        assert [(rows(url, FEED, corpus), forms(url, corpus)) for corpus in ("d", "f")] == others
        applied(url)  # the held batch, resolved under the bound profile
        assert (named(url, "c"), forms(url, "c")) == (named(url, "f"), forms(url, "f"))
        assert links(url, "c") == replayed(url, "c") == projection(url, "c", longest=1)
        campaign = started(url, exact)  # the way back, on the same connections
        finished(url, campaign, resolver, builder)
    assert (named(url, "c"), forms(url, "c")) == (named(url, "d"), forms(url, "d"))
    assert links(url, "c") == replayed(url, "c") == projection(url, "c")
    assert rows(url, LAST_BUILT, "c") == rows(url, LAST_BUILT, "d")
    assert rows(url, "SELECT batch_seq FROM entity.applied WHERE campaign_id IS NOT NULL") == [(None,), (None,)]
    written(url, [("e", 1, ["Eve Ito arrives."])], 5)  # the next batch resolves after it
    sealed(url)
    applied(url)
    assert named(url, "c") == named(url, "d") and links(url, "c") == projection(url, "c")


def test_a_reresolve_stopped_or_cancelled_part_way_leaves_no_table_and_no_row_and_the_next_one_succeeds(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, short = corpora(url)
    state = [(query, corpus) for query in (FEED, NAMED, FORMS) for corpus in ("c", "d")]
    state += [("SELECT * FROM entity.applied WHERE corpus_id = %s ORDER BY 1", "c")]
    before = [rows(url, query, corpus) for query, corpus in state]
    with Worker(role_url(url, "entity"), "entity", {resolve.JOB: resolve.resolve}, validate=validate) as resolver:
        first = started(url, short)
        once(monkeypatch, resolve, "_finish")  # the process dies before the job completes
        with pytest.raises(Crash):
            resolver.run_once()
        assert [rows(url, query, corpus) for query, corpus in state] == before
        with connect(url) as admin:
            [(job_id,)] = admin.execute("SELECT job_id FROM pipeline.jobs WHERE campaign_id = %s", (first,)).fetchall()
            reclaim(admin, job_id)
            admin.execute("UPDATE pipeline.jobs SET available_at = now()")
        commit = resolve._finish

        def cancelled(*args: Any) -> None:  # the operator cancels the campaign while its job runs
            with TestClient(api.create(role_url(url, "coordinator"))) as client:
                response = client.post(f"/v1/corpora/c/campaigns/{first}:cancel", headers=OPERATOR)
            assert response.status_code == 200, response.text
            commit(*args)

        with monkeypatch.context() as patched:
            patched.setattr(resolve, "_finish", cancelled)
            resolver.run_once()  # its completion is refused, and its writes roll back
        assert rows(url, "SELECT status FROM pipeline.campaigns WHERE campaign_id = %s", first) == [("cancelled",)]
        assert [rows(url, query, corpus) for query, corpus in state] == before
        second = started(url, short)  # on the same connection: the copies went with each rollback
        with Worker(role_url(url, "graph"), "graph", {structural.JOB: structural.build}, validate=validate) as builder:
            finished(url, second, resolver, builder)
    assert named(url, "c") == named(url, "f") and rows(url, FEED, "d") == before[1]


@pytest.mark.parametrize(
    "texts", [False, pytest.param(True, marks=pytest.mark.skipif(not JOURNAL, reason="the texts are local only"))]
)
def test_a_reresolve_of_the_reference_corpus_to_its_own_profile_changes_no_link_count_or_edge(
    url: str, texts: bool
) -> None:
    """Criterion 5 of 09 §11: from the text-free fixture in CI (the structural layer needs no text), and from the
    journal's texts and mention cache locally (the name layer)."""
    with connect(url, "entity") as conn:
        if texts:
            header, cache = mentions.read_cache((Path(JOURNAL) / "mentions.jsonl").read_bytes())
            source = journal.journal(FIXTURE, Path(JOURNAL))
            mentions.load(conn, header, mentions.from_cache(source.texts, cache))
        else:
            recorded = json.loads((FIXTURE / "mentions.json").read_text(encoding="utf-8"))
            source = journal.fixture(FIXTURE)
            mentions.load(conn, recorded["cache"]["header"], mentions.from_fixture(recorded["chunks"]))
    bound(url, "parity", structural=ABSOLUTE)
    bind_parity(url)
    with connect(url, "ingestion") as conn:
        journal.load(conn, "c", source)
    settle(url)
    layers = [
        "SELECT chunk_id, entity_id, link_type FROM entity.links ORDER BY 1, 2, 3",
        "SELECT count(*) FROM entity.link_changes",
        "SELECT form_words, entity_id, projectable FROM entity.forms ORDER BY 1, 2",
        "SELECT chunk_id, entity_id, link_type FROM graph.chunk_entities ORDER BY 1, 2, 3",
        "SELECT entity_id, mention_degree, name_degree, anchor_status, name_status FROM graph.entity_nodes ORDER BY 1",
        "SELECT entity_lo, entity_hi FROM graph.entity_comention ORDER BY 1, 2",
        "SELECT applied_change_seq, applied_batch_seq, current_chunks FROM graph.structural_state",
    ]
    before = [rows(url, query) for query in layers]
    reresolved(url)
    assert settle(url) == 2  # the replay and the closing build
    assert [rows(url, query) for query in layers] == before
    [(through,)] = before[1]
    assert rows(url, "SELECT batch_seq, through_change_seq FROM entity.applied WHERE batch_seq IS NULL") == [
        (None, through)
    ]
    *_, last, closing = rows(url, "SELECT cause, through_change_seq, counts FROM graph.structural_log ORDER BY 2, 1")
    assert closing == ("reresolve", through, last[2])  # with the last batch's counters, logged once:
    assert rows(url, "SELECT count(*) FROM graph.structural_log WHERE cause = 'reresolve'") == [(1,)]


@pytest.mark.parametrize(
    ("text", "spans"),
    [
        ("Cy Dee arrives.", [{"surface": "Cy Dee"}, {"surface": "Zed Qu"}]),  # a key the registry lacks, in a chunk
        # since retired: no link of the net change shows it
        ("Ito walked home.", [{"surface": "Ito"}, {"surface": "Bo Lund"}]),  # a mention the chunk's links lack
        ("Cy Dee arrives.", []),  # the only mention of a key, in a chunk since retired: its form is not met
    ],
)
def test_a_replay_on_mentions_that_changed_since_their_batch_fails_for_good_and_changes_nothing(
    url: str, text: str, spans: list[dict[str, Any]]
) -> None:
    bound(url)
    for step in STEPS[:3]:
        for name, version, texts in step:
            document(url, name, texts, version)
        sealed_in(url)
        settle(url)
    state = [FEED, NAMED, FORMS, "SELECT entity_id, resolution_profile FROM entity.entities WHERE corpus_id = %s"]
    before = [rows(url, query, "c") for query in state]
    spans = [span | {"label": "person", "score": 1.0} for span in spans]
    with connect(url) as admin:
        changed = "UPDATE entity.mentions SET spans = %s WHERE text_hash = (SELECT text_hash FROM ingestion.chunks"
        assert admin.execute(changed + " WHERE text = %s)", (Jsonb(spans), text)).rowcount == 1
    reresolved(url)
    assert settle(url) == 1
    query = "SELECT status, error->>'code', error->>'retryable' FROM pipeline.jobs WHERE input->>'cause' = 'reresolve'"
    assert rows(url, query) == [("dead", "conflict", "false")]
    assert [rows(url, query, "c") for query in state] == before
