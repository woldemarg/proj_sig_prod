"""The ingestion store on a migrated database (02 §5, §6.4, §7.3): sealing, and the two search functions.

Documents, versions, sections and chunks are written here as `ingestion` writes them; each chunk gets a unit vector
on one axis under the profile `EMBEDDING`.
"""

import hashlib
import math
import random
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psycopg
import pytest
from ig_ingestion import sealing
from ig_ingestion.sealing import SEALED
from ingestiontest import CHUNKING, EMBEDDING, OTHER, VECTOR, add, seal, supersede, unit
from pgtest import connect, held, needs_database, rows
from pipelinetest import bind, logged_events
from psycopg import errors
from psycopg.rows import dict_row

pytestmark = needs_database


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
        supersede(conn, "a", [2], version=2)  # never sealed: deleted first, the document with it (IM-36)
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
        add(conn, "a", [2], version=2, state="deleted")  # its current version deleted: the document (02 §7.4)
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
        conn.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('d', 'another')")
    for corpus in ("c", "d"):
        assert bind(url, corpus, "p", embedding={}) == {"embedding": EMBEDDING}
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


def test_a_dense_search_for_several_vectors_gives_each_the_rows_of_a_search_for_it_alone(url: str) -> None:
    assert bind(url, "c", "p", embedding={}) == {"embedding": EMBEDDING}
    with connect(url, "ingestion") as conn:
        current = add(conn, "a", [0, 1, 2, 3, 0, 1])  # two pairs of one vector each: ties, which the id breaks
        [retired] = add(conn, "b", [0])
        [unbound] = add(conn, "e", [2])
        conn.execute(VECTOR, ("c", unbound, OTHER, unit(0)))
        conn.execute("UPDATE ingestion.chunks SET batch_seq = 1")
        conn.execute("UPDATE ingestion.chunks SET retired_batch_seq = 2 WHERE chunk_id = %s", (retired,))
        add(conn, "f", [0])  # ready, not sealed yet: not current
    queries = ["[1.0, 0.5, 0.0, 0.0]", "[0.0, 0.2, 0.9, 0.1]", "[1.0, 0.5, 0.0, 0.0]", "[0.3, 0.3, 0.3, 0.3]"]
    several = (
        "SELECT * FROM ingestion_api.dense_searches_v1('c', %s::vector[], %s) ORDER BY ordinal, cosine DESC, chunk_id"
    )
    with connect(url, "navigation") as conn, conn.cursor() as cur:
        for k in (1, 3, 100):
            alone = [
                cur.execute("SELECT * FROM ingestion_api.dense_search_v1('c', %s, %s)", (one, k)).fetchall()
                for one in queries
            ]
            found = cur.execute(several, (queries, k)).fetchall()
            assert [column.name for column in cur.description or ()] == ["ordinal", "chunk_id", "cosine"]
            assert found == [(place, *row) for place, rows in enumerate(alone, 1) for row in rows], k  # to the last bit
        assert {chunk for chunk, _ in alone[0]} == {*current, unbound}  # at 100 every current chunk of the profile
        assert cur.execute(several, ([], 3)).fetchall() == []
        gapped = cur.execute(several, ([queries[0], None, queries[1]], 3)).fetchall()  # a null among them finds nothing
        assert gapped == [(place, *row) for place, rows in ((1, alone[0][:3]), (3, alone[1][:3])) for row in rows]
        with pytest.raises(errors.DataException):  # of another length than the stored ones, as for one vector
            cur.execute(several, (["[1.0, 0.5]"], 3))


def test_a_seal_refuses_to_run_outside_a_transaction(url: str) -> None:
    with connect(url, "ingestion") as conn, pytest.raises(psycopg.ProgrammingError):
        sealing.seal(conn, "c")  # each statement would commit alone, and the seal lock with it


def bm25(texts: list[str], query: str) -> list[float]:
    """The evaluation kit's BM25 (k1 1.5, b 0.75, its non-negative IDF, a query word counted as often as it occurs) on
    texts of lower-case words, whose word tokens are the configuration `simple`'s lexemes."""
    docs = [Counter(text.split()) for text in texts]
    lengths = [sum(doc.values()) for doc in docs]
    avgdl, df = sum(lengths) / len(docs), Counter(word for doc in docs for word in doc)
    scores = [0.0] * len(docs)
    for word in query.split():
        if word in df:
            idf = math.log(1.0 + (len(docs) - df[word] + 0.5) / (df[word] + 0.5))
            for i, doc in enumerate(docs):
                f = doc[word]
                scores[i] += idf * f * 2.5 / (f + 1.5 * (0.25 + 0.75 * lengths[i] / avgdl))
    return scores


def test_lexical_search_ranks_the_current_chunks_of_its_corpus_by_bm25(url: str) -> None:
    words = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta"]
    pick = random.Random(7)
    texts = [" ".join(pick.choices(words, k=pick.randint(1, 12))) for _ in range(40)]
    with connect(url, "ingestion") as conn:
        current = add(conn, "a", [0] * 30, texts=texts[:30])
        retired = add(conn, "b", [0] * 10, texts=texts[30:])
        add(conn, "a", [0] * 5, corpus="d", texts=["alpha"] * 5)  # another corpus: its chunks count nowhere here
        conn.execute("UPDATE ingestion.chunks SET batch_seq = 1")
        conn.execute("UPDATE ingestion.chunks SET retired_batch_seq = 2 WHERE chunk_id = ANY(%s)", (retired,))
        add(conn, "e", [0], texts=["alpha alpha beta"])  # ready, not sealed yet: not current
    query = "alpha beta alpha omega"  # a repeated word counts twice; an unknown one adds nothing
    expected = sorted(
        ((chunk, score) for chunk, score in zip(current, bm25(texts[:30], query), strict=True) if score > 0),
        key=lambda found: (-found[1], found[0]),
    )
    notices: list[str] = []
    with connect(url, "navigation") as conn, conn.cursor() as cur:
        conn.add_notice_handler(lambda notice: notices.append(notice.message_primary or ""))
        found = cur.execute("SELECT * FROM ingestion_api.lexical_search_v1('c', %s, 100)", (query,)).fetchall()
        assert [column.name for column in cur.description or ()] == ["chunk_id", "score"]
        folded = cur.execute("SELECT * FROM ingestion_api.lexical_search_v1('c', 'Alpha BETA alpha', 3)").fetchall()
        assert cur.execute("SELECT * FROM ingestion_api.lexical_search_v1('c', ' ?! ', 5)").fetchall() == []
        assert cur.execute("SELECT * FROM ingestion_api.lexical_search_v1('c', 'omega', 5)").fetchall() == []
    assert notices == []  # a question without a word is no query: no scan, no notice of an empty one
    assert [chunk for chunk, _ in found] == [chunk for chunk, _ in expected]  # neither the retired nor the unsealed
    assert [score for _, score in found] == [pytest.approx(score, rel=1e-12) for _, score in expected]
    assert all(a[1] >= b[1] for a, b in zip(found, found[1:], strict=False))
    assert folded == found[:3]  # the configuration folds case


@pytest.mark.parametrize(
    ("call", "asked"),
    [("lexical_search_v1('c', 'alpha', 5)", "'''alpha'''"), ("lexical_match_v1('c', ARRAY['alp'])", "'''alp'':*'")],
)
def test_a_lexical_function_is_planned_for_its_words_and_takes_the_index_for_a_rare_one(
    url: str, call: str, asked: str
) -> None:
    """The function plans its statement on each call with the question's words, which a generic plan cannot read (the
    Stage 4 lexical spike): a word that one chunk of 2,001 holds is found through the GIN index. The statement is never
    compiled, at any cost: compiling took about as long as an ordinary question's query (WP4.4)."""
    with connect(url, "ingestion") as conn:
        [rare] = add(conn, "a", [0], texts=["alpha beta"])
        conn.execute(
            "INSERT INTO ingestion.chunks (corpus_id, document_id, document_version, chunking_profile, ordinal,"
            " section_id, text, token_count, char_start, char_end) SELECT corpus_id, document_id, document_version,"
            " chunking_profile, g, section_id, repeat('gamma delta ', 80), 1, 0, 1"
            " FROM ingestion.chunks, generate_series(1, 2000) g WHERE chunk_id = %s",
            (rare,),
        )
        conn.execute("UPDATE ingestion.chunks SET batch_seq = 1")
    plans: list[str] = []
    with connect(url) as conn:  # the administrator loads the module and its settings; the caller's role then calls
        conn.execute("ANALYZE ingestion.chunks")
        conn.add_notice_handler(lambda notice: plans.append(notice.message_primary or ""))
        conn.execute("LOAD 'auto_explain'")
        for setting in ("log_min_duration = 0", "log_nested_statements = on", "log_level = notice"):
            conn.execute(f"SET auto_explain.{setting}")
        conn.execute("SET plan_cache_mode = force_generic_plan")  # a cached plan of the statement would be generic
        conn.execute("SET jit_above_cost = 0")  # every statement of the session is compiled, unless it says otherwise
        conn.execute("SET ROLE navigation")
        found = conn.execute(f"SELECT chunk_id FROM ingestion_api.{call}").fetchall()
    assert found == [(rare,)]
    [plan] = [plan for plan in plans if "@@" in plan]
    assert "Bitmap Index Scan on chunks_default_lexemes_idx" in plan
    assert f"@@ {asked}::tsquery" in plan  # the question's words, not a parameter of a generic plan
    assert "JIT" not in plan


@pytest.mark.parametrize(
    ("function", "callers"),
    [
        ("lexical_search_v1(text, text, integer)", ["entity", "navigation", "navigation_reader"]),  # the API's role
        ("lexical_match_v1(text, text[])", ["navigation", "navigation_reader"]),
    ],
)
def test_a_lexical_function_is_called_by_its_callers_only(url: str, function: str, callers: list[str]) -> None:
    """It reads the table with its owner's rights, so only the roles of 10 §8 may call it, not PUBLIC."""
    allowed = rows(
        url,
        "SELECT rolname FROM pg_roles WHERE rolname = ANY(%s) AND has_function_privilege(rolname, %s, 'EXECUTE')",
        [
            "coordinator",
            "ingestion",
            "entity",
            "graph",
            "analytics",
            "description",
            "navigation",
            "navigation_reader",
            "agent",
        ],
        f"ingestion_api.{function}",
    )
    assert sorted(role for (role,) in allowed) == callers


@pytest.mark.parametrize(
    ("item", "met", "missed"),
    [
        ("word", ["word", "Words"], ["sword", "wor"]),  # a word, by its beginning, in any case
        ("слово", ["Слово", "словом"], ["слов"]),
        ("AB-14", ["AB-14", "ab-14", "AB-14.02/C", "AB-14.03/C", "AB-14/C"], ["AB-15", "XAB-14", "AB 14", "AB-1"]),
        ("AB-14", ["AB-14C", "AB-14.02.03", "AB-14-02", "AB 14.5"], ["AB 14C", "x/AB-14"]),  # split in another way
        ("AB-14.02", ["AB-14.02C", "AB-14.02.1"], ["AB-14.2", "AB-14.03.1"]),
        ("AB-CD-14", ["AB-CD-14", "AB-CD-14C"], ["AB-CD-15", "AB-CE-14"]),
        ("AB-14.02/C", ["AB-14.02/C"], ["AB-14.03/C", "AB 14.02 C", "AB-14.02"]),
        ("ab-cd", ["ab-cd", "ab-cde", "ab-cd-ef"], ["ab cd", "ab-ce", "abx-cd"]),  # indexed whole and in its parts
        ("14-14", ["14-14", "14-145"], ["145-14"]),  # its first part is also how it ends
        ("it's-3a", ["it's-3a", "it's-3ab"], ["it's-3b"]),  # a compound within it ends it too
        ("a\\b'c", ["a\\b'c", "a b c"], ["a c b"]),  # marks of a query's syntax, which the index drops
        ("~200", ["~200", "200"], ["~300"]),  # a mark that begins a path to the parser where a text begins with it
        ("①②③", [], ["①②③", "word"]),  # no lexeme: it meets nothing, and is no error
    ],
)
def test_lexical_match_finds_a_word_s_beginning_and_a_designation_as_written(
    url: str, item: str, met: list[str], missed: list[str]
) -> None:
    """02 §6.4: among the words of a text. An item that meets nothing takes nothing from the ones beside it."""
    with connect(url, "ingestion") as conn:
        chunks = add(conn, "a", [0] * (len(met) + len(missed)), texts=[f"lorem {text} ipsum" for text in met + missed])
        conn.execute("UPDATE ingestion.chunks SET batch_seq = 1")
    with connect(url, "navigation_reader") as conn:
        found = conn.execute("SELECT chunk_id FROM ingestion_api.lexical_match_v1('c', %s)", ([item],)).fetchall()
        beside = conn.execute("SELECT chunk_id FROM ingestion_api.lexical_match_v1('c', %s)", ([item, "nil"],))
        assert sorted(found) == sorted(beside.fetchall()) == sorted((chunk,) for chunk in chunks[: len(met)])


def test_lexical_match_reads_the_corpus_s_current_chunks(url: str) -> None:
    """Neither a retired nor an unsealed chunk, nor another corpus's."""
    with connect(url, "ingestion") as conn:
        [kept, retired] = add(conn, "a", [0, 1], texts=["alpha", "alpha"])
        add(conn, "o", [0], corpus="d", texts=["alpha"])
        conn.execute("UPDATE ingestion.chunks SET batch_seq = 1")
        conn.execute("UPDATE ingestion.chunks SET retired_batch_seq = 2 WHERE chunk_id = %s", (retired,))
        add(conn, "u", [0], texts=["alpha"])
    assert rows(url, "SELECT * FROM ingestion_api.lexical_match_v1('c', ARRAY['alp'])") == [(kept,)]
