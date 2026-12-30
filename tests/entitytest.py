"""Helpers of the entity service's tests: corpora bound to the service's profiles, documents of chosen texts sealed
batch by batch, the extractor and the resolver run until nothing is claimable, and the oracle of 03 §7.3."""

import json
from pathlib import Path
from typing import Any

import numpy as np
from contracts import validate
from ig_common.forms import word_grams
from ig_common.profiles import register
from ig_common.worker import Worker
from ig_coordinator import scheduler
from ig_entity import extract, mentions, resolve
from ig_graph import structural
from ig_ingestion import journal
from ingestiontest import FIXTURE, JOURNAL, add, bind_parity, seal, supersede
from pgtest import connect, role_url, rows
from pipelinetest import bind
from psycopg.types.json import Jsonb

CONFIGS = {p["name"]: p["config"] for p in mentions.PROFILES}
STUB: extract.Models = {extract.key(CONFIGS["stub"]): extract.stub}
NAMED = """
SELECT c.text, e.canonical_key, l.link_type FROM entity.links l
JOIN ingestion.chunks c USING (chunk_id) JOIN entity.entities e USING (entity_id) WHERE l.corpus_id = %s
"""  # comparable across corpora
STATES = """
SELECT input->>'batch_seq', status, error->>'code', error->>'retryable' FROM pipeline.jobs
WHERE job_type = %s ORDER BY 1
"""
IN_ORDER = "SELECT chunk_id FROM ingestion.chunks ORDER BY batch_seq, chunk_id"
CURRENT = """
SELECT c.chunk_id, c.text, m.spans FROM ingestion_api.chunks_v1 c
JOIN pipeline_api.corpus_profiles_v1 p ON (p.corpus_id, p.kind) = (c.corpus_id, 'extractor')
LEFT JOIN entity.mentions m ON (m.text_hash, m.extractor_profile) = (c.text_hash, p.profile_id)
WHERE c.corpus_id = %s AND c.batch_seq IS NOT NULL AND c.retired_batch_seq IS NULL
"""


def holding(predict: extract.Predict) -> extract.Models:
    """A worker's models: `predict` in place of the `stub` model."""
    return {extract.key(CONFIGS["stub"]): predict}


def bound(
    url: str,
    extractor: str = "stub",
    corpus: str = "c",
    resolution: dict[str, Any] | None = None,
    structural: dict[str, Any] | None = None,
) -> str:
    """The entity service's profile set registered, its `extractor` profile and the `exact` resolution, or a profile
    of the `resolution` configuration, bound to `corpus`, registered if new, before its first seal, with a profile
    of the `structural` configuration if one is given; the extractor's id."""
    with connect(url) as admin:
        admin.execute(
            "INSERT INTO pipeline.corpora (corpus_id, title) VALUES (%s, 't') ON CONFLICT DO NOTHING", (corpus,)
        )
    with connect(url, "entity") as conn:
        ids = dict(zip((p["name"] for p in mentions.PROFILES), register(conn, "ig_entity"), strict=True))
    kinds = {"structural": structural} if structural else {}
    bind(url, corpus, "other", extractor=ids[extractor], resolution=resolution or ids["exact"], **kinds)
    return ids[extractor]


def corpus(url: str, batches: list[list[str]], extractor: str = "stub", config: dict[str, Any] | None = None) -> str:
    """Corpus `c` imported from a journal of a document of `texts` a batch, bound as `bound` does, every batch sealed
    and scheduled, its extraction under a new profile of `config` if one is given; the extractor's id."""
    profile = bound(url, extractor)
    bind_parity(url)
    with connect(url, "ingestion") as conn:
        journal.load(conn, "c", generated(batches))
    with connect(url, "coordinator") as conn:
        scheduler.schedule(conn, "c")
    if config is not None:
        with connect(url) as admin:
            register = "SELECT pipeline.register_profile('extractor', 'custom', %s)"
            [(profile,)] = admin.execute(register, (Jsonb(config),)).fetchall()
            admin.execute("UPDATE pipeline.jobs SET profile_id = %s WHERE job_type = 'entity.extract'", (profile,))
    return profile


def generated(batches: list[list[str]]) -> journal.Source:
    """A journal of a document of `texts` a batch, with random unit vectors of the parity dimension."""
    texts = [text for batch in batches for text in batch]
    ends = list(np.cumsum([len(batch) for batch in batches]))
    vectors = np.random.default_rng(0).standard_normal((len(texts), 384)).astype(np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    return journal.Source([f"d{n}" for n in range(len(ends))], texts, vectors, ends, ends)


def reference_corpus(url: str, texts: bool = False, structural: dict[str, Any] | None = None) -> None:
    """Corpus `c` bound to the `parity` extractor (and `structural`), the reference corpus's mentions imported and its
    eight batches sealed: from the journal's texts and mention cache if `texts`, else from the text-free fixture."""
    with connect(url, "entity") as conn:
        if texts:
            header, cache = mentions.read_cache((Path(JOURNAL) / "mentions.jsonl").read_bytes())
            source = journal.journal(FIXTURE, Path(JOURNAL))
            mentions.load(conn, header, mentions.from_cache(source.texts, cache))
        else:
            recorded = json.loads((FIXTURE / "mentions.json").read_text(encoding="utf-8"))
            source = journal.fixture(FIXTURE)
            mentions.load(conn, recorded["cache"]["header"], mentions.from_fixture(recorded["chunks"]))
    bound(url, "parity", structural=structural)
    bind_parity(url)
    with connect(url, "ingestion") as conn:
        journal.load(conn, "c", source)


def document(url: str, name: str, texts: list[str], version: int = 1, corpus: str = "c") -> None:
    """Version `version` of document `name`, a chunk per text, ready for the next seal."""
    with connect(url, "ingestion") as conn:
        if version == 1:
            add(conn, name, [0] * len(texts), corpus=corpus, texts=texts)
        else:
            supersede(conn, name, [0] * len(texts), version, corpus=corpus, texts=texts)


def sealed(url: str, corpus: str = "c") -> None:
    """The corpus's pending changes sealed as its next batch, and a scheduler pass."""
    with connect(url, "ingestion") as conn:
        assert seal(conn, corpus) is not None
    with connect(url, "coordinator") as conn:
        scheduler.schedule(conn, corpus)


def settle(url: str, models: extract.Models = STUB, corpora: tuple[str, ...] = ("c",), build: bool = True) -> int:
    """A scheduler pass and one job at a time, extraction, resolution or, if `build`, the structural build, until
    nothing is claimable; the jobs run."""
    handlers = {extract.JOB: extract.handler(models, 16), resolve.JOB: resolve.resolve}
    builds = {structural.JOB: structural.build} if build else {}
    count = 0
    with (
        Worker(role_url(url, "entity"), "entity", handlers, validate=validate) as worker,
        Worker(role_url(url, "graph"), "graph", builds, validate=validate) as builder,
    ):
        while True:
            with connect(url, "coordinator") as conn:
                for corpus in corpora:
                    scheduler.schedule(conn, corpus)
            if not (worker.run_once() or builds and builder.run_once()):
                return count
            count += 1


Link = tuple[int, int, str]  # chunk, entity, link type


def links(url: str, corpus: str = "c") -> set[Link]:
    return set(rows(url, "SELECT chunk_id, entity_id, link_type FROM entity.links WHERE corpus_id = %s", corpus))


def replayed(url: str, corpus: str = "c") -> set[Link]:
    """The feed's net links, replayed in order: gapless, and never a link added twice without a `remove` between."""
    feed = rows(url, "SELECT change_seq, op, chunk_id, entity_id, link_type FROM entity.link_changes WHERE corpus_id"
                " = %s ORDER BY change_seq", corpus)  # fmt: skip
    assert [seq for seq, *_ in feed] == list(range(1, len(feed) + 1))
    net: set[Link] = set()
    for _, op, chunk, entity, link_type in feed:
        link = (chunk, entity, link_type)
        assert (link in net) == (op == "remove"), (op, link)
        if op == "remove":
            net.remove(link)
        else:
            net.add(link)
    return net


def projection(url: str, corpus: str = "c", longest: int = 6) -> set[Link]:
    """The oracle (03 §7.3, PL-25): each current chunk's mention keys, and the registry's projectable forms projected
    onto the current chunks, a link to every entity of a form."""
    forms: dict[str, list[int]] = {}
    for form, entity in rows(url, "SELECT form_words, entity_id FROM entity_api.forms_v1 WHERE corpus_id = %s", corpus):
        forms.setdefault(form, []).append(entity)
    keys = dict(rows(url, "SELECT canonical_key, entity_id FROM entity.entities WHERE corpus_id = %s", corpus))
    expected: set[Link] = set()
    for chunk, text, spans in rows(url, CURRENT, corpus):
        found = (resolve.key(s["surface"], s["label"]) for s in spans or [])
        expected |= {(chunk, keys[key], "mention") for key in found if key}
        expected |= {
            (chunk, entity, "name") for form in word_grams(text, longest) & forms.keys() for entity in forms[form]
        }
    return expected


def feed(url: str, corpus: str = "c") -> list[tuple[Any, ...]]:
    """The feed by chunk text and canonical key, comparable across corpora."""
    query = """
    SELECT l.batch_seq, l.op, c.text, e.canonical_key, l.link_type FROM entity.link_changes l
    JOIN ingestion.chunks c USING (chunk_id) JOIN entity.entities e USING (entity_id)
    WHERE l.corpus_id = %s ORDER BY l.change_seq
    """
    return rows(url, query, corpus)
