"""Sealing (02 §7.3): a corpus's pending changes become its next batch, with the sealed event, in one transaction."""

import uuid
from collections.abc import Mapping
from typing import Any

import psycopg
from ig_common.worker import envelope
from psycopg import pq
from psycopg.rows import tuple_row
from psycopg.types.json import Jsonb

SEALED = "ingestion.batch.sealed.v1"
LOCK = "hashtext('ingestion.batches'), hashtext(%s)"  # the advisory lock key of a corpus's batches

# The documents with a ready version not sealed yet, locked in one order before the seal reads their versions, as every
# transaction that writes a version locks its document first (02 §7.2): a finish that supersedes one of those versions
# commits before the seal reads it, or waits for the seal.
PENDING = """
SELECT d.document_id FROM ingestion.documents d
WHERE d.corpus_id = %s AND EXISTS (
    SELECT FROM ingestion.document_versions v
    WHERE v.document_id = d.document_id AND v.state = 'ready' AND v.sealed_batch_seq IS NULL)
ORDER BY d.document_id FOR UPDATE
"""

# Ready versions not sealed yet, of the documents locked, in registration order, with their chunk counts, their
# ordinals and running totals; a seal adds the first one, then the next ones while the total stays within its cap. A
# version is never split. A version of a deleted document (its current version is `deleted`), or one older than a
# sealed version of its document, is never added (02 §7.3).
ADDED = """
SELECT document_id, document_version, chunks, n, total FROM (
    SELECT v.document_id, v.document_version, v.registered_seq, count(c.chunk_id) AS chunks,
           sum(count(c.chunk_id)) OVER w AS total, row_number() OVER w AS n
    FROM ingestion.document_versions v
    JOIN ingestion.documents d USING (document_id)
    JOIN ingestion.document_versions cur
        ON (cur.document_id, cur.document_version) = (d.document_id, d.current_version)
    LEFT JOIN ingestion.chunks c ON (c.corpus_id, c.document_id, c.document_version, c.chunking_profile)
                                  = (d.corpus_id, v.document_id, v.document_version, v.chunking_profile)
    WHERE d.corpus_id = %(corpus)s AND d.document_id = ANY(%(locked)s::uuid[]) AND cur.state <> 'deleted'
      AND v.state = 'ready' AND v.sealed_batch_seq IS NULL
      AND NOT EXISTS (SELECT FROM ingestion.document_versions s WHERE s.document_id = v.document_id
                      AND s.document_version > v.document_version AND s.sealed_batch_seq IS NOT NULL)
    GROUP BY v.document_id, v.document_version, v.registered_seq
    WINDOW w AS (ORDER BY v.registered_seq)
) pending
ORDER BY registered_seq
"""

# Versions whose sealed chunks leave the corpus with this batch: each one that is deleted or older than a deleted
# version of its document, also when the document has a newer version since (PL-46), and each older one of a document
# whose newer version this batch adds, so that a supersession is sealed whole.
RETIRED = """
SELECT v.document_id, v.document_version, count(c.chunk_id) AS chunks
FROM ingestion.document_versions v
JOIN ingestion.documents d USING (document_id)
JOIN ingestion.chunks c
    ON (c.corpus_id, c.document_id, c.document_version) = (d.corpus_id, v.document_id, v.document_version)
WHERE d.corpus_id = %(corpus)s AND c.batch_seq IS NOT NULL AND c.retired_batch_seq IS NULL
  AND (EXISTS (SELECT FROM ingestion.document_versions x WHERE x.document_id = v.document_id
               AND x.document_version >= v.document_version AND x.state = 'deleted')
       OR EXISTS (SELECT FROM unnest(%(documents)s::uuid[], %(versions)s::integer[]) a(document_id, document_version)
                  WHERE a.document_id = v.document_id AND a.document_version > v.document_version))
GROUP BY v.document_id, v.document_version
"""

# The added versions are stamped sealed; their chunks get `batch_seq`, and `position` by (`registered_seq`, `ordinal`).
ADD = """
WITH versions AS (
    UPDATE ingestion.document_versions v SET sealed_batch_seq = %(seq)s
    FROM unnest(%(documents)s::uuid[], %(versions)s::integer[]) a(document_id, document_version)
    WHERE (v.document_id, v.document_version) = (a.document_id, a.document_version)
    RETURNING v.document_id, v.document_version, v.chunking_profile, v.registered_seq
), added AS (
    SELECT c.chunk_id, row_number() OVER (ORDER BY v.registered_seq, c.ordinal) - 1 AS position
    FROM versions v
    JOIN ingestion.chunks c ON (c.corpus_id, c.document_id, c.document_version, c.chunking_profile)
                             = (%(corpus)s, v.document_id, v.document_version, v.chunking_profile)
), stamped AS (
    UPDATE ingestion.chunks c SET batch_seq = %(seq)s
    FROM added WHERE (c.corpus_id, c.chunk_id) = (%(corpus)s, added.chunk_id)
)
INSERT INTO ingestion.batch_chunks (corpus_id, batch_seq, chunk_id, op, position)
SELECT %(corpus)s, %(seq)s, chunk_id, 'add', position FROM added
"""

RETIRE = """
WITH versions AS (
    UPDATE ingestion.document_versions v SET retired_batch_seq = %(seq)s
    FROM unnest(%(documents)s::uuid[], %(versions)s::integer[]) a(document_id, document_version)
    WHERE (v.document_id, v.document_version) = (a.document_id, a.document_version)
    RETURNING v.document_id, v.document_version
), retired AS (
    UPDATE ingestion.chunks c SET retired_batch_seq = %(seq)s
    FROM versions v
    WHERE (c.corpus_id, c.document_id, c.document_version) = (%(corpus)s, v.document_id, v.document_version)
    RETURNING c.chunk_id
)
INSERT INTO ingestion.batch_chunks (corpus_id, batch_seq, chunk_id, op)
SELECT %(corpus)s, %(seq)s, chunk_id, 'retire' FROM retired
"""

# [Proposed, PL-105] The load that registered the document has ended (02 §7.3): it has titles, each holds a document or
# why it has none, and none of their documents' current versions is still to be processed.
ENDED = """
SELECT EXISTS (SELECT FROM ingestion.submission_titles t WHERE t.submission_id = d.submission_id)
   AND NOT EXISTS (SELECT FROM ingestion.submission_titles t WHERE t.submission_id = d.submission_id
                   AND t.document_id IS NULL AND t.skipped IS NULL)
   AND NOT EXISTS (SELECT FROM ingestion.submission_titles t
                   JOIN ingestion.documents o ON o.document_id = t.document_id
                   JOIN ingestion.document_versions v
                       ON (v.document_id, v.document_version) = (o.document_id, o.current_version)
                   WHERE t.submission_id = d.submission_id AND v.state IN ('registered', 'processing'))
FROM ingestion.documents d WHERE d.document_id = %s
"""

PROFILES = """
SELECT DISTINCT chunking_profile, embedding_profile FROM ingestion.document_versions
WHERE (document_id, document_version) IN (SELECT * FROM unnest(%(documents)s::uuid[], %(versions)s::integer[]))
"""


def _versions(rows: list[tuple[Any, ...]]) -> dict[str, list[Any]]:
    """The arrays the queries unnest: the document ids and version numbers of `rows`."""
    return {"documents": [row[0] for row in rows], "versions": [row[1] for row in rows]}


def lock(conn: psycopg.Connection[Any], corpus_id: str) -> None:
    """The corpus's seal lock, in the caller's transaction: a document's finish takes it before the document's row."""
    conn.execute(f"SELECT pg_advisory_xact_lock({LOCK})", (corpus_id,))


def seal(
    conn: psycopg.Connection[Any],
    corpus_id: str,
    max_chunks: int | None = None,
    cause: str | None = None,
    full: bool = False,
    caused_by: str | None = None,
) -> tuple[str, int] | None:
    """Seals the pending changes of a corpus as its next batch, in the caller's transaction on a connection of role
    `ingestion`; (`batch_id`, `batch_seq`), or None when nothing is pending, or, if `full`, when the pending added
    chunks do not reach `max_chunks`. `max_chunks` is `seal.max_chunks`; `cause` is the correlation id of the request
    or job that seals, and a new one without it, and `caused_by` the job whose finish seals, if one does (10 §2).

    Its locks come in one order: this corpus's seal lock (`LOCK`), the documents it reads, their rows, then the append
    lock of publish_event (09 §5). So the caller's transaction holds no lock yet but rows of the caller's own records
    (the ingestion API records the seal's Idempotency-Key with it, 10 §9), or its first lock was the seal lock (the
    journal import registers a batch and seals it in one transaction, 02 §7.6); one holding the append lock would
    deadlock with a concurrent seal."""
    if conn.info.transaction_status != pq.TransactionStatus.INTRANS:  # without one, each statement commits alone
        raise psycopg.ProgrammingError("seal runs in its caller's transaction")
    cur = conn.cursor(row_factory=tuple_row)  # whatever rows the caller's connection makes
    # one seal of a corpus at a time: `batch_seq` gapless from 1 (10 §2), and no version in two batches
    lock(conn, corpus_id)
    locked = [document for (document,) in cur.execute(PENDING, (corpus_id,))]
    pending = cur.execute(ADDED, {"corpus": corpus_id, "locked": locked}).fetchall()
    if full and (max_chunks is None or not pending or pending[-1][4] < max_chunks):
        return None
    added = [row[:3] for row in pending if row[3] == 1 or max_chunks is None or row[4] <= max_chunks]
    retired = cur.execute(RETIRED, {"corpus": corpus_id, **_versions(added)}).fetchall()
    if not added and not retired:
        return None
    [(chunking, embedding)] = cur.execute(PROFILES, _versions(added + retired)).fetchall()  # fixed (09 §8)
    query = "SELECT coalesce(max(batch_seq), 0) + 1 FROM ingestion.batches WHERE corpus_id = %s"
    [(seq,)] = cur.execute(query, (corpus_id,)).fetchall()
    counts = {"chunks_added": sum(row[2] for row in added), "chunks_retired": sum(row[2] for row in retired)}
    counts["documents"] = len(added)
    [(batch_id,)] = cur.execute(
        "INSERT INTO ingestion.batches (corpus_id, batch_seq, state, sealed_at, chunks_added, chunks_retired,"
        " documents) VALUES (%(corpus)s, %(seq)s, 'sealed', now(), %(chunks_added)s, %(chunks_retired)s,"
        " %(documents)s) RETURNING batch_id::text",
        {"corpus": corpus_id, "seq": seq, **counts},
    ).fetchall()
    cur.execute(ADD, {"corpus": corpus_id, "seq": seq, **_versions(added)})
    cur.execute(RETIRE, {"corpus": corpus_id, "seq": seq, **_versions(retired)})
    cause = cause or str(uuid.uuid4())
    payload = {
        "batch_id": batch_id,
        "batch_seq": seq,
        **counts,
        "chunking_profile": chunking,
        "embedding_profile": embedding,
    }
    event = envelope(
        SEALED,
        f"batch:{seq}",
        payload,
        producer="ingestion",
        corpus_id=corpus_id,
        correlation_id=cause,
        causation_id=caused_by or cause,
    )
    cur.execute("SELECT pipeline.publish_event(%s)", (Jsonb(event),))
    return batch_id, seq


def settle(
    conn: psycopg.Connection[Any], corpus_id: str, document_id: str, max_chunks: int, job: Mapping[str, Any]
) -> None:
    """[Proposed, PL-105] Automatic sealing (02 §7.3), in the transaction that finishes a version of `document_id`,
    which took the corpus's seal lock (`lock`) before the document's row: a batch while the pending added chunks
    reach `max_chunks`, then the rest if the load that registered the document has ended. Its batches carry the
    correlation id of `job`, the document job that finished, so a load's documents seal the load's batches (02 §7.7),
    and name the job as their cause.

    In a document job's finish, a seal publishes its event before `complete_job` locks the job's row, the reverse of
    `fail_job`. A lease that expires during the finish can therefore deadlock with its reclaim; PostgreSQL aborts one
    of the two, and the job ends as it would have without the deadlock: finished, or reclaimed."""
    cause, caused_by = str(job["correlation_id"]), str(job["job_id"])
    [(ended,)] = conn.cursor(row_factory=tuple_row).execute(ENDED, (document_id,)).fetchall()
    while seal(conn, corpus_id, max_chunks, cause, full=not ended, caused_by=caused_by):  # ENDED reads no seal
        pass
