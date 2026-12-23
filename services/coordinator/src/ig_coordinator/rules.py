"""The trigger table (01 §8, 09 §6.1) and its evaluator: the jobs that an event, or a timer, asks for.

The evaluator is pure. What a rule needs from the database comes through `Lookups`, which unit tests fake (plan
decision 3). A scheduler pass that stops reads its events again; evaluating an event again in the same state gives
the same jobs, whose idempotency keys repeat (09 §6). A job derived from an event of a campaign carries the campaign
(09 §8, rule 4); a campaign's completion starts no epoch, since its own closing event ends it.
"""

import dataclasses
import uuid
from collections.abc import Callable
from typing import Any, Protocol

Payload = dict[str, Any]

SEALED, EXTRACTED, RESOLVED = "ingestion.batch.sealed.v1", "entity.batch.extracted.v1", "entity.batch.resolved.v1"
GROWN, BUILT, EPOCH = "graph.latent.grown.v1", "graph.structural.built.v1", "graph.epoch.published.v1"
RUN, PASSPORTS = "analytics.run.completed.v1", "description.passports.updated.v1"
CAMPAIGN, LOADED = "pipeline.campaign.completed.v1", "ingestion.load.completed.v1"

# Job type: its profile kind, and the job type whose ordering key it runs under, or None when unordered (10 §5.1).
JOB_TYPES: dict[str, tuple[str, str | None]] = {
    "entity.extract": ("extractor", None),
    "entity.resolve": ("resolution", "entity.resolve"),
    "entity.consolidate": ("resolution", "entity.resolve"),
    "graph.grow_latent": ("growth", "graph.grow_latent"),
    "graph.build_structural": ("structural", "graph.build_structural"),
    "graph.consolidate_concepts": ("growth", "graph.grow_latent"),
    "graph.publish_epoch": ("growth", "graph.publish_epoch"),
    "analytics.detect_communities": ("analytics", "analytics.detect_communities"),
    "description.refresh_concepts": ("passport", "description.refresh_concepts"),
    "description.refresh_communities": ("passport", "description.refresh_communities"),
    "description.prewarm": ("summary", None),
    "navigation.build_layout": ("layout", None),
}
DETECT, REFRESH = "analytics.detect_communities", "description.refresh_concepts"
COALESCED = {DETECT, REFRESH}
# 09 §6.2 [Proposed]. ponytail: the changed-concepts share is not evaluated while a run may follow every epoch (PL-51);
# Stage 5's measured run time sets both thresholds.
MIN_EPOCHS_BETWEEN_RUNS = 1


@dataclasses.dataclass(frozen=True)
class Event:
    event_id: str
    event_type: str
    corpus_id: str
    correlation_id: str
    payload: Payload
    traceparent: str | None = None
    campaign_id: str | None = None


@dataclasses.dataclass(frozen=True)
class Key:
    """An ordering key: the highest sequence of its jobs, the id of its queued job of highest sequence if any,
    whether one runs."""

    highest: int | None
    queued: str | None
    running: bool


class Lookups(Protocol):
    """What the rules read about one corpus."""

    def bound(self, kind: str) -> str | None:
        """The profile of this kind bound to the corpus."""

    def latest(self, event_type: str, **fields: Any) -> Payload | None:
        """The payload of the newest event of this type, outside campaigns, whose payload has these fields."""

    def key(self, ordering_key: str) -> Key: ...

    def through(self, epoch: int) -> int | None:
        """The `through_batch_seq` of the epoch's published event, a campaign's included; None if none is logged."""

    def processing(self) -> bool:
        """Whether a document or a load job of the corpus is queued or running."""


@dataclasses.dataclass(frozen=True)
class Enqueue:
    job: Payload


@dataclasses.dataclass(frozen=True)
class Raise:
    """A coalesced rule moves its queued job to a newer scope instead of adding one (09 §6.1)."""

    job_id: str
    job: Payload


Action = Enqueue | Raise


@dataclasses.dataclass(frozen=True)
class Want:
    """What a rule asks for. A scope id of None is the triggering event; a sequence of None is the key's highest."""

    kind: str
    id: int | str | None
    sequence: int | None
    input: Payload


Rule = Callable[[Payload, Lookups], Want | None]


def _per_batch(p: Payload, q: Lookups) -> Want:
    return Want("batch", p["batch_seq"], p["batch_seq"], {"batch_id": p["batch_id"], "batch_seq": p["batch_seq"]})


def _build_structural(p: Payload, q: Lookups) -> Want:
    inputs = {"batch_seq": p["batch_seq"], "through_change_seq": p["through_change_seq"], "cause": p["cause"]}
    if p["cause"] == "batch":
        return Want("batch", p["batch_seq"], p["through_change_seq"], inputs)
    return Want("corpus", None, p["through_change_seq"], inputs)


def _batch_epoch(seq: int) -> Want:
    return Want("batch", seq, seq, {"through_batch_seq": seq, "cause": "batch"})


def _epoch_after_latent(p: Payload, q: Lookups) -> Want | None:
    """The latent half of the key join; alone while no structural profile is bound (01 §8)."""
    if p["cause"] != "batch":
        return None
    if q.bound("structural") and q.latest(BUILT, batch_seq=p["batch_seq"], cause="batch") is None:
        return None
    return _batch_epoch(p["batch_seq"])


def _epoch_after_structural(p: Payload, q: Lookups) -> Want | None:
    if p["cause"] != "batch" or q.latest(GROWN, batch_seq=p["batch_seq"], cause="batch") is None:
        return None
    return _batch_epoch(p["batch_seq"])


def _epoch_after_change(p: Payload, q: Lookups) -> Want | None:
    """A graph change outside a batch: a consolidation, a threshold sweep or a rebuild."""
    return (
        None if p["cause"] == "batch" else Want("corpus", None, None, {"through_batch_seq": None, "cause": p["cause"]})
    )


def run_due(epoch: int, last_run: Payload | None, min_epochs: int = MIN_EPOCHS_BETWEEN_RUNS) -> bool:
    """The run policy of 09 §6.2: no run yet, or enough epochs since the last run's basis."""
    return last_run is None or epoch - last_run["based_on_epoch"] >= min_epochs


def _per_epoch(p: Payload, q: Lookups) -> Want:
    return Want("epoch", p["epoch"], p["epoch"], {"epoch": p["epoch"]})


def _run_if_due(p: Payload, q: Lookups) -> Want | None:
    """09 §6.2: every due epoch asks for a run (PL-106); the coalescing keeps one running and one queued."""
    return _per_epoch(p, q) if run_due(p["epoch"], q.latest(RUN)) else None


def _per_run(run_id: str, epoch: int) -> Want:
    return Want("run", run_id, epoch, {"run_id": run_id, "based_on_epoch": epoch})


def _communities_after_run(p: Payload, q: Lookups) -> Want | None:
    """The bound join, run first: the concept passports must be at or beyond the run's epoch."""
    concepts = q.latest(PASSPORTS, scope="concepts")
    if concepts is None or concepts["basis"]["epoch"] < p["based_on_epoch"]:
        return None
    return _per_run(p["run_id"], p["based_on_epoch"])


def _communities_after_passports(p: Payload, q: Lookups) -> Want | None:
    """The bound join, passports first. Runs follow epochs in order, so only the newest run can still be waiting."""
    run = q.latest(RUN) if p["scope"] == "concepts" else None
    if run is None or run["based_on_epoch"] > p["basis"]["epoch"]:
        return None
    return _per_run(run["run_id"], run["based_on_epoch"])


def _after_community_passports(p: Payload, q: Lookups) -> Want | None:
    return _per_run(p["basis"]["run_id"], p["basis"]["epoch"]) if p["scope"] == "communities" else None


def _settled(basis: Payload, q: Lookups) -> Want | None:
    """09 §6.1 (PL-107): the run's pre-warm only once its epoch covers the newest sealed batch and no document or load
    job is open, so a load pays for one pre-warm, not one a run. An epoch whose event is not logged is not settled."""
    through, newest = q.through(basis["epoch"]), q.latest(SEALED)
    if through is None or through < (newest["batch_seq"] if newest else 0) or q.processing():
        return None
    return _per_run(basis["run_id"], basis["epoch"])


def _prewarm_after_passports(p: Payload, q: Lookups) -> Want | None:
    return _settled(p["basis"], q) if p["scope"] == "communities" else None


def _prewarm_after_load(p: Payload, q: Lookups) -> Want | None:
    """A load's end and its last run's passports come in either order; the second asks, for the newest run with
    community passports, and the run's key keeps a repeat to one job."""
    passports = q.latest(PASSPORTS, scope="communities")
    return _settled(passports["basis"], q) if passports else None


RULES: dict[str, tuple[tuple[str, Rule], ...]] = {
    SEALED: (("entity.extract", _per_batch), ("graph.grow_latent", _per_batch)),
    EXTRACTED: (("entity.resolve", _per_batch),),
    RESOLVED: (("graph.build_structural", _build_structural),),
    GROWN: (("graph.publish_epoch", _epoch_after_latent), ("graph.publish_epoch", _epoch_after_change)),
    BUILT: (("graph.publish_epoch", _epoch_after_structural), ("graph.publish_epoch", _epoch_after_change)),
    EPOCH: (("analytics.detect_communities", _run_if_due), ("description.refresh_concepts", _per_epoch)),
    RUN: (("description.refresh_communities", _communities_after_run),),
    PASSPORTS: (
        ("description.refresh_communities", _communities_after_passports),
        ("navigation.build_layout", _after_community_passports),
        ("description.prewarm", _prewarm_after_passports),
    ),
    LOADED: (("description.prewarm", _prewarm_after_load),),
}


def _job(job_type: str, corpus_id: str, profile: str, want: Want, trigger: str, q: Lookups) -> Payload:
    """The job contract's fields that the scheduler chooses (10 §5); the ordering key is `<job type>|<corpus_id>`."""
    key_type = JOB_TYPES[job_type][1]
    ordering_key = f"{key_type}|{corpus_id}" if key_type else None
    sequence = want.sequence
    if ordering_key is None:
        sequence = None
    elif sequence is None:  # a corpus-scoped ordered job takes the key's highest sequence (10 §5)
        sequence = q.key(ordering_key).highest or 0
    return {
        "job_type": job_type,
        "corpus_id": corpus_id,
        "scope": {"kind": want.kind, "id": trigger if want.id is None else str(want.id)},
        "profile_id": profile,
        "ordering_key": ordering_key,
        "sequence": sequence,
        "input": want.input,
    }


def _coalesce(job: Payload, q: Lookups) -> list[Action]:
    """At most one queued job per key: a newer trigger raises it; one at or below the key's newest job does nothing."""
    key = q.key(job["ordering_key"])
    if key.highest is not None and key.highest >= job["sequence"]:
        return []
    return [Raise(key.queued, job) if key.queued else Enqueue(job)]


def evaluate(event: Event, q: Lookups) -> list[Action]:
    """The actions the trigger table asks for on this event of one corpus."""
    actions: list[Action] = []
    for job_type, rule in RULES.get(event.event_type, ()):
        profile = q.bound(JOB_TYPES[job_type][0])
        if profile is None:  # an unbound stage creates no jobs (09 §6)
            continue
        want = rule(event.payload, q)
        if want is None:
            continue
        job = _job(job_type, event.corpus_id, profile, want, event.event_id, q)
        job |= {"correlation_id": event.correlation_id, "causation_id": event.event_id}
        if event.campaign_id:
            job["campaign_id"] = event.campaign_id
        if event.traceparent:
            job["traceparent"] = event.traceparent
        actions += _coalesce(job, q) if job_type in COALESCED else [Enqueue(job)]
    return actions


def operator_run(corpus_id: str, epoch: int, profile: str, cause: str, q: Lookups) -> list[Action]:
    """An operator's run (09 §6.2) under the bound profile: the epoch's job, regardless of the run policy, through the
    same coalescing."""
    job = _job(DETECT, corpus_id, profile, _per_epoch({"epoch": epoch}, q), cause, q)
    return _coalesce(job | {"correlation_id": cause, "causation_id": cause}, q)


def fire_timer(corpus_id: str, job_type: str, fired_at: str, q: Lookups) -> Action | None:
    """A timer rule (09 §6.1): nothing while its key has queued or running work."""
    kind, key_type = JOB_TYPES[job_type]
    key = q.key(f"{key_type}|{corpus_id}")
    profile = q.bound(kind)
    if profile is None or key.queued or key.running:
        return None
    job = _job(job_type, corpus_id, profile, Want("corpus", None, None, {}), fired_at, q)
    cause = str(uuid.uuid4())  # a timer has no causing message
    return Enqueue(job | {"correlation_id": cause, "causation_id": cause})
