"""The run of `analytics.detect_communities` (05 §7.1, §7.2, §7.5; plan WP6.7) on a corpus grown by the real handlers
of both layers. A run writes what the pure steps compute on its export, started from the current run, and becomes the
current run; a run on an unchanged graph continues every community (05 §10, stability); a job that finds a run on its
epoch and profile completes with it, so no `community_id` changes (criterion 3); a failed run leaves the previous run
current and nothing of its own visible; a crash at any step, then the retry, ends in the rows of a run without one;
the rows of runs beyond the kept ones are pruned while every `community_id` ever published resolves (criterion 4).
Under adaptive centring a run writes its growth run's frame as latent markers, and none after a regrow's switch."""

import contextlib
import logging
import math
from collections.abc import Mapping
from types import ModuleType
from typing import Any

import gate
import ig_analytics.__main__ as process
import pytest
from descriptiontest import detected, planted, scattered
from entitytest import bound, settle
from fastapi.testclient import TestClient
from graphtest import ABSOLUTE, ADAPTIVE, rebind, run, schedule, sealed, switched, write
from ig_analytics import detect, export, health, lineage, supergraph
from ig_analytics import run as analytics
from ig_analytics.profile import Profile
from ig_common.profiles import profile_set
from ig_common.worker import LeaseLost, Task
from ig_graph import epochs
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import Crash, bind, logged_events, once, reclaim, until

pytestmark = needs_database
[_DEMO] = profile_set("ig_analytics")
CONFIG = _DEMO["config"] | {"resolution_l2": 0.25}  # at which level 2 joins two of the three documents
DEMO = Profile.model_validate(CONFIG)
TERM = {"entity_term": {"kernel": "lift", "peers": 25}}
JOBS = "SELECT job_id::text, status, error->>'code', result FROM pipeline.jobs WHERE job_type = %s ORDER BY enqueue_seq"
LEVELS = """
SELECT m.concept_id, m.community_id, c.parent_id FROM analytics_api.community_members_v1 m
JOIN analytics_api.communities_v1 c USING (run_id, community_id) WHERE m.run_id = %s
"""
STATE = ("communities", "lineage", "current_run", *analytics.PER_RUN)  # every table but `runs`
CENTRING = "SELECT marker, value FROM analytics.health_reports WHERE marker LIKE 'centring%%' ORDER BY 1"


def texts(key: str, other: str = "") -> list[str]:
    """Six chunks that each name the document's two names; with `other`, the last names another document's too."""
    a, b = f"Ada {key}ito", f"Bo {key}und"
    found = [f"{a} met {b} on day {i}." for i in range(6)]
    if other:
        found[-1] += f" Ada {other}ito came too."
    return found


def grown(url: str, config: Mapping[str, Any] = CONFIG) -> str:
    """Corpus `c` with both layers and an analytics profile of `config` bound, epoch 1 published over a document
    around each centre, and its run queued; the analytics profile's id."""
    bound(url, structural=ABSOLUTE)
    profile = bind(url, name="a", analytics=dict(config))["analytics"]
    write(
        url, ("d1", scattered(1), texts("A")), ("d2", scattered(2), texts("B")), ("d3", scattered(3), texts("C", "B"))
    )
    sealed(url)
    assert run(url)
    settle(url)
    schedule(url)
    assert run(url, epochs.JOB)
    schedule(url)
    return profile


def levels_of(url: str, run_id: Any) -> tuple[dict[int, int], dict[int, int]]:
    """Each concept's community of level 1 and of level 2 in a run, as `navigation` reads them."""
    with connect(url, "navigation") as conn:
        found = conn.execute(LEVELS, (run_id,)).fetchall()
    return {c: one for c, one, _ in found}, {c: two for c, _, two in found}


def parts(level: Mapping[int, int]) -> set[frozenset[int]]:
    return {frozenset(part) for part in detect.groups(level).values()}


def checked(url: str, run_id: Any, profile: Profile = DEMO) -> None:
    """The run's rows, as the consumers read them, are the pure steps' result under `profile` on the newest epoch's
    export, started from the run's predecessor."""
    term = profile.weighted_term
    with connect(url, "analytics") as conn:
        found = export.read(conn, "c", 30, term is not None)
    [(epoch, previous, status, growth_run)] = rows(
        url, "SELECT based_on_epoch, previous_run_id, status, growth_run FROM analytics.runs WHERE run_id = %s", run_id
    )
    assert found is not None and (epoch, status, growth_run) == (found.epoch, "succeeded", found.growth_run)
    before = levels_of(url, previous) if previous else ({}, {})
    scaled = None if term is None else supergraph.entity_term(found, profile.lambda_sem, term.peers)
    edges = supergraph.edges(found, profile.lambda_sem, profile.lambda_ent, scaled)
    pure, grain = detect.detected(found.concepts, edges, profile, before, found.redirects)
    stored = levels_of(url, run_id)
    assert stored[0].keys() == found.concepts.keys()  # criterion 1
    assert [parts(level) for level in stored] == [parts(level) for level in pure]
    ids = [{level[c]: by[c] for c in level} for level, by in zip(pure, stored, strict=True)]  # labels to identifiers
    events = analytics.matched(pure, before, found.redirects, profile)
    expected = [
        (level, e.event, list(e.from_ids), [ids[level - 1][c] for c in e.to], e.jaccard)
        for level, found_events in enumerate(events, 1)
        for e in found_events
    ]
    named = "SELECT {} FROM analytics_api.{} WHERE run_id = %s ORDER BY {}"

    def read(columns: str, view: str, order: str) -> list[tuple[Any, ...]]:
        with connect(url, "navigation") as conn:
            return conn.execute(named.format(columns, view, order), (run_id,)).fetchall()

    assert read("level, event, from_ids, to_ids, jaccard", "lineage_v1", "ordinal") == expected
    born = {c for _, event, _, to, _ in expected if event not in lineage.CONTINUING for c in to}  # minted here
    born_run = dict(rows(url, "SELECT community_id, born_run FROM analytics.communities WHERE born_run <> %s", run_id))
    assert read("concept_lo, concept_hi, weight, w_semantic, w_entity", "supergraph_edges_v1", "1, 2") == edges
    cut = [
        (level, a, b, weight)
        for level, by in enumerate(stored, 1)
        for (a, b), weight in sorted(detect.aggregate(edges, by).items())
        if a < b
    ]
    assert read("level, community_lo, community_hi, weight", "community_edges_v1", "1, 2, 3") == cut
    communities = []
    for level, by in enumerate(stored, 1):
        for community in sorted(set(by.values())):
            held = [c for c in by if by[c] == community]
            parent = {stored[1][c] for c in held} if level == 1 else {None}
            assert len(parent) == 1  # level 1 nests in level 2
            row = (community, level, *parent, len(held), sum(found.concepts[c] for c in held), "active", run_id)
            communities.append((*row, run_id if community in born else born_run[community]))
    columns = "community_id, level, parent_id, size, memberships, status, last_run, born_run"
    assert read(columns, "communities_v1", "2, 1") == sorted(communities, key=lambda row: (row[1], row[0]))
    report = health.report(found, edges, pure, grain, scaled)
    markers = [(layer, marker, value) for layer, values in report.items() for marker, value in values.items()]
    assert read("layer, marker, value", "health_reports_v1", "1, 2") == sorted(markers, key=lambda row: row[:2])


def test_a_run_writes_what_the_pure_steps_compute_and_becomes_the_current_run(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = grown(url)
    read, timeouts = export.read, []

    def recorded(conn: Any, corpus: str, timeout: float, term: bool) -> Any:
        timeouts.append(timeout)
        assert not term  # the profile has no entity term: the export holds no hub
        return read(conn, corpus, timeout, term)

    monkeypatch.setattr(export, "read", recorded)
    assert detected(url, analytics.handler(12.5, 3))
    assert timeouts == [12.5]  # the export's statement timeout is the handler's
    [(job_id, status, _, result)] = rows(url, JOBS, analytics.JOB)
    [(run_id, epoch, run_status, current)] = rows(
        url, "SELECT run_id, based_on_epoch, status, current FROM analytics_api.runs_v1"
    )
    assert (status, run_status, current, epoch) == ("succeeded", "succeeded", True, 1)
    checked(url, run_id)
    one, two = (len(set(level.values())) for level in levels_of(url, run_id))
    assert (one, two) == (3, 2)  # a community a document, and the two documents that share a name together
    assert result == {
        "run_id": str(run_id),
        "based_on_epoch": 1,
        "levels": 2,
        "communities_by_level": {"1": one, "2": two},
        "lineage": {"birth": one + two},
        "analytics_profile": profile,
    }
    [event] = [e for e in logged_events(url) if e["event_type"] == analytics.COMPLETED]
    assert (event["subject"], event["payload"], event["causation_id"]) == (f"run:{run_id}", result, job_id)
    [(metrics,)] = rows(url, "SELECT metrics FROM analytics.runs")
    assert metrics["changed"] is None
    assert set(metrics["seconds"]) == {"export", "supergraph", "detect", "lineage", "health", "write"}
    with TestClient(process.create(role_url(url, "analytics"))) as client:
        text = client.get("/metrics").text
    concepts = len(levels_of(url, run_id)[0])
    assert f'ig_analytics_run_concepts{{corpus_id="c"}} {concepts}\n' in text
    assert f'ig_analytics_run_communities_by_level_1{{corpus_id="c"}} {one}\n' in text
    assert f'ig_analytics_run_lineage_birth{{corpus_id="c"}} {one + two}\n' in text
    assert "ig_analytics_run_changed" not in text  # null before a second run
    assert rows(url, CENTRING) == []  # a run without adaptive centring has no frame


@pytest.mark.parametrize("switch", [False, True])
def test_under_adaptive_centring_a_run_writes_its_frame_as_markers_and_none_after_a_regrow_s_switch(
    url: str, growth: str, switch: bool
) -> None:
    """The latent layer's markers take the frame of the run's epoch's growth run (04 §3.3, step 3c; 05 §7.4); after a
    regrow's switch, before its epoch, that run is no longer the active one and has no frame."""
    rebind(url, growth, "adaptive", **ADAPTIVE)
    grown(url)
    [(shifts, centring)] = rows(url, "SELECT shifts, centring FROM graph_api.growth_runs_v1")
    if switch:
        switched(url)
    assert detected(url)
    [(run_id,)] = rows(url, "SELECT run_id FROM analytics.runs WHERE status = 'succeeded'")
    checked(url, run_id)
    assert shifts == 1, "premise: the first batch moved the means"
    frame = [("centring_pending_drift", centring["pending_drift"]), ("centring_prior_weight", centring["prior_weight"])]
    assert rows(url, CENTRING) == ([] if switch else [*frame, ("centring_shift_count", shifts)])


def test_a_run_under_the_entity_term_writes_its_edges_and_its_markers(url: str, growth: str) -> None:
    grown(url, CONFIG | TERM)
    assert detected(url)
    [(run_id, metrics)] = rows(url, "SELECT run_id, metrics FROM analytics.runs")
    checked(url, run_id, Profile.model_validate(CONFIG | TERM))
    assert "entity" in metrics["seconds"] and metrics["entity_reach"] > 0 and metrics["entity_share"] > 0


def test_a_run_at_entity_weight_0_computes_no_term_and_writes_no_entity_marker(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(*_: object) -> supergraph.Term:
        raise AssertionError("the entity term computed at weight 0")

    monkeypatch.setattr(supergraph, "entity_term", refused)
    config = CONFIG | TERM | {"lambda_ent": 0}
    grown(url, config)
    assert detected(url)
    [(run_id, metrics)] = rows(url, "SELECT run_id, metrics FROM analytics.runs")
    checked(url, run_id, Profile.model_validate(config))
    assert "entity" not in metrics["seconds"]
    assert not {"entity_rho", "entity_reach", "entity_share"} & metrics.keys()
    replay = gate.stack(url, str(run_id))["replay"]  # S1.5's replay takes the run's steps: no term at weight 0
    assert all(replay[key] is None for key in gate.STORED)


def test_s1_5_s_gate_replays_a_named_run_cold_at_its_profile(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    grown(url, CONFIG | TERM)
    assert detected(url)
    real, asked = detect.detected, []
    monkeypatch.setattr(detect, "detected", lambda *args: asked.append(args[2:4]) or real(*args))
    [(run_id, epoch)] = rows(url, "SELECT run_id, based_on_epoch FROM analytics.runs")
    found = gate.stack(url, str(run_id))  # on a first run, cold is the run itself
    assert asked == [(Profile.model_validate(CONFIG | TERM), ({}, {}))]  # its profile and seed, no previous levels
    report = {(row["layer"], row["marker"]): row["value"] for row in found["report"]}
    assert found["run"]["run_id"] == str(run_id) and found["run"]["corpus"] == "c"
    assert found["run"]["epoch"] == found["epoch"] == epoch
    assert found["run"]["seed"] == CONFIG["seed"] and all(math.isfinite(v) for v in found["replay"].values())
    assert found["replay"] == {key: report["supergraph", key] for key in gate.RUN}
    assert found["graph"]["concepts"] == report["latent", "concepts"] and found["graph"]["memberships"] > 0
    stored = {key: found["run"]["metrics"][key] for key in ("concepts", *gate.STORED)}
    assert stored == {key: (found["graph"] | found["replay"])[key] for key in stored}  # the edges' markers, stored
    assert planted(url, {}) == 2
    assert detected(url)
    later = gate.stack(url, str(run_id))  # the run named, not the newer current one
    assert later["run"]["run_id"] == str(run_id) and later["run"]["epoch"] == epoch != later["epoch"]


def test_a_run_on_an_unchanged_graph_continues_every_community_and_supersedes_the_previous_run(
    url: str, growth: str
) -> None:
    grown(url)
    assert detected(url)
    [(first,)] = rows(url, "SELECT run_id FROM analytics.runs")
    assert planted(url, {}) == 2
    assert detected(url)
    [(second, previous, epoch, metrics)] = rows(
        url, "SELECT run_id, previous_run_id, based_on_epoch, metrics FROM analytics.runs WHERE status = 'succeeded'"
    )
    assert (previous, epoch, metrics["changed"]) == (first, 2, 0)
    assert rows(url, "SELECT status FROM analytics.runs WHERE run_id = %s", first) == [("superseded",)]
    assert rows(url, "SELECT run_id FROM analytics.current_run") == [(second,)]
    assert levels_of(url, second) == levels_of(url, first)  # every concept keeps both communities' ids
    lineage_events = rows(url, "SELECT DISTINCT event FROM analytics.lineage WHERE run_id = %s", second)
    assert lineage_events == [("continuation",)] and set(metrics["lineage"]) == {"continuation"}
    assert rows(url, "SELECT DISTINCT status, last_run FROM analytics.communities") == [("active", second)]
    checked(url, second)


@pytest.mark.parametrize("merged", [False, True])
def test_a_concept_gone_from_the_graph_counts_as_changed_unless_its_successor_stayed(
    url: str, growth: str, merged: bool
) -> None:
    grown(url)
    assert detected(url)
    [(first,)] = rows(url, "SELECT run_id FROM analytics.runs")
    before = levels_of(url, first)[0]
    gone = min(before)
    successor = min(c for c in before if before[c] == before[gone] and c != gone)
    with connect(url) as admin:
        status = "merged" if merged else "dormant"
        admin.execute("UPDATE graph.concepts SET status = %s WHERE concept_id = %s", (status, gone))
        if merged:
            admin.execute("INSERT INTO graph.concept_redirects VALUES (%s, %s, 'merge', 1)", (gone, successor))
    planted(url, {})
    assert detected(url)
    [(second, metrics)] = rows(url, "SELECT run_id, metrics FROM analytics.runs WHERE status = 'succeeded'")
    after = levels_of(url, second)[0]
    ends = {gone: successor} if merged else {}
    stayed = sum(after.get(ends.get(concept, concept)) == community for concept, community in before.items())
    assert gone not in after and metrics["changed"] == 1 - stayed / len(before)
    assert (metrics["changed"] == 0) == merged  # the merged concept's successor stayed, and so did every other


def test_a_job_that_finds_a_run_on_its_epoch_and_profile_completes_with_that_run(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = grown(url)
    read, exports = export.read, []
    monkeypatch.setattr(export, "read", lambda *args: exports.append(args) or read(*args))
    other = "INSERT INTO analytics.runs (run_id, job_id, corpus_id, analytics_profile, based_on_epoch, status)"
    with connect(url) as admin:  # a run on epoch 2 under another profile is not this job's
        admin.execute(other + " VALUES (gen_random_uuid(), gen_random_uuid(), 'c', 'analytics:x@0', 2, 'succeeded')")

    def raised(task: Task) -> None:  # epoch 2 arrives while the job runs: the scheduler queues a job for it
        planted(url, {})
        analytics.handler(30, 3)(task)

    assert detected(url, raised)
    assert detected(url)
    [(first_job, _, _, first), (_, status, _, second)] = rows(url, JOBS, analytics.JOB)
    assert status == "succeeded" and second == first and first["based_on_epoch"] == 2
    assert len(exports) == 1  # the second job found the run before any export
    ours = "SELECT run_id::text, job_id::text FROM analytics.runs WHERE analytics_profile = %s"
    assert rows(url, ours, profile) == [(first["run_id"], first_job)]
    completions = [e["payload"] for e in logged_events(url) if e["event_type"] == analytics.COMPLETED]
    assert completions == [first, first]


def test_a_failed_run_leaves_the_previous_run_current_and_nothing_of_its_own(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = grown(url)
    assert detected(url)
    [(first,)] = rows(url, "SELECT run_id FROM analytics.runs")
    state = [rows(url, f"SELECT * FROM analytics.{table} ORDER BY 1, 2") for table in STATE]
    planted(url, {})
    copy = analytics.copy

    def failing(conn: Any, table: str, written: Any) -> None:
        if table == "health_reports":  # the write's last rows
            raise RuntimeError("refused")
        copy(conn, table, written)

    monkeypatch.setattr(analytics, "copy", failing)
    assert detected(url)
    [_, (job_id, status, code, _)] = rows(url, JOBS, analytics.JOB)
    assert (status, code) == ("queued", "internal_error")  # retried later
    [(second, run_status)] = rows(url, "SELECT run_id, status FROM analytics.runs WHERE run_id <> %s", first)
    assert run_status == "failed"
    assert rows(url, "SELECT run_id, status FROM analytics_api.runs_v1 WHERE current") == [(first, "succeeded")]
    assert [rows(url, f"SELECT * FROM analytics.{table} ORDER BY 1, 2") for table in STATE] == state
    monkeypatch.undo()
    with connect(url) as admin:  # the row under another profile: the retry's job names the one it runs
        admin.execute("UPDATE pipeline.jobs SET available_at = now() WHERE job_id = %s", (job_id,))
        admin.execute("UPDATE analytics.runs SET analytics_profile = 'analytics:x@0' WHERE run_id = %s", (second,))
    assert detected(url)  # the retry reopens the run's row
    reopened = "SELECT run_id, status, analytics_profile FROM analytics.runs WHERE run_id <> %s"
    assert rows(url, reopened, first) == [(second, "succeeded", profile)]
    checked(url, second)


@pytest.mark.parametrize("failing", [False, True])
def test_an_attempt_that_lost_its_lease_to_a_completed_one_writes_nothing_and_marks_nothing(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, failing: bool
) -> None:
    grown(url)
    [(job_id, *_)] = rows(url, JOBS, analytics.JOB)
    report = health.report

    def overtaken(*args: Any) -> Any:  # the lease runs out here, and a second attempt runs the job to its end
        monkeypatch.setattr(health, "report", report)
        with connect(url) as admin:
            reclaim(admin, job_id)
            admin.execute("UPDATE pipeline.jobs SET available_at = now() WHERE job_id = %s", (job_id,))
        assert detected(url)
        if failing:  # and then the first attempt fails
            raise RuntimeError("refused")
        return report(*args)

    monkeypatch.setattr(health, "report", overtaken)
    with caplog.at_level(logging.INFO, "ig_common.worker"):
        assert detected(url)
    [(run_id, status)] = rows(url, "SELECT run_id, status FROM analytics.runs")
    assert status == "succeeded" and rows(url, JOBS, analytics.JOB)[0][1] == "succeeded"
    checked(url, run_id)
    one, two = (set(level.values()) for level in levels_of(url, run_id))
    assert rows(url, "SELECT count(*) FROM analytics.communities") == [(len(one) + len(two),)]
    if not failing:  # it found the run ended under the lock, and dropped its write
        assert [r.getMessage() for r in caplog.records] == ["lease lost; the job's uncommitted work is dropped"]


@pytest.mark.parametrize(
    ("owner", "name"),
    [
        (analytics, "opened"),
        (export, "read"),
        (supergraph, "edges"),
        (detect, "detected"),
        (lineage, "match"),
        (health, "report"),
        (analytics, "write"),
    ],
)
def test_a_crash_at_any_step_then_the_retry_ends_in_the_rows_of_a_run_without_one(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch, owner: ModuleType, name: str
) -> None:
    grown(url)
    crashed = once(monkeypatch, owner, name)
    with contextlib.suppress(Crash):
        detected(url)
    assert crashed.is_set()
    [(job_id, status, _, _)] = rows(url, JOBS, analytics.JOB)
    opened = rows(url, "SELECT run_id, status FROM analytics.runs")
    assert status == "running" and [status for _, status in opened] == ["running"]  # opened before any step
    with connect(url) as admin:
        reclaim(admin, job_id)
        admin.execute("UPDATE pipeline.jobs SET available_at = now() WHERE job_id = %s", (job_id,))
    assert detected(url)
    assert rows(url, "SELECT run_id, status FROM analytics.runs") == [(opened[0][0], "succeeded")]
    checked(url, opened[0][0])
    one, two = (set(level.values()) for level in levels_of(url, opened[0][0]))
    assert rows(url, "SELECT count(*) FROM analytics.communities") == [(len(one) + len(two),)]  # none minted twice


def test_the_rows_of_runs_beyond_the_kept_ones_are_pruned_and_every_community_id_resolves(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    grown(url)
    assert detected(url, keep=1)

    def apart(
        concepts: Any, edges: Any, profile: Any, previous: Any, redirects: Any
    ) -> tuple[detect.Levels, detect.Grain]:
        """Every concept alone at level 1, and all of them in one community at level 2."""
        nodes = sorted(concepts)
        return ({c: i for i, c in enumerate(nodes)}, dict.fromkeys(nodes, 0)), detect.Grain(
            profile.resolution_l2, 1, 1, None
        )

    other = "INSERT INTO analytics.runs (run_id, job_id, corpus_id, analytics_profile, based_on_epoch, status,"
    other += " finished_at) VALUES (%s, gen_random_uuid(), 'd', 'analytics:x@0', %s, 'superseded', now())"
    with connect(url) as admin:  # another corpus's runs, older than every run of `c`: none of `c`'s to prune
        for epoch in range(1, 4):
            [(planted_run,)] = admin.execute("SELECT gen_random_uuid()").fetchall()
            admin.execute(other, (planted_run, epoch))
            admin.execute("INSERT INTO analytics.health_reports VALUES (%s, 'latent', 'concepts', 1)", (planted_run,))
    for levels in (apart, None, None):
        planted(url, {})
        with monkeypatch.context() as patched:
            if levels:
                patched.setattr(detect, "detected", levels)
            assert detected(url, keep=1)
    runs = rows(url, "SELECT run_id, status FROM analytics.runs WHERE corpus_id = 'c' ORDER BY finished_at")
    assert [status for _, status in runs] == ["superseded"] * 3 + ["succeeded"]
    changed = [
        m["changed"]
        for (m,) in rows(url, "SELECT metrics FROM analytics.runs WHERE corpus_id = 'c' ORDER BY finished_at")
    ]
    assert changed == [None, 1, 1, 0]  # every concept left its community, came back to a new one, then stayed
    kept_elsewhere = "SELECT count(*) FROM analytics.health_reports h JOIN analytics.runs r USING (run_id)"
    assert rows(url, kept_elsewhere + " WHERE r.corpus_id = 'd'") == [(3,)]
    pruned, kept = [r for r, _ in runs[:2]], [r for r, _ in runs[2:]]
    for table in analytics.PER_RUN:
        assert rows(url, f"SELECT 1 FROM analytics.{table} WHERE run_id = ANY(%s)", pruned) == [], table
    for table in ("run_communities", "community_members", "health_reports"):
        joined = f"SELECT DISTINCT run_id FROM analytics.{table} JOIN analytics.runs r USING (run_id)"
        kept_runs = rows(url, joined + " WHERE r.corpus_id = 'c'")
        assert {r for (r,) in kept_runs} == set(kept), table
    assert {r for (r,) in rows(url, "SELECT DISTINCT run_id FROM analytics.lineage")} == {r for r, _ in runs}
    with connect(url, "navigation") as conn:  # criterion 4, as a consumer reads it
        lineage_rows = conn.execute("SELECT event, from_ids, to_ids FROM analytics_api.lineage_v1").fetchall()
        published = {community for _, before, after in lineage_rows for community in before + after}
        statuses = dict(
            conn.execute("SELECT DISTINCT community_id, status FROM analytics_api.communities_v1 WHERE corpus_id = 'c'")
        )
        current = {
            c
            for (c,) in conn.execute(
                "SELECT community_id FROM analytics_api.communities_v1 WHERE run_id = %s", (kept[-1],)
            )
        }
    assert published == statuses.keys()  # one status each, the pruned runs' communities included
    ends = {"merged": "merge", "split": "split", "retired": "death"}
    for community, status in statuses.items():
        if status == "active":
            assert community in current
            continue
        [(after,)] = [
            (after,) for event, before, after in lineage_rows if community in before and event == ends[status]
        ]
        assert (after == []) == (status == "retired") and all(c in statuses for c in after)
    assert {"merged", "split"} & set(statuses.values()) and "active" in statuses.values()


def test_a_run_whose_row_a_late_attempt_marked_failed_still_completes(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    grown(url)
    report = health.report

    def failed_meanwhile(*args: Any) -> Any:  # an attempt whose lease ran out fails while this one computes
        with connect(url) as admin:
            admin.execute("UPDATE analytics.runs SET status = 'failed'")
        return report(*args)

    monkeypatch.setattr(health, "report", failed_meanwhile)
    assert detected(url)
    [(run_id, status)] = rows(url, "SELECT run_id, status FROM analytics.runs")
    assert status == "succeeded" and rows(url, JOBS, analytics.JOB)[0][1] == "succeeded"
    checked(url, run_id)


def test_a_late_attempt_does_not_reopen_a_completed_run(url: str, growth: str) -> None:
    profile = grown(url)
    assert detected(url)
    [(run_id, job_id)] = rows(url, "SELECT run_id, job_id::text FROM analytics.runs")
    with connect(url, "analytics") as conn, pytest.raises(LeaseLost):
        analytics.opened(conn, job_id, "c", profile)
    assert rows(url, "SELECT run_id, status FROM analytics.runs") == [(run_id, "succeeded")]


def test_a_lease_lost_between_steps_stops_the_run(url: str, growth: str, monkeypatch: pytest.MonkeyPatch) -> None:
    grown(url)
    weighed: list[Any] = []
    monkeypatch.setattr(supergraph, "edges", lambda *args: weighed.append(args))

    def lost(task: Task) -> None:  # the heartbeat finds the lease gone during the export
        read = export.read

        def reading(*args: Any) -> Any:
            task.lost.set()
            return read(*args)

        monkeypatch.setattr(export, "read", reading)
        analytics.handler(30, 3)(task)

    assert detected(url, lost)
    assert weighed == []  # no step after the export ran
    assert rows(url, JOBS, analytics.JOB)[0][1] == "running"  # until its lease runs out and it is reclaimed
    assert rows(url, "SELECT status FROM analytics.runs") == [("running",)]


def test_a_job_under_a_profile_this_release_cannot_read_fails_for_good(url: str, growth: str) -> None:
    grown(url, CONFIG | {"seed": -1})
    assert detected(url)
    [(_, status, code, _)] = rows(url, JOBS, analytics.JOB)
    assert (status, code) == ("dead", "profile_mismatch")
    assert rows(url, "SELECT * FROM analytics.runs") == []


def test_the_process_runs_a_queued_run_on_its_worker(url: str, growth: str, monkeypatch: pytest.MonkeyPatch) -> None:
    grown(url)
    done = "SELECT status FROM pipeline.jobs WHERE job_type = %s"
    monkeypatch.setenv("IG_DATABASE_URL", role_url(url, "analytics"))
    monkeypatch.setenv("IG_ANALYTICS_POLL_SECONDS", "0.05")
    monkeypatch.setattr(process.logs, "configure", lambda service: None)

    def served(app: Any, **options: Any) -> None:  # the server runs until the worker has completed the job
        until(lambda: rows(url, done, analytics.JOB) == [("succeeded",)], 60)

    monkeypatch.setattr(process.uvicorn, "run", served)
    process.main()
    assert rows(url, done, analytics.JOB) == [("succeeded",)]
