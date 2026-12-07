"""The journal import (02 ING-13, criterion 1 of 02 §10): the reference corpus from the text-free fixture, and from the
prototype's journal where `IG_REFERENCE_JOURNAL` names a local copy of it."""

import dataclasses
import hashlib
import itertools
import json
import sys
import threading
from pathlib import Path

import numpy as np
import psycopg
import pytest
from ig_ingestion import journal
from ig_ingestion.sealing import SEALED
from ingestiontest import FIXTURE, JOURNAL, bind_parity
from pgtest import connect, needs_database, role_url
from pipelinetest import bind, logged_events, until

pytestmark = needs_database

CUMULATIVE = [382, 668, 1034, 1584, 2083, 2435, 2802, 3115]  # 02 §10 criterion 1


def stored(url: str) -> list[tuple[str, list[float], str, str]]:
    """The added chunks of corpus `c` in batch and position order, with their vectors and their document's
    `external_id` and title, as a consumer reads them."""
    query = (
        "SELECT c.text, v.vector::real[], d.external_id, d.title FROM ingestion_api.batch_chunks_v1 b"
        " JOIN ingestion_api.chunks_v1 c USING (corpus_id, chunk_id)"
        " JOIN ingestion_api.documents_v1 d USING (corpus_id, document_id)"
        " JOIN ingestion_api.chunk_vectors_v1 v USING (corpus_id, chunk_id)"
        " WHERE b.corpus_id = 'c' AND b.op = 'add' ORDER BY b.batch_seq, b.position"
    )
    with connect(url, "graph") as conn:
        return conn.execute(query).fetchall()


def state(url: str) -> list[tuple[str, int]]:
    """Row counts of every table the import writes, and of the sealed events."""
    tables = ("documents", "document_versions", "sections", "chunks", "chunk_vectors", "batches", "batch_chunks")
    with connect(url) as conn:
        counts = [(t, conn.execute(f"SELECT count(*) FROM ingestion.{t}").fetchall()[0][0]) for t in tables]
    return counts + [("events", sum(e["event_type"] == SEALED for e in logged_events(url)))]


def check(url: str, source: journal.Source) -> None:
    """Criterion 1 of 02 §10, and every stored hash the hash of what is stored (10 §2)."""
    with connect(url, "graph") as conn:
        batches = conn.execute(
            "SELECT chunks_added, chunks_retired FROM ingestion_api.batches_v1 WHERE corpus_id = 'c' ORDER BY batch_seq"
        ).fetchall()
        [(documents,)] = conn.execute(
            "SELECT count(*) FROM ingestion_api.documents_v1 WHERE corpus_id = 'c'"
        ).fetchall()
    assert documents == 40
    assert np.cumsum([added for added, _ in batches]).tolist() == CUMULATIVE
    assert [retired for _, retired in batches] == [0] * 8
    events = [e["payload"] for e in logged_events(url) if e["event_type"] == SEALED]
    assert [(e["batch_seq"], e["documents"]) for e in events] == [(seq, 5) for seq in range(1, 9)]
    texts, vectors, names, titles = zip(*stored(url), strict=True)
    assert list(texts) == source.texts
    spans = zip(source.names, itertools.pairwise([0, *source.document_ends]), strict=True)
    assert list(names) == list(titles) == [name for name, (start, end) in spans for _ in range(start, end)]
    assert np.array(vectors, dtype=np.float32).tobytes() == source.vectors.tobytes()  # bit for bit, in journal order
    with connect(url, "ingestion") as conn:
        chunks = conn.execute(
            "SELECT c.text, c.text_hash, substr(s.text, c.char_start + 1, c.char_end - c.char_start)"
            " FROM ingestion.chunks c JOIN ingestion.sections s USING (section_id)"
        ).fetchall()
        versions = conn.execute(
            "SELECT s.text, v.content_hash, v.byte_size, v.state FROM ingestion.document_versions v"
            " JOIN ingestion.sections s USING (document_id, document_version)"
        ).fetchall()
    assert all(digest == hashlib.sha256(text.encode()).hexdigest() for text, digest, _ in chunks)
    assert all(text == located for text, _, located in chunks)  # a chunk locates itself in its section
    assert len(versions) == 40
    for text, digest, size, version_state in versions:  # an imported version's content is its section's text
        assert (digest, size, version_state) == (hashlib.sha256(text.encode()).hexdigest(), len(text.encode()), "ready")


def test_the_fixture_import_yields_the_reference_corpus_and_a_second_run_changes_nothing(
    url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bind_parity(url)
    source = journal.fixture(FIXTURE)
    assert len(set(source.texts)) == len(source.texts) == 3115  # placeholders, one per journal row
    assert all(len(text.encode()) > len(text) for text in source.texts)  # characters and bytes differ
    with connect(url, "ingestion") as conn:
        assert journal.load(conn, "c", source) == list(range(1, 9))
    check(url, source)
    before = state(url)
    monkeypatch.setenv("IG_DATABASE_URL", role_url(url, "ingestion"))
    monkeypatch.delenv("IG_REFERENCE_JOURNAL", raising=False)  # the fixture's placeholders, then
    monkeypatch.setattr(sys, "argv", ["journal", "c", str(FIXTURE)])
    journal.main()  # the second run, as an operator starts it
    assert json.loads(capsys.readouterr().out) == {"corpus_id": "c", "text": "placeholders", "sealed": []}
    assert state(url) == before


@pytest.mark.skipif(not JOURNAL, reason="IG_REFERENCE_JOURNAL is not set")
def test_the_journal_import_keeps_the_journals_text_and_vectors(
    url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bind_parity(url)
    source = journal.journal(FIXTURE, Path(JOURNAL))
    monkeypatch.setenv("IG_DATABASE_URL", role_url(url, "ingestion"))
    monkeypatch.setattr(sys, "argv", ["journal", "c", str(FIXTURE)])
    journal.main()  # as an operator starts it, with IG_REFERENCE_JOURNAL set
    assert json.loads(capsys.readouterr().out) == {"corpus_id": "c", "text": "journal", "sealed": list(range(1, 9))}
    check(url, source)
    with (Path(JOURNAL) / "chunks.jsonl").open(encoding="utf-8") as lines:  # read here, not through the tool
        rows = [json.loads(line) for line in lines]
    expected = [(row["text"], row["article"], row["article"]) for row in rows]
    assert [(text, name, title) for text, _, name, title in stored(url)] == expected


def test_an_import_stopped_inside_a_batch_leaves_none_of_it_pending(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    bind_parity(url)
    source, seal, calls = journal.fixture(FIXTURE), journal.seal, []

    def stopping(conn: psycopg.Connection, corpus_id: str) -> tuple[str, int] | None:
        calls.append(corpus_id)
        if len(calls) == 3:  # the third batch is registered, and the process stops before its seal
            raise KeyboardInterrupt
        return seal(conn, corpus_id)

    monkeypatch.setattr(journal, "seal", stopping)
    with connect(url, "ingestion") as conn, pytest.raises(KeyboardInterrupt):
        journal.load(conn, "c", source)
    assert state(url)[0] == ("documents", 10)  # nothing of the third batch is left for another seal to cut
    monkeypatch.setattr(journal, "seal", seal)
    with connect(url, "ingestion") as conn:
        assert journal.load(conn, "c", source) == list(range(3, 9))
    check(url, source)


def test_two_imports_into_one_corpus_take_its_batches_in_turn(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    bind_parity(url)
    source, seal, pids, threads, errors = journal.fixture(FIXTURE), journal.seal, [], [], []
    renamed = dataclasses.replace(source, names=[f"other-{n:02d}" for n in range(1, 41)])

    def other_import() -> None:  # an import of other documents, started while the first batch is not committed
        with connect(url, "ingestion") as conn:
            pids.append(conn.info.backend_pid)
            try:
                journal.load(conn, "c", renamed)
            except ValueError as error:
                errors.append(str(error))

    def racing(conn: psycopg.Connection, corpus_id: str) -> tuple[str, int] | None:
        if not threads:  # the first batch is registered
            threads.append(threading.Thread(target=other_import))
            threads[0].start()
            waiting = "SELECT count(*) FROM pg_stat_activity WHERE pid = ANY(%s) AND wait_event_type = 'Lock'"
            with connect(url) as admin:  # until the other import waits for a lock, or has ended
                until(lambda: not threads[0].is_alive() or bool(admin.execute(waiting, (pids,)).fetchall()[0][0]), 60)
        return seal(conn, corpus_id)

    monkeypatch.setattr(journal, "seal", racing)
    with connect(url, "ingestion") as conn:
        assert journal.load(conn, "c", source) == list(range(1, 9))
    threads[0].join(timeout=60)
    assert errors == ["corpus c holds other documents"]  # checked once the first batch was committed
    check(url, source)


def test_an_import_never_commits_a_batch_other_than_the_journals(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    bind_parity(url)
    source, seal = journal.fixture(FIXTURE), journal.seal
    monkeypatch.setattr(journal, "seal", lambda conn, corpus_id: seal(conn, corpus_id, max_chunks=100))
    with connect(url, "ingestion") as conn, pytest.raises(ValueError, match=r"batches of \[94\] chunks"):
        journal.load(conn, "c", source)  # a seal that cuts the first batch after its first document
    assert [count for _, count in state(url)] == [0] * 8  # rolled back with the batch's documents
    monkeypatch.setattr(journal, "seal", seal)
    first = dataclasses.replace(source, batch_ends=source.document_ends[:1])
    with connect(url, "ingestion") as conn:
        assert journal.load(conn, "c", first) == [1]  # an import that sealed the first document alone
        with pytest.raises(ValueError, match=r"batches of \[94\] chunks"):
            journal.load(conn, "c", source)  # is not built on


def test_an_import_refuses_a_corpus_without_the_parity_profiles_or_with_other_documents(url: str) -> None:
    source = journal.fixture(FIXTURE)
    with connect(url, "ingestion") as conn, pytest.raises(ValueError, match="PUT /v1/corpora/c"):
        journal.load(conn, "c", source)  # corpus c binds no chunking or embedding profile
    bind_parity(url)
    with connect(url, "ingestion") as conn:
        conn.execute(
            "INSERT INTO ingestion.documents (corpus_id, external_id, title, current_version)"
            " VALUES ('c', 'another', 't', 1)"
        )
        with pytest.raises(ValueError, match="holds other documents"):
            journal.load(conn, "c", source)
        with pytest.raises(ValueError, match="3 dimensions, the parity profile 384"):  # the writer checks the length
            journal.load(conn, "c", dataclasses.replace(source, vectors=source.vectors[:, :3]))
    assert state(url)[1:] == [(t, 0) for t, _ in state(url)[1:]]  # nothing written but that one document


def test_an_import_binds_the_profile_set_it_is_given(url: str) -> None:
    whole = {"type": "recursive_char", "chunk_size": 64, "chunk_overlap": 0, "separators": ["\n\n", "\n", " ", ""]}
    wide = journal.PARITY[1]["config"] | {"route": "embedding_wide", "dimensions": 8, "centring": "none"}
    profile_set = [
        {"kind": "chunking", "name": "whole", "config": whole},
        {"kind": "embedding", "name": "wide", "config": wide},
    ]
    vectors = np.linspace(-1, 1, 24, dtype=np.float32).reshape(3, 8)
    source = journal.Source(["d1", "d2", "d3"], ["alpha", "beta", "gamma"], vectors, [1, 2, 3], [2, 3])
    ids = {}
    for profile in profile_set:
        ids |= bind(url, "c", profile["name"], **{profile["kind"]: profile["config"]})
    with connect(url, "ingestion") as conn:
        with pytest.raises(ValueError, match="8 dimensions, the parity profile 384"):
            journal.load(conn, "c", source)  # without a set, the parity profiles
        with pytest.raises(ValueError, match="3 dimensions, the wide profile 8"):
            journal.load(conn, "c", dataclasses.replace(source, vectors=vectors[:, :3]), profile_set)
        assert journal.load(conn, "c", source, profile_set) == [1, 2]
        assert journal.load(conn, "c", source, profile_set) == []
        chunks = conn.execute(
            "SELECT c.text, c.chunking_profile, v.embedding_profile, v.vector::real[] FROM ingestion.chunks c"
            " JOIN ingestion.chunk_vectors v USING (corpus_id, chunk_id) ORDER BY c.chunk_id"
        ).fetchall()
    assert [(text, chunking, embedding) for text, chunking, embedding, _ in chunks] == [
        (text, ids["chunking"], ids["embedding"]) for text in source.texts
    ]
    assert np.array([v for *_, v in chunks], dtype=np.float32).tobytes() == vectors.tobytes()


def test_a_journal_whose_files_differ_from_the_fixtures_checksums_is_refused(tmp_path: Path) -> None:
    for name in ("chunks.jsonl", "embeddings.mmap"):
        (tmp_path / name).write_bytes(b"another journal")
    with pytest.raises(ValueError, match="SHA-256 differs"):
        journal.journal(FIXTURE, tmp_path)


def test_a_journal_gives_its_texts_and_titles_once_its_files_match_the_checksums(tmp_path: Path) -> None:
    vectors = np.arange(12, dtype=np.float32).reshape(3, 4)
    rows = [{"text": text, "article": title} for text, title in (("a0", "A"), ("a1", "A"), ("b0", "B"))]
    (tmp_path / "chunks.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    vectors.tofile(tmp_path / "embeddings.mmap")
    np.save(tmp_path / "vectors.npy", vectors)
    files = ("chunks.jsonl", "embeddings.mmap")
    checksums = {name: hashlib.sha256((tmp_path / name).read_bytes()).hexdigest() for name in files}
    recorded = {"journal_sha256": checksums, "document_ends": [2, 3], "batch_ends": [3]}
    (tmp_path / "fixture.json").write_text(json.dumps(recorded), encoding="utf-8")
    source = journal.journal(tmp_path, tmp_path)
    assert (source.names, source.texts) == (["A", "B"], ["a0", "a1", "b0"])
    assert source.vectors.tobytes() == vectors.tobytes()
