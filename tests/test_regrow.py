"""A `regrow` campaign on the real growth handler (04 §7.7, §7.8, criterion 5 of §10; 09 §8; plan WP3.9). Its jobs
replay the corpus's batches into a run of their own, which readers do not see until the last job switches it in; a
replay adds only the chunks still current, emits no event and files no change; the switch files the new run's
concepts as `created`, and its `rebuild` event leads to the epoch that closes the campaign. Under adaptive centring
(04 §3.3, step 3c) the first job reads the target over the current chunks in pages and the replay never moves it.
The operations API starts and cancels it, the scheduler runs it, and graph workers that validate their jobs and
events run its jobs."""

import dataclasses
from typing import Any, cast

import numpy as np
import pytest
from fastapi.testclient import TestClient
from graphtest import (
    ADAPTIVE,
    CONFIG,
    PARITY,
    REQUEUE,
    ROWS,
    SCRIPT_MEANS,
    around,
    arrays,
    jobs,
    rebind,
    run,
    schedule,
    sealed,
    started,
    write,
)
from ig_common.centring import Frame, keys
from ig_common.worker import Task
from ig_coordinator import api
from ig_coordinator.rules import GROWN
from ig_graph import adaptive, engine, epochs, latent, store
from ig_graph.__main__ import create
from ingestiontest import OPERATOR
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import Crash, logged_events, once, reclaim
from psycopg import pq
from psycopg.types.json import Jsonb

pytestmark = needs_database
RUNS = "SELECT growth_run, state, applied_batch_seq FROM graph.growth_runs ORDER BY growth_run"
CONCEPTS = "SELECT concept_id FROM graph.concepts WHERE growth_run = %s ORDER BY 1"
MEMBERS = """
SELECT m.chunk_id, c.run_ordinal, m.activation, m.weight, m.multiplicity, m.assigned_batch_seq
FROM graph.chunk_concepts m JOIN graph.concepts c USING (concept_id) WHERE c.growth_run = %s ORDER BY 1, 2
"""
RELATED = """
SELECT lo.run_ordinal, hi.run_ordinal, e.weight FROM graph.concept_related e
JOIN graph.concepts lo ON lo.concept_id = e.concept_lo JOIN graph.concepts hi ON hi.concept_id = e.concept_hi
WHERE lo.growth_run = %s ORDER BY 1, 2
"""
LOG = "SELECT batch_seq, threshold, statistics->'counts' FROM graph.growth_log WHERE growth_run = %s ORDER BY 1"
EPOCH = "SELECT epoch, cause, through_batch_seq, growth_run, counts FROM graph_api.epochs_v1 ORDER BY epoch"
FILED = "SELECT node_ref, change FROM graph_api.epoch_changes_v1 WHERE epoch = %s"
FRAME = "SELECT script_stats, script_means, shifts FROM graph.growth_runs WHERE growth_run = %s"
MEAN_OF_LATIN = SCRIPT_MEANS["LATIN"]


def published(
    url: str, *documents: tuple[str, np.ndarray] | tuple[str, np.ndarray, list[str]], version: int = 1
) -> list[int]:
    """The documents written as the next batch, grown and published as its epoch; the chunks' ids."""
    chunks = write(url, *documents, version=version)
    sealed(url)
    assert run(url)
    schedule(url)
    assert run(url, epochs.JOB)
    schedule(url)
    return chunks


def layer(url: str, run_id: int) -> list[Any]:
    """A run's concepts bit for bit, its memberships and relations by its concepts' ordinals, and its log's counts."""
    with connect(url) as conn:
        concepts = arrays(store.load(conn, run_id))
    return [concepts, *(rows(url, query, run_id) for query in (MEMBERS, RELATED, LOG))]


def runs(url: str, *expected: tuple[str, int]) -> list[int]:
    """The corpus's runs in the order they were made, each checked for its state and applied batch; their ids."""
    found = rows(url, RUNS)
    assert [(state, applied) for _, state, applied in found] == list(expected)
    return [run_id for run_id, *_ in found]


def ratio(url: str) -> str | None:
    """The corpus's retired ratio as `/metrics` gives it (IM-38)."""
    with TestClient(create(role_url(url, "graph"))) as client:
        text = client.get("/metrics").text
    prefix = 'ig_graph_retired_ratio{corpus_id="c"} '
    return next((line.removeprefix(prefix) for line in text.splitlines() if line.startswith(prefix)), None)


def test_a_regrow_under_the_same_profile_replays_into_a_run_equal_to_the_active_one_and_switches_it_in_once(
    url: str, growth: str
) -> None:
    for seq, x in enumerate(ROWS[:3], start=1):
        published(url, (f"d{seq}", x))
    [old] = runs(url, ("active", 3))
    before, shown, events = layer(url, old), rows(url, CONCEPTS, old), len(logged_events(url))
    campaign = started(url, "regrow", growth)  # an unchanged profile (criterion 5 of 04 §10)
    assert run(url) and run(url)  # two replays
    _, new = runs(url, ("active", 3), ("building", 2))
    assert rows(url, "SELECT concept_id FROM graph_api.concepts_v1 ORDER BY 1") == shown  # readers keep the old run
    assert len(logged_events(url)) == events and rows(url, "SELECT * FROM graph.pending_changes") == []
    write(url, ("d1", around(0, 9)), version=2)
    sealed(url)  # held behind the campaign; the chunks it retires are current at the active run's marker
    assert run(url)  # the switch
    assert runs(url, ("retired", 3), ("active", 3)) == [old, new] and layer(url, new) == before
    rebuilt = [e["payload"] for e in logged_events(url)[events:] if e["event_type"] == GROWN]
    assert [(p["cause"], p["batch_seq"], p["growth_run"]) for p in rebuilt] == [("rebuild", 3, new)]
    created = {(f"concept:{c}", "created") for (c,) in rows(url, CONCEPTS, new)}
    assert set(rows(url, "SELECT node_ref, change FROM graph.pending_changes WHERE batch_seq = 3")) == created
    schedule(url)  # the switch event rebinds the corpus and asks for the campaign's epoch
    assert run(url, epochs.JOB)
    schedule(url)  # its event closes the campaign; the held seal is read
    assert rows(url, "SELECT status FROM pipeline.campaigns WHERE campaign_id = %s", campaign) == [("completed",)]
    *batches, rebuild = rows(url, EPOCH)
    assert rebuild[1:4] == ("rebuild", 3, new) and rebuild[4] == batches[-1][4]  # the same counts
    assert set(rows(url, FILED, rebuild[0])) == created and rows(url, "SELECT * FROM graph.pending_changes") == []
    assert run(url)  # the held batch grows on the new run
    assert runs(url, ("retired", 3), ("active", 4)) == [old, new]
    after, log = layer(url, new), len(logged_events(url))
    with connect(url) as admin:  # every replay delivered again completes as it did, the switch with its event
        admin.execute(REQUEUE + " AND campaign_id IS NOT NULL", (latent.JOB,))
    while run(url):
        pass
    assert (layer(url, new), len(logged_events(url))) == (after, log)
    assert rows(url, "SELECT count(*), count(result) FROM pipeline.jobs WHERE campaign_id IS NOT NULL") == [(4, 2)]


def test_a_regrow_to_another_profile_grows_only_the_chunks_still_current_as_a_fresh_growth_of_them_would(
    url: str, growth: str
) -> None:
    first = published(url, ("a", around(0, 1)), ("b", around(1, 2)))
    second = published(url, ("c", around(0, 4)))
    third = published(url, ("a", around(0, 3)), version=2)  # the last batch retires the first version of `a`
    assert ratio(url) == str(6 / 18)  # six retired chunks, eighteen current ones
    faster = dataclasses.replace(CONFIG, centroid_alpha=CONFIG.centroid_alpha * 4)
    with connect(url, "coordinator") as conn:
        register = "SELECT pipeline.register_profile('growth', 'faster', %s)"
        config = PARITY["config"] | {"centroid_alpha": faster.centroid_alpha}
        [(other,)] = conn.execute(register, (Jsonb(config),)).fetchall()
    started(url, "regrow", other)
    while run(url):
        pass
    schedule(url)
    assert run(url, epochs.JOB)
    schedule(url)
    memory, unchanged = engine.ConceptStore(), engine.ConceptStore()
    for seq, (ids, x) in enumerate([(first[6:], around(1, 2)), (second, around(0, 4)), (third, around(0, 3))], 1):
        engine.run_batch(memory, x, ids, faster, seq)
        engine.run_batch(unchanged, x, ids, CONFIG, seq)
    assert arrays(memory) != arrays(unchanged), "premise: the other profile grows other centroids"
    _, new = runs(url, ("retired", 3), ("active", 3))
    with connect(url) as conn:
        assert arrays(store.load(conn, new)) == arrays(memory)
    assert {chunk for chunk, *_ in rows(url, MEMBERS, new)} == set(first[6:] + second + third)
    assert ratio(url) == "0.0"  # the regrow left no retired chunk in the run
    bound = "SELECT profile_id FROM pipeline.corpus_profiles WHERE corpus_id = 'c' AND kind = 'growth'"
    profile = "SELECT growth_profile FROM graph.growth_runs WHERE growth_run = %s"
    assert rows(url, bound) == rows(url, profile, new) == [(other,)]
    published(url, ("d", around(1, 5)))  # the next batch grows on the new run, under the profile now bound
    assert runs(url, ("retired", 3), ("active", 4))[1] == new


def test_a_regrow_to_adaptive_means_of_another_width_fails_for_good_and_makes_no_run(url: str, growth: str) -> None:
    published(url, ("a", around(0, 1)))
    [old] = runs(url, ("active", 1))
    wide = [*MEAN_OF_LATIN, 0.0]
    with connect(url, "coordinator") as conn:
        config = PARITY["config"] | ADAPTIVE | {"script_means": {"LATIN": wide, "CYRILLIC": wide}}
        [(other,)] = conn.execute("SELECT pipeline.register_profile('growth', 'wide', %s)", (Jsonb(config),)).fetchall()
    started(url, "regrow", other)
    assert run(url)  # its first replay reads the target, and a page as wide as the vectors does not fit the means
    assert jobs(url)[-1] == ("dead", 1, "profile_mismatch")
    assert runs(url, ("active", 1)) == [old]


def test_a_crash_at_the_switch_leaves_the_old_run_active_and_the_retry_switches(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    for seq, x in enumerate(ROWS[:2], start=1):
        published(url, (f"d{seq}", x))
    [old] = runs(url, ("active", 2))
    before, events = layer(url, old), len(logged_events(url))
    started(url, "regrow", growth)
    assert run(url)
    once(monkeypatch, store, "save")
    with pytest.raises(Crash):
        run(url)
    _, new = runs(url, ("active", 2), ("building", 1))  # the old run stays active
    assert layer(url, old) == before
    assert len(logged_events(url)) == events and rows(url, "SELECT * FROM graph.pending_changes") == []
    with connect(url) as admin:
        [(job_id,)] = admin.execute("SELECT job_id FROM pipeline.jobs WHERE input->>'switch' = 'true'").fetchall()
        reclaim(admin, job_id)
        admin.execute("UPDATE pipeline.jobs SET available_at = now()")
    assert run(url)
    assert runs(url, ("retired", 2), ("active", 2)) == [old, new] and layer(url, new) == before


def test_a_cancelled_regrow_leaves_the_corpus_as_it_was_and_the_next_regrow_removes_its_run(
    url: str, growth: str
) -> None:
    for seq, x in enumerate(ROWS[:2], start=1):
        published(url, (f"d{seq}", x))
    [old] = runs(url, ("active", 2))
    before = layer(url, old)
    first = started(url, "regrow", growth)
    assert run(url)  # its first replay builds a run
    _, left = runs(url, ("active", 2), ("building", 1))
    gone = rows(url, CONCEPTS, left)
    assert gone and rows(url, MEMBERS, left) and rows(url, RELATED, left) and rows(url, LOG, left)
    with TestClient(api.create(role_url(url, "coordinator"))) as client:
        cancelled = client.post(f"/v1/corpora/c/campaigns/{first}:cancel", headers=OPERATOR)
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert layer(url, old) == before
    published(url, ("d3", ROWS[2]))  # the next batch grows on the old run; its epoch names no concept of the left one
    epoch, cause, through, run_id, _ = rows(url, EPOCH)[-1]
    assert (cause, through, run_id) == ("batch", 3, old) and rows(url, FILED, epoch)
    assert not {ref for ref, _ in rows(url, FILED, epoch)} & {f"concept:{c}" for (c,) in gone}
    started(url, "regrow", growth)
    assert run(url)  # its first replay removes the left run and every row of it
    assert runs(url, ("active", 3), ("building", 1))[1] != left and rows(url, CONCEPTS, left) == []
    assert rows(url, MEMBERS, left) == rows(url, RELATED, left) == rows(url, LOG, left) == []
    while run(url):
        pass
    _, new = runs(url, ("retired", 3), ("active", 3))
    assert layer(url, new) == layer(url, old)


def test_a_job_of_a_campaign_cancelled_while_it_runs_neither_removes_nor_makes_a_run(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    for seq, x in enumerate(ROWS[:2], start=1):
        published(url, (f"d{seq}", x))
    first, later, config = started(url, "regrow", growth), [], latent._config

    def meanwhile(conn: Any, profile: str) -> engine.EngineConfig:
        if not later:  # while the first campaign's first job runs, it is cancelled and the next campaign starts
            with TestClient(api.create(role_url(url, "coordinator"))) as client:
                assert client.post(f"/v1/corpora/c/campaigns/{first}:cancel", headers=OPERATOR).status_code == 200
            later.append(started(url, "regrow", growth))
            assert run(url)  # the next campaign's first job builds its run
        return config(conn, profile)

    monkeypatch.setattr(latent, "_config", meanwhile)
    assert run(url)  # the cancelled job stops before it would remove that run and make its own
    _, building = runs(url, ("active", 2), ("building", 1))
    assert rows(url, "SELECT campaign_id::text FROM graph.growth_runs WHERE growth_run = %s", building) == [(later[0],)]


def test_an_adaptive_regrow_reads_its_target_in_pages_never_moves_over_the_replay_and_ends_with_the_rows_it_grew(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    n0, names = 4.0, sorted(SCRIPT_MEANS)
    centring = {"prior_strength_rows": n0, "centring_shift_threshold": 0.16}
    profile = rebind(url, growth, "adaptive", script_means=SCRIPT_MEANS, **centring)
    given = [[("abc def", "абв где", "12 34")[i % 3] for i in range(len(x))] for x in ROWS[:3]]
    published(url, ("a", ROWS[0], given[0]))
    second = published(url, ("b", ROWS[1], given[1]))
    third = published(url, ("a", ROWS[2], given[2]), version=2)  # retires the first version of `a`
    [old] = runs(url, ("active", 3))
    before = [rows(url, FRAME, old), *layer(url, old)]
    pages, target = [], latent._target

    def paged(task: Any, *args: Any) -> Any:
        """The target, each page's check recorded with the transaction it ran in."""
        check = task.check
        task.check = lambda: (pages.append(task.conn.info.transaction_status), check())
        try:
            return target(task, *args)
        finally:
            del task.check

    monkeypatch.setattr(latent, "PAGE", 5)
    monkeypatch.setattr(latent, "_target", paged)
    first = started(url, "regrow", profile)
    assert run(url)  # the first replay: its batch has no chunk still current
    _, left = runs(url, ("active", 3), ("building", 1))
    assert pages == [pq.TransactionStatus.IDLE] * 4  # nineteen current chunks, in pages of five
    current = sorted(zip(second + third, np.vstack([ROWS[1], ROWS[2]]), given[1] + given[2], strict=True))
    frame = Frame.start(np.array([SCRIPT_MEANS[name] for name in names]))
    for start in range(0, len(current), 5):
        page = current[start : start + 5]
        frame = frame.counted(np.array([row for _, row, _ in page]), keys([text for *_, text in page], names))
    [(stats, means, shifts)] = rows(url, FRAME, left)
    assert (np.array([means[name] for name in names]).tobytes(), shifts) == (frame.target(n0).tobytes(), 0)
    assert stats["count"] == dict.fromkeys(names, 0)
    assert stats["pending_drift"] >= centring["centring_shift_threshold"], "premise: a batch's growth would move here"
    with TestClient(api.create(role_url(url, "coordinator"))) as client:
        assert client.post(f"/v1/corpora/c/campaigns/{first}:cancel", headers=OPERATOR).status_code == 200
    assert [rows(url, FRAME, old), *layer(url, old)] == before  # a cancelled regrow leaves the active run's state
    started(url, "regrow", profile)
    while run(url):
        pass
    _, new = runs(url, ("retired", 3), ("active", 3))
    [(stats, means, shifts)] = rows(url, FRAME, new)
    assert (np.array([means[name] for name in names]).tobytes(), shifts) == (frame.target(n0).tobytes(), 0)
    grew = frame.start(frame.prior).counted(ROWS[1], keys(given[1], names)).counted(ROWS[2], keys(given[2], names))
    assert [stats["count"][name] for name in names] == grew.count.tolist()
    assert np.array([stats["total"][name] for name in names]).tobytes() == grew.total.tobytes()
    assert stats["pending_drift"] < 1e-12  # the deadband finds no drift from the replay


def test_a_regrows_target_leaves_out_a_batch_sealed_past_the_active_runs_marker(url: str, growth: str) -> None:
    rebind(url, growth, "adaptive", **ADAPTIVE)
    texts = [["abc def"] * len(ROWS[0]), ["абв где"] * len(ROWS[1])]
    published(url, ("a", ROWS[0], texts[0]))
    write(url, ("b", ROWS[1], texts[1]))
    assert sealed(url) == 2  # sealed and queued, not grown: the active run's marker stays at 1

    @dataclasses.dataclass
    class Reading:
        conn: Any

        def check(self) -> None:
            pass

    centring = adaptive.centring_of(ADAPTIVE)
    assert centring is not None
    with connect(url, "graph") as conn:
        frame = latent._target(cast(Task, Reading(conn)), centring, {"corpus": "c"})
    names = sorted(SCRIPT_MEANS)
    first = Frame.start(np.array([SCRIPT_MEANS[name] for name in names])).counted(ROWS[0], keys(texts[0], names))
    assert (frame.count.tolist(), frame.total.tobytes()) == (first.count.tolist(), first.total.tobytes())
