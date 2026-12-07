"""The navigation API (07 §6.1), on the read contracts of 10 §8 only, connected as role `navigation`.

`/ready` needs the database and the contract check of 07 §8 and §9: every view this release reads has the columns it
expects, and every function it calls exists. A gap keeps the process not ready, so that it fails the start-up check
rather than a request, and is logged with the names it lacks when it changes (PL-34).
"""

import logging

from fastapi import FastAPI
from ig_common import http

log = logging.getLogger("ig_navigation")
POOL_SIZE, POOL_WAIT = 8, 5.0  # connections, and seconds a request waits for one
# The views release v0 reads (07 §6.1: node, neighbours, subgraph, chunk, search and status) and their columns (10 §8).
READS = {
    "pipeline_api.corpora_v1": "corpus_id title status aliases created_at",
    "pipeline_api.profiles_v1": "profile_id kind name config created_at",
    "pipeline_api.corpus_profiles_v1": "corpus_id kind profile_id bound_at",
    "ingestion_api.documents_v1": "document_id corpus_id external_id title source_uri current_version state metadata",
    "ingestion_api.chunks_v1": "chunk_id corpus_id document_id document_version section_id ordinal char_start char_end"
    " text text_hash lang token_count batch_seq retired_batch_seq chunking_profile",
    "ingestion_api.sections_v1": "section_id corpus_id document_id document_version heading_path text",
    "ingestion_api.chunk_vectors_v1": "chunk_id corpus_id embedding_profile vector",
    "ingestion_api.batches_v1": "batch_id corpus_id batch_seq state sealed_at chunks_added chunks_retired",
    "entity_api.entities_v1": "entity_id corpus_id canonical_form label status redirect_to resolution_profile",
    "entity_api.forms_v1": "form_words entity_id corpus_id resolution_profile",
    "graph_api.concepts_v1": "concept_id corpus_id centroid member_count status redirect_to created_batch_seq"
    " updated_batch_seq",
    "graph_api.chunk_concepts_v1": "chunk_id concept_id corpus_id weight activation assigned_batch_seq",
    "graph_api.concept_related_v1": "concept_lo concept_hi corpus_id weight",
    "graph_api.entity_nodes_v1": "entity_id corpus_id mention_degree name_degree anchor_status name_status specificity",
    "graph_api.chunk_entities_v1": "chunk_id entity_id link_type corpus_id score",
    "graph_api.entity_comention_v1": "entity_lo entity_hi corpus_id",
    "graph_api.epochs_v1": "epoch corpus_id cause through_batch_seq growth_run structural_profile published_at counts"
    " thresholds",
}
CALLS = [
    "ingestion_api.lexical_search_v1(text, text, integer)",
    "ingestion_api.dense_search_v1(text, public.vector, integer)",
]
COLUMNS = """
SELECT v AS view, a.attname AS name FROM unnest(%s::text[]) v JOIN pg_attribute a ON a.attrelid = to_regclass(v)
WHERE a.attnum > 0 AND NOT a.attisdropped
"""


def missing(conn: http.Conn) -> list[str]:
    """What the read contracts lack of what this release reads: `<view>.<column>`, or a function's signature."""
    found = {(row["view"], row["name"]) for row in conn.execute(COLUMNS, (list(READS),))}
    gaps = [f"{view}.{name}" for view, names in READS.items() for name in names.split() if (view, name) not in found]
    calls = conn.execute("SELECT f FROM unnest(%s::text[]) f WHERE to_regprocedure(f) IS NULL", (CALLS,))
    return gaps + [row["f"] for row in calls]


def create(url: str) -> FastAPI:
    """The navigation API on the database at `url`, connected as role `navigation`."""
    pool = http.pool(url, POOL_SIZE, POOL_WAIT)
    logged: list[str] = []

    def ready() -> bool:
        with pool.connection(timeout=2) as conn:
            gaps = missing(conn)
        if gaps and gaps != logged:  # once while the gaps stay the same, not at every probe
            log.error("the read contracts lack what this release reads", extra={"missing": gaps})
        logged[:] = gaps
        return not gaps

    return http.create_app("InsightGraph Navigation", "1.0.0", ready=ready, metrics=lambda: "", pool=pool)
