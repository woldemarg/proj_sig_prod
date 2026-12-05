"""The ingestion store on a migrated database (02 §5, §6.4, §7.3): sealing, and the two search functions.

Documents, versions, sections and chunks are written here as `ingestion` writes them; each chunk gets a unit vector
on one axis under the profile `EMBEDDING`.
"""

import hashlib
import threading
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psycopg
import pytest
from ig_ingestion import sealing
from ig_ingestion.sealing import SEALED
from pgtest import connect, needs_database
from pipelinetest import logged_events
from psycopg import errors
from psycopg.rows import dict_row
from test_ingestion_api import held

pytestmark = needs_database

CHUNKING = "chunking:p@000000000000"
EMBEDDING = "embedding:p@" + hashlib.sha256(b"{}").hexdigest()[:12]
OTHER = "embedding:q@000000000000"
VECTOR = "INSERT INTO ingestion.chunk_vectors (corpus_id, chunk_id, embedding_profile, vector) VALUES (%s, %s, %s, %s)"


def unit(axis: int, scale: float = 1.0) -> str:
    return str([scale if i == axis else 0.0 for i in range(4)])


def add(
    conn: psycopg.Connection,
    external_id: str,
    axes: Sequence[int],
    version: int = 1,
    state: str = "ready",
    corpus: str = "c",
) -> list[int]:
    """Version `version` of document `external_id`, its current one, in `state`, with a chunk per axis; their ids by
    ordinal. The ids descend with the ordinal, so an order by id is not the order of `position`."""
    [(document,)] = conn.execute(
        "INSERT INTO ingestion.documents (corpus_id, external_id, title, state, current_version)"
        " VALUES (%s, %s, 't', %s, %s) ON CONFLICT (corpus_id, external_id)"
        " DO UPDATE SET state = excluded.state, current_version = excluded.current_version RETURNING document_id",
        (corpus, external_id, state, version),
    ).fetchall()
    digest = hashlib.sha256(f"{external_id}/{version}".encode()).hexdigest()
    conn.execute(
        "INSERT INTO ingestion.document_versions (document_id, document_version, content_hash, state, chunking_profile,"
        " embedding_profile) VALUES (%s, %s, %s, %s, %s, %s)",
        (document, version, digest, state, CHUNKING, EMBEDDING),
    )
    [(section,)] = conn.execute(
        "INSERT INTO ingestion.sections (document_id, document_version, chunking_profile, section_ordinal, text,"
        " token_count, char_start, char_end) VALUES (%s, %s, %s, 0, 'section', 1, 0, 7) RETURNING section_id",
        (document, version, CHUNKING),
    ).fetchall()
    chunks = []
    for ordinal, axis in reversed(list(enumerate(axes))):
        [(chunk,)] = conn.execute(
            "INSERT INTO ingestion.chunks (corpus_id, document_id, document_version, chunking_profile, ordinal,"
            " section_id, text, token_count, char_start, char_end) VALUES (%s, %s, %s, %s, %s, %s, %s, 1, 0, 1)"
            " RETURNING chunk_id",
            (corpus, document, version, CHUNKING, ordinal, section, f"{external_id}/{version}/{ordinal}/é"),
        ).fetchall()
        conn.execute(VECTOR, (corpus, chunk, EMBEDDING, unit(axis)))
        chunks.append(chunk)
    return chunks[::-1]


def supersede(conn: psycopg.Connection, external_id: str, axes: Sequence[int], version: int) -> list[int]:
    """The version before `version` superseded, then `version` ready, as the worker does it (02 §7.2)."""
    conn.execute(
        "UPDATE ingestion.document_versions SET state = 'superseded' WHERE document_version = %s AND document_id ="
        " (SELECT document_id FROM ingestion.documents WHERE external_id = %s)",
        (version - 1, external_id),
    )
    return add(conn, external_id, axes, version)


def seal(conn: psycopg.Connection, corpus: str, max_chunks: int | None = None) -> tuple[str, int] | None:
    """A seal in a transaction of its own, as a request to seal makes one."""
    with conn.transaction():
        return sealing.seal(conn, corpus, max_chunks)


def batch(conn: psycopg.Connection, seq: int) -> tuple[dict[str, Any], list[tuple[int, str, int | None]]]:
    """Batch `seq` of corpus `c` as `batches_v1` shows it, and its rows of `batch_chunks_v1` in position order."""
    with conn.cursor(row_factory=dict_row) as cur:
        [row] = cur.execute("SELECT * FROM ingestion_api.batches_v1 WHERE corpus_id = 'c' AND batch_seq = %s", (seq,))
    members = conn.execute(
        "SELECT chunk_id, op, position FROM ingestion_api.batch_chunks_v1 WHERE corpus_id = 'c' AND batch_seq = %s"
        " ORDER BY op, position, chunk_id",
        (seq,),
    ).fetchall()
    return row, members


def test_a_seal_adds_the_ready_versions_in_registration_order_and_publishes_its_event(url: str) -> None:
    with connect(url, "ingestion") as conn:
        first, second = add(conn, "a", [0, 1]), add(conn, "b", [2, 3, 0])
        add(conn, "c", [1], state="processing")
        sealed = seal(conn, "c")
        assert sealed is not None
        batch_id, seq = sealed
        row, members = batch(conn, 1)
        assert (
            seq == 1 and str(row["batch_id"]) == batch_id and row["state"] == "sealed" and row["sealed_at"] is not None
        )
        assert (row["chunks_added"], row["chunks_retired"]) == (5, 0)
        assert members == [(chunk, "add", position) for position, chunk in enumerate(first + second)]
        stamped = conn.execute("SELECT chunk_id FROM ingestion_api.chunks_v1 WHERE batch_seq = 1 ORDER BY chunk_id")
        assert [chunk for (chunk,) in stamped] == sorted(first + second)
        assert seal(conn, "c") is None  # the processing version waits for its readiness
        hashes = conn.execute("SELECT text, text_hash FROM ingestion_api.chunks_v1").fetchall()
        assert hashes and all(digest == hashlib.sha256(text.encode()).hexdigest() for text, digest in hashes)
    [event] = [e for e in logged_events(url) if e["event_type"] == SEALED]
    assert (event["producer"], event["corpus_id"], event["subject"]) == ("ingestion", "c", "batch:1")
    assert event["payload"] == {
        "batch_id": batch_id,
        "batch_seq": 1,
        "chunks_added": 5,
        "chunks_retired": 0,
        "documents": 2,
        "chunking_profile": CHUNKING,
        "embedding_profile": EMBEDDING,
    }


def test_a_seal_cuts_at_max_chunks_on_a_document_boundary(url: str) -> None:
    with connect(url, "ingestion") as conn:
        a, b, c, d = add(conn, "a", [0, 1]), add(conn, "b", [2]), add(conn, "c", [1, 2]), add(conn, "d", [0] * 5)
        e = add(conn, "e", [3])
        assert [seal(conn, "c", max_chunks=3) is not None for _ in range(5)] == [True] * 4 + [False]
        # c and d would make seven, and e would fit beside c but comes after d: the cut is a prefix of the
        # registration order; d alone is above the cap
        for seq, chunks in enumerate((a + b, c, d, e), start=1):
            row, members = batch(conn, seq)
            assert members == [(chunk, "add", position) for position, chunk in enumerate(chunks)]
            assert row["chunks_added"] == len(chunks)
    assert [e["payload"]["documents"] for e in logged_events(url) if e["event_type"] == SEALED] == [2, 1, 1, 1]


def test_a_supersession_is_sealed_whole_and_waits_for_the_new_version(url: str) -> None:
    with connect(url, "ingestion") as conn:
        old = add(conn, "a", [0, 1])
        assert seal(conn, "c") is not None
        other = add(conn, "b", [1, 2, 3])  # registered before the new version: the cap leaves that one for later
        new = supersede(conn, "a", [2], version=2)
        assert seal(conn, "c", max_chunks=3) is not None
        assert batch(conn, 2)[1] == [(chunk, "add", position) for position, chunk in enumerate(other)]
        assert seal(conn, "c", max_chunks=3) is not None
        row, members = batch(conn, 3)
        assert members == [(new[0], "add", 0)] + [(chunk, "retire", None) for chunk in sorted(old)]
        assert (row["chunks_added"], row["chunks_retired"]) == (1, 2)
        retired = conn.execute("SELECT retired_batch_seq FROM ingestion_api.chunks_v1 WHERE chunk_id = ANY(%s)", (old,))
        assert [seq for (seq,) in retired] == [3, 3]
        versions = conn.execute(
            "SELECT document_version, sealed_batch_seq, retired_batch_seq FROM ingestion.document_versions"
            " JOIN ingestion.documents USING (document_id) WHERE external_id = 'a' ORDER BY document_version"
        ).fetchall()
        assert versions == [(1, 1, 3), (2, 3, None)]
        assert seal(conn, "c") is None


def test_a_seal_waits_for_a_document_being_written_and_reads_its_versions_again(url: str) -> None:
    # a finish holds the document while it supersedes the ready version and makes the next one ready (02 §7.2): a seal
    # that took the old version before that commits would publish chunks that are no longer current
    with connect(url, "ingestion") as conn:
        add(conn, "a", [0, 1])
    finish = [
        "SELECT FROM ingestion.documents FOR UPDATE",
        "UPDATE ingestion.document_versions SET state = 'superseded'",
        "INSERT INTO ingestion.document_versions (document_id, document_version, content_hash, state, chunking_profile,"
        " embedding_profile) SELECT document_id, 2, repeat('0', 64), 'ready', chunking_profile, embedding_profile"
        " FROM ingestion.document_versions",
        "UPDATE ingestion.documents SET current_version = 2",
    ]

    def sealing() -> tuple[str, int] | None:
        with connect(url, "ingestion") as conn:
            return seal(conn, "c")

    [sealed] = held(url, finish, sealing)
    assert sealed is not None and sealed[1] == 1
    with connect(url) as admin:
        versions = "SELECT document_version, sealed_batch_seq FROM ingestion.document_versions ORDER BY 1"
        assert admin.execute(versions).fetchall() == [(1, None), (2, 1)]
        assert admin.execute("SELECT count(*) FROM ingestion.batch_chunks").fetchone() == (0,)


def test_a_deleted_document_retires_its_sealed_chunks_and_nothing_else(url: str) -> None:
    with connect(url, "ingestion") as conn:
        old = add(conn, "a", [0, 1])
        assert seal(conn, "c") is not None
        supersede(conn, "a", [2], version=2)  # never sealed: deleted first
        conn.execute("UPDATE ingestion.documents SET state = 'deleted' WHERE external_id = 'a'")
        conn.execute("UPDATE ingestion.document_versions SET state = 'deleted' WHERE document_version = 2")
        assert seal(conn, "c") is not None
        row, members = batch(conn, 2)
        assert members == [(chunk, "retire", None) for chunk in sorted(old)]
        assert (row["chunks_added"], row["chunks_retired"]) == (0, 2)
        assert seal(conn, "c") is None
    assert [e["payload"]["documents"] for e in logged_events(url) if e["event_type"] == SEALED] == [1, 0]


def test_a_document_deleted_before_its_first_seal_is_never_added(url: str) -> None:
    with connect(url, "ingestion") as conn:
        add(conn, "a", [0, 1])
        conn.execute("UPDATE ingestion.documents SET state = 'deleted' WHERE external_id = 'a'")  # 02 §7.4
        assert seal(conn, "c") is None  # its ready version is never published, so never retired either


def test_an_older_version_is_never_ready_beside_a_newer_one(url: str) -> None:
    # the worker supersedes a version that is no longer current unprocessed (02 §7.2), and migration 0014 refuses a
    # second ready version, so the seal's rule against an older version after a newer one guards a state never reached
    with connect(url, "ingestion") as conn:
        add(conn, "a", [0], state="processing")
        add(conn, "a", [1], version=2)
        assert seal(conn, "c") is not None
        with pytest.raises(errors.UniqueViolation):
            conn.execute("UPDATE ingestion.document_versions SET state = 'ready' WHERE document_version = 1")


def test_batch_seq_is_gapless_from_1_under_concurrent_sealing(url: str) -> None:
    writers = 8
    start = threading.Barrier(writers, timeout=60)

    def write_and_seal(n: int) -> int:
        with connect(url, "ingestion") as conn:
            add(conn, f"d{n}", [n % 4, (n + 1) % 4])
            start.wait()
            sealed = seal(conn, "c", max_chunks=2)  # one document a batch: eight seals race for the next
        assert sealed is not None
        return sealed[1]

    with ThreadPoolExecutor(writers) as pool:
        seqs = sorted(pool.map(write_and_seal, range(writers)))
    assert seqs == list(range(1, writers + 1))
    with connect(url, "graph") as conn:
        added = conn.execute("SELECT count(*), count(DISTINCT chunk_id) FROM ingestion_api.batch_chunks_v1").fetchone()
        assert added == (2 * writers, 2 * writers)
    events = [
        (e["payload"]["batch_seq"], e["payload"]["documents"]) for e in logged_events(url) if e["event_type"] == SEALED
    ]
    assert events == [(seq, 1) for seq in seqs]


def test_dense_search_returns_the_nearest_current_chunks_of_the_bound_embedding_profile(url: str) -> None:
    with connect(url, "coordinator") as conn:
        assert conn.execute("SELECT pipeline.register_profile('embedding', 'p', '{}')").fetchone() == (EMBEDDING,)
        conn.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('d', 'another')")
        bind = "INSERT INTO pipeline.corpus_profiles (corpus_id, kind, profile_id) VALUES (%s, 'embedding', %s)"
        for corpus in ("c", "d"):
            conn.execute(bind, (corpus, EMBEDDING))
    with connect(url, "ingestion") as conn:
        near, far = add(conn, "a", [0, 1])
        [retired] = add(conn, "b", [0])
        [unbound] = add(conn, "e", [2])
        conn.execute(VECTOR, ("c", unbound, OTHER, unit(0)))
        add(conn, "a", [0], corpus="d")
        conn.execute("UPDATE ingestion.chunks SET batch_seq = 1")
        conn.execute("UPDATE ingestion.chunks SET retired_batch_seq = 2 WHERE chunk_id = %s", (retired,))
        add(conn, "f", [0])  # ready, not sealed yet: not current
    query = "[1.0, 0.5, 0.0, 0.0]"
    with connect(url, "navigation") as conn, conn.cursor() as cur:
        found = cur.execute("SELECT * FROM ingestion_api.dense_search_v1('c', %s, 2)", (query,)).fetchall()
        assert [column.name for column in cur.description or ()] == ["chunk_id", "cosine"]
    assert found == [(near, pytest.approx(1 / 1.25**0.5)), (far, pytest.approx(0.5 / 1.25**0.5))]


def test_a_seal_refuses_to_run_outside_a_transaction(url: str) -> None:
    with connect(url, "ingestion") as conn, pytest.raises(psycopg.ProgrammingError):
        sealing.seal(conn, "c")  # each statement would commit alone, and the seal lock with it


def test_lexical_search_is_not_available_before_stage_4(url: str) -> None:
    with connect(url, "entity") as conn, pytest.raises(errors.FeatureNotSupported):
        conn.execute("SELECT * FROM ingestion_api.lexical_search_v1('c', 'word', 5)")
