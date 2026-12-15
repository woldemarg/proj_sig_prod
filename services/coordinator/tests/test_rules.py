"""The trigger table on fake lookups (09 §11, unit row): every rule kind, both joins, coalescing, timers."""

import dataclasses
import uuid
from typing import Any

from ig_coordinator.rules import Enqueue, Event, Key, Raise, evaluate, fire_timer, operator_run, run_due

SEALED, EXTRACTED, RESOLVED = "ingestion.batch.sealed.v1", "entity.batch.extracted.v1", "entity.batch.resolved.v1"
GROWN, BUILT, EPOCH = "graph.latent.grown.v1", "graph.structural.built.v1", "graph.epoch.published.v1"
RUN, PASSPORTS = "analytics.run.completed.v1", "description.passports.updated.v1"
CAMPAIGN, LOADED = "pipeline.campaign.completed.v1", "ingestion.load.completed.v1"
ALL_KINDS = ("extractor", "resolution", "growth", "structural", "analytics", "passport", "summary", "layout")
BATCH_ID = str(uuid.uuid4())
RUN_ID = str(uuid.uuid4())


@dataclasses.dataclass
class Fake:
    """The lookups of one corpus: bound profiles, its event log (oldest first, a campaign's events among them), the
    state of ordering keys, and whether a document or load job is open."""

    kinds: tuple[str, ...] = ALL_KINDS
    log: list[tuple[str, dict[str, Any]]] = dataclasses.field(default_factory=list)
    keys: dict[str, Key] = dataclasses.field(default_factory=dict)
    open_jobs: bool = False

    def bound(self, kind: str) -> str | None:
        return f"{kind}:p@000000000000" if kind in self.kinds else None

    def latest(self, event_type: str, **fields: Any) -> dict[str, Any] | None:
        matches = [p for t, p in self.log if t == event_type and fields.items() <= p.items()]
        return matches[-1] if matches else None

    def key(self, ordering_key: str) -> Key:
        return self.keys.get(ordering_key, Key(None, None, False))

    def through(self, epoch: int) -> int | None:
        found = self.latest(EPOCH, epoch=epoch)
        return found and found["through_batch_seq"]

    def processing(self) -> bool:
        return self.open_jobs


def event(event_type: str, **payload: Any) -> Event:
    return Event(str(uuid.uuid4()), event_type, "c", str(uuid.uuid4()), payload, traceparent=None)


def jobs(actions: list[Enqueue | Raise]) -> list[tuple[str, str, str, int | None]]:
    """Each action's job as (type, scope, ordering key, sequence)."""
    return [
        (
            a.job["job_type"],
            f"{a.job['scope']['kind']}:{a.job['scope']['id']}",
            a.job["ordering_key"],
            a.job["sequence"],
        )
        for a in actions
    ]


def sealed(seq: int) -> Event:
    return event(SEALED, batch_id=BATCH_ID, batch_seq=seq, chunks_added=3)


def test_a_sealed_batch_fans_out_to_extraction_and_ordered_growth_with_the_event_s_correlation() -> None:
    trigger = sealed(2)
    actions = evaluate(trigger, Fake())
    assert jobs(actions) == [
        ("entity.extract", "batch:2", None, None),
        ("graph.grow_latent", "batch:2", "graph.grow_latent|c", 2),
    ]
    grow = actions[1].job
    assert grow["input"] == {"batch_id": BATCH_ID, "batch_seq": 2}
    assert (grow["profile_id"], grow["corpus_id"]) == ("growth:p@000000000000", "c")
    assert (grow["correlation_id"], grow["causation_id"]) == (trigger.correlation_id, trigger.event_id)
    assert "traceparent" not in grow
    traced = dataclasses.replace(trigger, traceparent="00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01")
    assert {a.job["traceparent"] for a in evaluate(traced, Fake())} == {traced.traceparent}


def test_an_unbound_stage_creates_no_job() -> None:
    assert jobs(evaluate(sealed(1), Fake(kinds=("growth",)))) == [
        ("graph.grow_latent", "batch:1", "graph.grow_latent|c", 1)
    ]
    assert evaluate(sealed(1), Fake(kinds=())) == []


def test_direct_rules_carry_the_batch_or_the_change_sequence() -> None:
    extracted = event(EXTRACTED, batch_id=BATCH_ID, batch_seq=3)
    assert jobs(evaluate(extracted, Fake())) == [("entity.resolve", "batch:3", "entity.resolve|c", 3)]
    resolved = event(RESOLVED, batch_seq=3, cause="batch", through_change_seq=40)
    [build] = evaluate(resolved, Fake())
    assert jobs([build]) == [("graph.build_structural", "batch:3", "graph.build_structural|c", 40)]
    assert build.job["input"] == {"batch_seq": 3, "through_change_seq": 40, "cause": "batch"}
    consolidated = event(RESOLVED, batch_seq=None, cause="consolidation", through_change_seq=41)
    assert jobs(evaluate(consolidated, Fake())) == [
        ("graph.build_structural", f"corpus:{consolidated.event_id}", "graph.build_structural|c", 41)
    ]


def grown(seq: int | None, cause: str = "batch") -> dict[str, Any]:
    return {"batch_seq": seq, "cause": cause, "growth_run": 1, "concepts_total": 9}


def built(seq: int | None, cause: str = "batch") -> dict[str, Any]:
    return {"batch_seq": seq, "cause": cause, "through_change_seq": 40}


def test_the_key_join_fires_on_the_second_graph_event_of_a_batch_in_either_order() -> None:
    epoch_of_batch_4 = [("graph.publish_epoch", "batch:4", "graph.publish_epoch|c", 4)]
    fake = Fake()
    assert evaluate(event(GROWN, **grown(4)), fake) == []  # the structural event of batch 4 is not there yet
    fake.log += [(BUILT, built(3)), (GROWN, grown(4)), (BUILT, built(4, "consolidation"))]
    assert evaluate(event(GROWN, **grown(4)), fake) == []  # neither another batch's nor a consolidation's counts
    fake.log.append((BUILT, built(4)))
    [publish] = evaluate(event(BUILT, **built(4)), fake)
    assert jobs([publish]) == epoch_of_batch_4
    assert publish.job["input"] == {"through_batch_seq": 4, "cause": "batch"}
    reverse = Fake(log=[(BUILT, built(4))])
    assert jobs(evaluate(event(GROWN, **grown(4)), reverse)) == epoch_of_batch_4
    other_batch = Fake(log=[(GROWN, grown(3))])
    assert evaluate(event(BUILT, **built(4)), other_batch) == []  # the structural half waits for its own batch too


def test_without_a_structural_profile_the_latent_event_alone_publishes_the_epoch() -> None:
    latent_only = Fake(kinds=("growth",))
    assert jobs(evaluate(event(GROWN, **grown(1)), latent_only)) == [
        ("graph.publish_epoch", "batch:1", "graph.publish_epoch|c", 1)
    ]


def test_a_graph_change_outside_a_batch_publishes_a_corpus_epoch_at_the_key_s_highest_sequence() -> None:
    keys = {"graph.publish_epoch|c": Key(7, None, False)}
    for fake in (Fake(keys=keys), Fake(kinds=("growth",), keys=keys)):
        for trigger in (event(GROWN, **grown(None, "consolidation")), event(BUILT, **built(None, "threshold_sweep"))):
            [publish] = evaluate(trigger, fake)
            scope = f"corpus:{trigger.event_id}"
            assert jobs([publish]) == [("graph.publish_epoch", scope, "graph.publish_epoch|c", 7)]
            assert publish.job["input"] == {"through_batch_seq": None, "cause": trigger.payload["cause"]}
    [first] = evaluate(event(GROWN, **grown(None, "consolidation")), Fake())
    assert first.job["sequence"] == 0  # a key that never had a job starts below every batch


def test_a_campaign_s_events_lead_to_jobs_of_the_campaign_and_its_completion_to_none() -> None:
    campaign = str(uuid.uuid4())
    fake = Fake(keys={"graph.publish_epoch|c": Key(7, None, False), "graph.build_structural|c": Key(40, None, False)})
    switches = [  # 09 §8, rule 4: each switch event leads to one epoch of its cause, a reresolve's through its build
        (event(GROWN, **grown(8, "rebuild")), "graph.publish_epoch", "rebuild"),
        (event(BUILT, **built(None, "threshold_sweep")), "graph.publish_epoch", "threshold_sweep"),
        (
            event(RESOLVED, batch_seq=None, cause="reresolve", through_change_seq=41),
            "graph.build_structural",
            "reresolve",
        ),
        (event(BUILT, **built(None, "reresolve")), "graph.publish_epoch", "reresolve"),
    ]
    for trigger, job_type, cause in switches:
        [job] = [a.job for a in evaluate(dataclasses.replace(trigger, campaign_id=campaign), fake)]
        assert (job["job_type"], job["scope"]["kind"], job["input"]["cause"]) == (job_type, "corpus", cause)
        assert job["campaign_id"] == campaign
        assert "campaign_id" not in evaluate(trigger, fake)[0].job  # the same event outside a campaign
    completed = event(CAMPAIGN, campaign_id=campaign, kind="reresolve", jobs_succeeded=3, jobs_dead=0)
    assert evaluate(completed, fake) == []  # its own epoch ended the campaign


def epoch(n: int) -> Event:
    return event(EPOCH, epoch=n, cause="batch", through_batch_seq=n, changed_concepts=3)


def test_a_coalesced_rule_enqueues_raises_the_queued_job_or_does_nothing() -> None:
    refresh = "description.refresh_concepts|c"
    assert jobs([a for a in evaluate(epoch(5), Fake()) if a.job["job_type"] == "description.refresh_concepts"]) == [
        ("description.refresh_concepts", "epoch:5", refresh, 5)
    ]
    queued = Fake(keys={refresh: Key(5, "q", False), "analytics.detect_communities|c": Key(5, None, True)})
    raised = [a for a in evaluate(epoch(6), queued) if isinstance(a, Raise)]
    assert [(a.job_id, a.job["scope"]) for a in raised] == [("q", {"kind": "epoch", "id": "6"})]
    assert [a.job["job_type"] for a in evaluate(epoch(6), queued) if isinstance(a, Enqueue)] == [
        "analytics.detect_communities"  # its epoch-5 job runs, so epoch 6 queues behind it
    ]
    assert evaluate(epoch(5), queued) == []  # at or below the key's highest sequence


def test_a_coalesced_trigger_at_or_below_the_key_s_newest_job_enqueues_nothing() -> None:
    """Epoch 3 was coalesced into epoch 6's job, which has finished: neither epoch asks for a job."""
    done = Fake(
        keys={k: Key(6, None, False) for k in ("description.refresh_concepts|c", "analytics.detect_communities|c")}
    )
    assert evaluate(epoch(3), done) == []
    assert evaluate(epoch(6), done) == []


def test_the_run_policy_asks_for_a_run_with_no_run_yet_or_enough_epochs_since_the_last_one() -> None:
    assert run_due(4, None, min_epochs=2)
    assert not run_due(4, {"based_on_epoch": 3}, min_epochs=2)
    assert run_due(5, {"based_on_epoch": 3}, min_epochs=2)
    fake = Fake(kinds=("analytics",), log=[(RUN, {"run_id": RUN_ID, "based_on_epoch": 5})])
    assert evaluate(epoch(5), fake) == []  # the default policy: a run follows every newer epoch
    assert jobs(evaluate(epoch(6), fake)) == [
        ("analytics.detect_communities", "epoch:6", "analytics.detect_communities|c", 6)
    ]


def test_every_epoch_asks_for_a_run_even_behind_the_newest_sealed_batch_and_the_coalescing_raises_the_queued() -> None:
    def asked(trigger: Event, fake: Fake) -> list[Enqueue | Raise]:
        return [a for a in evaluate(trigger, fake) if a.job["job_type"] == "analytics.detect_communities"]

    def ran(n: int) -> list[tuple[str, str, str, int | None]]:
        return [("analytics.detect_communities", f"epoch:{n}", "analytics.detect_communities|c", n)]

    load = Fake(log=[(SEALED, sealed(n).payload) for n in range(1, 9)])  # eight batches sealed together (PL-106)
    assert [jobs(asked(epoch(n), load)) for n in range(1, 9)] == [ran(n) for n in range(1, 9)]
    for cause in ("consolidation", "rebuild"):  # another cause, a campaign's included, asks as before
        other = event(EPOCH, epoch=9, cause=cause, through_batch_seq=3, changed_concepts=3)
        assert jobs(asked(other, load)) == ran(9)
    running = Fake(log=load.log, keys={"analytics.detect_communities|c": Key(3, "q", True)})
    [raised] = asked(epoch(5), running)  # one run running, one queued: the newer epoch raises the queued one
    assert isinstance(raised, Raise) and (raised.job_id, raised.job["sequence"]) == ("q", 5)


def test_an_operator_s_run_asks_for_the_epoch_s_job_regardless_of_the_policy_through_the_coalescing() -> None:
    cause, key, profile = str(uuid.uuid4()), "analytics.detect_communities|c", "analytics:p@000000000000"
    ran = Fake(kinds=("analytics",), log=[(RUN, {"run_id": RUN_ID, "based_on_epoch": 5})])  # not due at 5
    [enqueued] = operator_run("c", 5, profile, cause, ran)
    assert isinstance(enqueued, Enqueue) and jobs([enqueued]) == [("analytics.detect_communities", "epoch:5", key, 5)]
    assert (enqueued.job["input"], enqueued.job["correlation_id"], enqueued.job["causation_id"]) == (
        {"epoch": 5},
        cause,
        cause,
    )
    raised = operator_run("c", 5, profile, cause, Fake(keys={key: Key(4, "q", False)}))
    assert [(a.job_id, a.job["sequence"]) for a in raised if isinstance(a, Raise)] == [("q", 5)]
    assert operator_run("c", 5, profile, cause, Fake(keys={key: Key(5, None, False)})) == []
    behind = Fake(log=[(SEALED, sealed(n).payload) for n in range(1, 9)])  # its epoch behind the newest sealed batch
    assert jobs(operator_run("c", 5, profile, cause, behind)) == [("analytics.detect_communities", "epoch:5", key, 5)]


def run_done(based_on: int) -> dict[str, Any]:
    return {"run_id": RUN_ID, "based_on_epoch": based_on, "levels": 2}


def concepts(at: int) -> dict[str, Any]:
    return {"scope": "concepts", "basis": {"epoch": at}, "nodes_updated": 5}


def test_the_bound_join_fires_when_concept_passports_reach_the_run_s_epoch_in_either_order() -> None:
    communities_of_run = [("description.refresh_communities", f"run:{RUN_ID}", "description.refresh_communities|c", 4)]
    assert evaluate(event(RUN, **run_done(4)), Fake()) == []  # no concept passports yet
    at_the_run = Fake(log=[(RUN, run_done(4))])
    assert jobs(evaluate(event(PASSPORTS, **concepts(4)), at_the_run)) == communities_of_run
    fake = Fake(log=[(PASSPORTS, concepts(3))])
    assert evaluate(event(RUN, **run_done(4)), fake) == []  # passports still describe epoch 3
    fake.log += [(RUN, run_done(4)), (PASSPORTS, concepts(5))]
    [refresh] = evaluate(event(PASSPORTS, **concepts(5)), fake)
    assert jobs([refresh]) == communities_of_run
    assert refresh.job["input"] == {"run_id": RUN_ID, "based_on_epoch": 4}
    reverse = Fake(log=[(PASSPORTS, concepts(4))])
    assert jobs(evaluate(event(RUN, **run_done(4)), reverse)) == communities_of_run


def communities(based_on: int) -> dict[str, Any]:
    return {"scope": "communities", "basis": {"epoch": based_on, "run_id": RUN_ID}, "nodes_updated": 2}


def published(n: int) -> list[tuple[str, dict[str, Any]]]:
    """Batches 1 to `n` sealed and their epochs published."""
    return [(SEALED, sealed(k).payload) for k in range(1, n + 1)] + [(EPOCH, epoch(k).payload) for k in range(1, n + 1)]


PREWARM = [("description.prewarm", f"run:{RUN_ID}", None, None)]


def prewarms(trigger: Event, fake: Fake) -> list[tuple[str, str, str, int | None]]:
    return [j for j in jobs(evaluate(trigger, fake)) if j[0] == "description.prewarm"]


def test_community_passports_ask_for_the_layout_and_on_a_settled_corpus_for_the_prewarm() -> None:
    passports = event(PASSPORTS, **communities(4))
    settled = Fake(log=published(4) + [(RUN, run_done(4))])
    assert jobs(evaluate(passports, settled)) == [("navigation.build_layout", f"run:{RUN_ID}", None, None)] + PREWARM
    no_summary = Fake(kinds=tuple(k for k in ALL_KINDS if k != "summary"), log=settled.log)
    assert [a.job["job_type"] for a in evaluate(passports, no_summary)] == ["navigation.build_layout"]
    behind = Fake(log=settled.log + [(SEALED, sealed(5).payload)])  # a newer batch sealed: an intermediate map
    busy = Fake(log=settled.log, open_jobs=True)  # a document or a load job queued or running
    unlogged = Fake(log=[(SEALED, sealed(4).payload)])  # the run's epoch is not in the log
    for unsettled in (behind, busy, unlogged):
        assert [j[0] for j in jobs(evaluate(passports, unsettled))] == ["navigation.build_layout"]  # no wait
    regrown = Fake(log=settled.log + [(EPOCH, {"epoch": 9, "cause": "batch", "through_batch_seq": 4})])
    assert prewarms(event(PASSPORTS, **communities(9)), regrown) == PREWARM  # a campaign's epoch: renumbered, covering


def test_a_load_s_end_and_its_last_run_s_passports_ask_for_the_prewarm_in_either_order_both_for_the_same_run() -> None:
    loaded = event(LOADED, documents=4, skipped=0, batches=[1, 2, 3, 4])
    ran = published(4) + [(RUN, run_done(4))]
    passports_first = Fake(log=ran + [(PASSPORTS, communities(4))], open_jobs=True)  # the load job still runs
    assert prewarms(event(PASSPORTS, **communities(4)), passports_first) == []
    passports_first.open_jobs = False  # it completed with its event
    assert prewarms(loaded, passports_first) == PREWARM
    load_first = Fake(log=ran + [(PASSPORTS, communities(3)), (LOADED, loaded.payload)])  # newest passports behind
    assert prewarms(loaded, load_first) == []
    load_first.log.append((PASSPORTS, communities(4)))
    assert prewarms(event(PASSPORTS, **communities(4)), load_first) == PREWARM
    assert prewarms(loaded, Fake(log=ran)) == []  # no run has community passports yet
    assert prewarms(loaded, Fake(kinds=("passport",), log=passports_first.log)) == []  # no summary profile


def test_a_timer_waits_while_its_key_has_work_and_otherwise_takes_the_key_s_highest_sequence() -> None:
    at = "2026-12-05T10:00:00Z"
    busy = Fake(keys={"entity.resolve|c": Key(5, "q", False)})
    assert fire_timer("c", "entity.consolidate", at, busy) is None
    assert fire_timer("c", "entity.consolidate", at, Fake(keys={"entity.resolve|c": Key(5, None, True)})) is None
    resolved = fire_timer("c", "entity.consolidate", at, Fake(keys={"entity.resolve|c": Key(5, None, False)}))
    assert resolved is not None and jobs([resolved]) == [("entity.consolidate", f"corpus:{at}", "entity.resolve|c", 5)]
    idle = Fake(keys={"graph.grow_latent|c": Key(8, None, False)})
    action = fire_timer("c", "graph.consolidate_concepts", at, idle)
    assert action is not None and jobs([action]) == [
        ("graph.consolidate_concepts", f"corpus:{at}", "graph.grow_latent|c", 8)
    ]
    first = fire_timer("c", "graph.consolidate_concepts", at, Fake())
    assert first is not None and first.job["sequence"] == 0  # a key that never had a job starts below every batch
    assert fire_timer("c", "graph.consolidate_concepts", at, Fake(kinds=(), keys=idle.keys)) is None
