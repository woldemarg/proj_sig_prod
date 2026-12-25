"""A scope (07 §7.5; docs/agent/01-toolset-ssd.md §4; plan A3.1): its grammar and bounds, its references, and the chunks
of every clause against the oracle of `tools/compose/scopes.py`, which reads the contract views without the service; the
corpus's document facts, and the line an operation writes to the log."""

import itertools
import logging
import random
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest
import scopes
import yaml
from fastapi.routing import APIRoute
from ig_common import http
from ig_navigation import scope, scoped
from ingestiontest import READER, add
from navigationtest import C, client, continued, planned, shared
from pgtest import connect, needs_database
from psycopg.rows import dict_row
from pydantic import ValidationError

CHUNK, ENTITY = "chunk:1", "entity:1"
WORDS = ["alp", "beta", "AB-14", "AB-14.02/C", "gam", "none"]
CONTRACT = Path(__file__).parents[1] / "docs" / "ssd" / "contracts" / "navigation.openapi.yaml"


def holding(url: str) -> SimpleNamespace:
    """`shared` with words in its texts, and documents whose metadata carries the two keys in every form: `a` a date
    and a kind, `b` a date of another form and a kind that is no string; `d1` to `d6` one chunk each, of concept k2."""
    m = shared(url)
    texts = {m.a0: "alpha AB-14.02/C", m.a1: "beta gamma", m.a2: "Alphabet", m.b0: "beta AB-14C", m.b1: "alpha beta"}
    keys: list[dict[str, Any]] = [
        {"date": "2024-02-30", "kind": "letter"},  # a day its month does not have sorts inside its month
        {"date": "2024-13-01", "kind": "k" * 33},  # no month 13; a kind too long
        {"date": 20240101, "kind": ""},
        {"date": ["2024-01-01"], "kind": {"a": 1}},
        {"date": "2024-01-01 ", "kind": "k" * 32},
        {},
    ]
    with connect(url, "ingestion") as conn:
        extra = [add(conn, f"d{n}", [0], texts=["gamma"], metadata=keys[n - 1])[0] for n in range(1, 7)]
        conn.execute("UPDATE ingestion.chunks SET batch_seq = 1 WHERE chunk_id = ANY(%s)", (extra,))
    with connect(url) as admin:
        for chunk, text in texts.items():
            admin.execute("UPDATE ingestion.chunks SET text = %s WHERE chunk_id = %s", (text, chunk))
        for name, metadata in (
            ("a", '{"date": "2024-01-15", "kind": "report"}'),
            ("b", '{"date": "15.01.2024", "kind": 7}'),
        ):
            admin.execute("UPDATE ingestion.documents SET metadata = %s WHERE external_id = %s", (metadata, name))
        admin.cursor().executemany(
            "INSERT INTO graph.chunk_concepts (corpus_id, chunk_id, concept_id, activation, weight, assigned_batch_seq)"
            " VALUES ('c', %s, %s, 1, 0.5, 1)",
            [(chunk, m.k2) for chunk in extra],
        )
    return SimpleNamespace(**vars(m), extra=extra)


def read(url: str, run: str | None, asked: dict[str, Any]) -> tuple[set[int], dict[str, Any], list[dict[str, Any]]]:
    """The scope's chunks, size and resolved references, as `navigation_reader` reads them."""
    with connect(url, "navigation_reader") as conn:
        conn.row_factory = dict_row  # type: ignore[assignment]  # as the API reads
        found = scope.compiled(conn, "c", run, scope.Scope.model_validate(asked))  # type: ignore[arg-type]
        rows = conn.execute(f"WITH {found.ctes} SELECT chunk_id FROM scope", found.params).fetchall()
        size = scope.sized(conn, found)  # type: ignore[arg-type]
    chunks = [row["chunk_id"] for row in rows]  # type: ignore[call-overload]
    assert len(chunks) == len(set(chunks))  # each once
    return set(chunks), size.model_dump(), [r.model_dump(by_alias=True) for r in found.resolved]


# The grammar.


@pytest.mark.parametrize(
    "asked",
    [
        {"every": []},
        {"all": [{"mention": [ENTITY]}]},  # a misspelt clause
        {"all": [{"in": [CHUNK], "text": ["word"]}]},  # two in one
        {"all": [{"in": [CHUNK], "within": "document"}]},
        {"all": [{"mentions": [ENTITY], "link": "both"}]},
        {"all": [{"mentions": [ENTITY], "within": "section"}]},
        {"all": [{"mentions": ["concept:1"]}]},
        {"all": [{"in": [ENTITY]}]},
        {"all": [{"in": ["document:7"]}]},  # a document's id is a UUID
        {"all": [{"in": ["document:00000000-0000-4000-8000-00000000000X"]}]},
        {"all": [{"in": ["chunk:01"]}]},
        {"all": [{"in": []}]},
        {"all": [{"in": [CHUNK] * 201}]},
        {"all": [{"mentions": [ENTITY] * 201}]},
        {"all": [{"text": ["word"] * 21}]},
        {"all": [{"text": ["ab"]}]},
        {"all": [{"text": ["a-/b"]}]},  # two letters and digits
        {"all": [{"text": ["a²³"]}]},  # one the index keeps
        {"all": [{"text": ["two words"]}]},
        {"all": [{"text": ["wor\x00d"]}]},
        {"all": [{"text": ["w" * 101]}]},
        {"all": [{"dated": {"from": "2024-13-01"}}]},
        {"all": [{"dated": {"since": "2024-01-01"}}]},
        {"all": [{"kind": ["k" * 33]}]},
        {"all": [{"kind": [""]}]},
        {"all": [{"kind": ["k\x00"]}]},
        {"all": [{"any": [{"in": [CHUNK]}]}]},
        {"all": [{"any": [{"in": [CHUNK]}] * 5}]},
        {"all": [{"any": [{"in": [CHUNK]}, {"kind": ["a"]}]}]},
        {"all": [{"any": [{"in": [CHUNK]}, {"any": [{"in": [CHUNK]}] * 2}]}]},
        {"all": [{"not": {"dated": {}}}]},
        {"all": [{"not": {"not": {"in": [CHUNK]}}}]},
        {"all": [{"in": [CHUNK]}] * 9},
    ],
)
def test_a_scope_beyond_the_grammar_or_its_bounds_is_refused(asked: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        scope.Scope.model_validate(asked)


def test_a_scope_at_its_bounds_is_taken_and_its_shape_names_nothing() -> None:
    clauses = [
        {"in": [CHUNK] * 200},
        {"mentions": [ENTITY] * 200, "within": "document"},
        {"text": ["w" * 100] * 20},
        {"dated": {"from": "2024-01-01"}},
        {"kind": ["k" * 32] * 20},
        {"any": [{"in": [CHUNK]}, {"text": ["a-1/b"]}, {"mentions": [ENTITY]}, {"in": [CHUNK]}]},
        {"not": {"kind": ["k"]}},
        {"not": {"text": ["word"], "within": "document"}},
    ]
    shape = scope.shape(scope.Scope.model_validate({"all": clauses}))
    assert shape == [
        *("in 200", "mentions 200 within document", "text 20", "dated", "kind 20"),
        *("in 1 or text 1 or mentions 1 or in 1", "not kind 1", "not text 1 within document"),
    ]
    assert scope.shape(scope.Scope()) == scope.shape(scope.Scope(all=[])) == []


# The chunks.


@needs_database
def test_a_scope_s_chunks_are_those_of_a_count_without_the_service(url: str) -> None:
    """Every clause alone, each kind of reference, link and level; then random scopes of one to four clauses."""
    m = holding(url)
    alone: list[dict[str, Any]] = [
        {},
        {"all": []},
        {"all": [{"in": [f"document:{m.doc_a}"]}]},
        {"all": [{"in": [f"document:{m.doc_a}", f"chunk:{m.b0}"]}]},  # by its document and by itself
        {"all": [{"in": [f"concept:{m.k1}"]}]},
        {"all": [{"in": [f"community:{m.m1}"]}]},
        {"all": [{"in": [f"community:{m.t1}"]}]},
        {"all": [{"in": [f"community:{m.t1}", f"concept:{m.k1}", f"chunk:{m.extra[0]}"]}]},
        *({"all": [{"mentions": [f"entity:{m.ada}"], "link": link}]} for link in ("mention", "name", "any")),
        {"all": [{"mentions": [f"entity:{m.cy}"], "within": "document"}]},
        *({"all": [{"text": [word]}]} for word in WORDS),
        {"all": [{"text": ["AB-14.02/C"], "within": "document"}, {"mentions": [f"entity:{m.bo}"]}]},
        {"all": [{"any": [{"text": ["alp"], "within": "document"}, {"in": [f"document:{m.doc_b}"]}]}]},
        {"all": [{"not": {"in": [f"community:{m.m1}", f"document:{m.doc_b}"]}}]},
        {"all": [{"not": {"kind": ["report"]}}]},  # a document without a kind is none of them
        {"all": [{"kind": ["report", "k" * 32]}]},
        {"all": [{"dated": {}}]},
        {"all": [{"dated": {"from": "2024-01-15", "to": "2024-01-15"}}]},  # both bounds are included
        {"all": [{"dated": {"from": "2024-02-01"}}, {"dated": {"to": "2024-02-31"}}]},
        {"all": [{"dated": {"from": "2024-03-01", "to": "2024-01-01"}}]},
        {"all": [{"dated": {"to": "2024-01-31"}}, {"in": [f"concept:{m.k1}"]}]},
    ]
    with connect(url) as admin:
        oracle = scopes.Corpus(admin, "c", m.r1)
        rng = random.Random(0)
        asked = alone + [scopes.drawn(oracle, WORDS, rng, n % 4 + 1) for n in range(200)]
        sizes = []
        for one in asked:
            chunks, undated = oracle.scope(one)
            size = {"chunks": len(chunks), "documents": len({oracle.document[chunk] for chunk in chunks})}
            size |= {} if undated is None else {"undated": undated}
            assert read(url, m.r1, one) == (chunks, size, []), one
            sizes.append(len(chunks))
        for word in WORDS:  # the index's words against the texts themselves
            assert oracle.holding(word) == oracle.written(word), word
    assert sizes[0] == 10 and sizes[2:7] == [3, 4, 4, 10, 10]  # by hand: a0 to a2 and b0 in k1, the six in k2
    assert sizes[8:11] == [2, 2, 3]  # ada: mentioned in a0 and a1, named in a0 and b0
    assert sum(size > 0 for size in sizes[len(alone) :]) > 60  # the random ones are not empty for the most part


@needs_database
def test_undated_counts_the_documents_the_other_clauses_keep(url: str) -> None:
    m = holding(url)
    everyone = read(url, m.r1, {"all": [{"dated": {"from": "2024-01-01"}}]})
    assert everyone[1] == {"chunks": 4, "documents": 2, "undated": 6}  # `b` and five of the six, whatever the form
    two = read(url, m.r1, {"all": [{"dated": {"from": "2024-02-01"}}, {"dated": {"to": "2024-02-31"}}]})
    assert two[1] == {"chunks": 1, "documents": 1, "undated": 6}  # a document out of the range is not undated
    kept = read(url, m.r1, {"all": [{"in": [f"document:{m.doc_b}"]}, {"dated": {"from": "2024-01-01"}}]})
    assert kept[1] == {"chunks": 0, "documents": 0, "undated": 1}
    assert "undated" not in read(url, m.r1, {"all": [{"kind": ["report"]}]})[1]


@needs_database
def test_a_merged_or_split_node_is_read_as_its_successors_and_said_so(url: str) -> None:
    m = holding(url)
    asked = {"all": [{"in": [f"concept:{m.k4}", f"concept:{m.k1}"]}, {"mentions": [f"entity:{m.old}"]}]}
    chunks, _, resolved = read(url, m.r1, asked)
    assert chunks == {m.a0, m.a1}  # k4 became k1, and old ada
    assert resolved == [
        {"from": f"concept:{m.k4}", "to": [f"concept:{m.k1}"]},
        {"from": f"entity:{m.old}", "to": [f"entity:{m.ada}"]},
    ]
    split, _, resolved = read(url, m.r1, {"all": [{"not": {"in": [f"concept:{m.k5}"]}}]})
    assert resolved == [{"from": f"concept:{m.k5}", "to": [f"concept:{m.k2}", f"concept:{m.k3}"]}]
    assert split == {m.a2}
    with connect(url) as admin:  # k1 was itself merged since: the reference is followed to the end
        admin.execute("UPDATE graph.concepts SET status = 'merged' WHERE concept_id = %s", (m.k1,))
        admin.execute("INSERT INTO graph.concept_redirects VALUES (%s, %s, 'merge', 2)", (m.k1, m.k2))
    followed, _, resolved = read(url, m.r1, {"all": [{"in": [f"concept:{m.k4}"]}]})
    assert resolved == [{"from": f"concept:{m.k4}", "to": [f"concept:{m.k2}"]}]
    assert followed == {m.a0, m.a1, *m.extra}
    with connect(url) as admin:  # two that lead to each other, and nowhere else, lead to no current one
        admin.execute("UPDATE graph.concepts SET status = 'merged' WHERE concept_id = %s", (m.k2,))
        admin.execute("INSERT INTO graph.concept_redirects VALUES (%s, %s, 'merge', 2)", (m.k2, m.k1))
    with pytest.raises(http.ApiError, match=f"concept:{m.k4}"):
        read(url, m.r1, {"all": [{"in": [f"concept:{m.k4}"]}]})


@needs_database
def test_a_community_is_read_in_the_served_run_and_a_split_one_as_its_parts(url: str) -> None:
    m = holding(url)
    later = continued(url, m.r1, 2)
    with connect(url) as admin:  # in the later run m1 split into two communities, one concept each
        parts = []
        for concept in (m.k1, m.k2):
            [(part,)] = admin.execute(
                "INSERT INTO analytics.communities (corpus_id, level, status, born_run, last_run)"
                " VALUES ('c', 1, 'active', %s, %s) RETURNING community_id",
                (later, later),
            ).fetchall()
            admin.execute("INSERT INTO analytics.run_communities VALUES (%s, %s, 1, %s, 1, 1)", (later, part, m.t1))
            admin.execute(
                "UPDATE analytics.community_members SET community_id = %s WHERE run_id = %s AND concept_id = %s",
                (part, later, concept),
            )
            parts.append(part)
        admin.execute("DELETE FROM analytics.run_communities WHERE run_id = %s AND community_id = %s", (later, m.m1))
        admin.execute(
            "UPDATE analytics.communities SET status = 'split', last_run = %s WHERE community_id = %s", (m.r1, m.m1)
        )
        admin.execute(
            "INSERT INTO analytics.lineage VALUES (%s, 99, 1, 'split', ARRAY[%s]::bigint[], %s, 0.5)",
            (later, m.m1, parts),
        )
    named = {"all": [{"in": [f"community:{m.m1}"]}]}
    before, _, resolved = read(url, m.r1, named)
    assert resolved == [] and before == {m.a0, m.a1, m.a2, m.b0, *m.extra}  # r1 is served, and holds it
    after, _, resolved = read(url, later, named)
    assert resolved == [{"from": f"community:{m.m1}", "to": [f"community:{part}" for part in parts]}]
    assert after == before
    for run, community in ((m.r1, parts[0]), (None, m.m1)):  # of a run that is not served, and with none served
        with pytest.raises(http.ApiError) as refused:
            read(url, run, {"all": [{"in": [f"community:{community}"]}]})
        assert refused.value.code == "not_found" and f"community:{community}" in refused.value.message


@needs_database
def test_a_community_s_members_are_those_of_the_served_run(url: str) -> None:
    m = holding(url)
    later = continued(url, m.r1, 2)
    moved = "UPDATE analytics.community_members SET community_id = %s WHERE run_id = %s AND concept_id = %s"
    with connect(url) as admin:
        admin.execute(moved, (m.m3, later, m.k1))
    named = {"all": [{"in": [f"community:{m.m3}"]}]}
    of_topic, *_ = read(url, m.r1, {"all": [{"in": [f"concept:{m.k1}"]}]})
    before, *_ = read(url, m.r1, named)
    after, *_ = read(url, later, named)
    assert of_topic and not before & of_topic and after == before | of_topic


@needs_database
def test_a_reference_the_corpus_does_not_hold_is_not_found_by_name(url: str) -> None:
    m = holding(url)
    nobody = "document:00000000-0000-4000-8000-000000000000"
    with connect(url) as admin:
        [(unsealed,)] = admin.execute("SELECT document_id FROM ingestion.documents WHERE external_id = 'u'").fetchall()
        [(other,)] = admin.execute("SELECT document_id FROM ingestion.documents WHERE external_id = 'o'").fetchall()
    for clause, ref in [
        ({"in": [nobody]}, nobody),
        ({"in": [f"document:{unsealed}"]}, f"document:{unsealed}"),  # it holds no current chunk
        ({"in": [f"document:{other}"]}, f"document:{other}"),  # another corpus's
        ({"in": [f"chunk:{m.elsewhere}"]}, f"chunk:{m.elsewhere}"),
        ({"in": [f"chunk:{m.b1}"]}, f"chunk:{m.b1}"),  # retired
        ({"in": [f"concept:{m.gone}"]}, f"concept:{m.gone}"),  # of a retired growth run
        ({"mentions": ["entity:999999"]}, "entity:999999"),
        ({"not": {"in": ["chunk:" + "9" * 30]}}, "chunk:" + "9" * 30),
        ({"any": [{"text": ["word"]}, {"in": ["community:999999"]}]}, "community:999999"),
    ]:
        with pytest.raises(http.ApiError) as refused:
            read(url, m.r1, {"all": [clause]})
        assert refused.value.code == "not_found" and ref in refused.value.message


@needs_database
def test_every_fragment_reads_by_an_index_on_tables_with_and_without_statistics(url: str) -> None:
    m = holding(url)
    leaves: list[dict[str, Any]] = [
        {"in": [f"document:{m.doc_a}"]},
        {"in": [f"chunk:{m.a0}", f"document:{m.doc_a}"]},
        {"in": [f"concept:{m.k1}"]},
        {"in": [f"community:{m.t1}"]},
        {"mentions": [f"entity:{m.ada}"], "link": "any"},
        {"mentions": [f"entity:{m.ada}"], "within": "document"},
        {"text": ["alp"], "within": "document"},
    ]
    clauses = [*leaves, *({"not": leaf} for leaf in leaves)]  # `kind` and `dated` read each of the corpus's documents
    clauses += [{"any": list(pair)} for pair in itertools.pairwise(leaves)]
    for analysed in (False, True):
        if analysed:
            with connect(url) as admin:
                admin.execute("ANALYZE")
        statements = []
        with connect(url, "navigation_reader") as conn:
            conn.row_factory = dict_row  # type: ignore[assignment]
            for clause in [None, *clauses]:
                asked = scope.Scope.model_validate({"all": [clause] if clause else []})
                found = scope.compiled(conn, "c", m.r1, asked)  # type: ignore[arg-type]
                statements.append((str(clause), f"WITH {found.ctes} SELECT count(*) FROM scope", found.params))
        planned(url, statements)


def grown(admin: psycopg.Connection, documents: int) -> None:
    """So many documents of five current chunks each beside what the corpus holds, on tables without statistics."""
    [(profile, embedding)] = admin.execute(
        "SELECT chunking_profile, embedding_profile FROM ingestion.document_versions LIMIT 1"
    ).fetchall()
    admin.execute(
        "INSERT INTO ingestion.documents (corpus_id, external_id, title, current_version, metadata) SELECT 'c',"
        " 'n' || g, 't', 1, jsonb_build_object('date', '2024-01-01', 'kind', 'k' || g %% 20)"
        " FROM generate_series(1, %s) g",
        (documents,),
    )
    admin.execute(
        "INSERT INTO ingestion.document_versions (document_id, document_version, content_hash, state,"
        " chunking_profile, embedding_profile) SELECT document_id, 1, md5(external_id) || md5(external_id), 'ready',"
        " %s, %s FROM ingestion.documents WHERE external_id LIKE 'n%%'",
        (profile, embedding),
    )
    admin.execute(
        "INSERT INTO ingestion.chunks (corpus_id, document_id, document_version, chunking_profile, ordinal, section_id,"
        " text, token_count, char_start, char_end, batch_seq) SELECT 'c', d.document_id, 1, %s, g,"
        " (SELECT min(section_id) FROM ingestion.sections), 'common text', 1, 0, 1, 1"
        " FROM ingestion.documents d, generate_series(1, 5) g WHERE d.external_id LIKE 'n%%'",
        (profile,),
    )


@needs_database
def test_no_clause_loops_over_the_corpus_on_tables_without_statistics(url: str) -> None:
    """Broad clauses over 30,000 chunks, each inside two seconds: a loop over the clause's list for each chunk, which
    the planner takes for a few rows until the tables are analysed, takes many more."""
    m = holding(url)
    with connect(url) as admin:
        grown(admin, 6000)
        admin.execute(
            "INSERT INTO graph.chunk_concepts (corpus_id, chunk_id, concept_id, activation, weight, assigned_batch_seq)"
            " SELECT 'c', chunk_id, %s, 1, 0.5, 1 FROM ingestion.chunks WHERE text = 'common text'",
            (m.k2,),
        )
    text, topic = {"text": ["common"]}, {"in": [f"community:{m.t1}"]}
    clauses = [text, text | {"within": "document"}, {"any": [text, topic]}, {"kind": ["k1"]}, {"dated": {}}]
    clauses += [{"not": text}, {"not": topic}, {"not": text | {"within": "document"}}]
    with connect(url, "navigation_reader") as conn:
        conn.row_factory = dict_row  # type: ignore[assignment]
        conn.execute("SET statement_timeout = '2s'")
        sizes = []
        for clause in clauses:
            asked = scope.Scope.model_validate({"all": [clause]})
            sizes.append(scope.sized(conn, scope.compiled(conn, "c", m.r1, asked)).chunks)  # type: ignore[arg-type]
    assert sizes == [30_000, 30_000, 30_010, 1_500, 30_004, 10, 0, 10]


# The corpus's document facts.


@needs_database
def test_the_document_facts_count_the_documents_of_the_empty_scope(url: str) -> None:
    m = holding(url)
    with connect(url, "ingestion") as conn:  # deleted and not yet sealed: neither holds a current chunk
        [dropped] = add(conn, "dropped", [0], state="deleted", metadata={"date": "1999-01-01", "kind": "old"})
        conn.execute("UPDATE ingestion.chunks SET batch_seq = 1, retired_batch_seq = 2 WHERE chunk_id = %s", (dropped,))
        add(conn, "waiting", [0], metadata={"date": "2050-01-01", "kind": "new"})
    with client(url) as c:
        answer = c.get(f"{C}/status/documents", headers=READER)
        assert answer.status_code == 200 and "ETag" not in answer.headers
        found = answer.json()
    assert found == {
        "documents": 8,
        "chunks": 10,
        "dated": {"documents": 2, "from": "2024-01-15", "to": "2024-02-30"},
        "kinds": [{"kind": k, "documents": 1} for k in ("k" * 32, "letter", "report")],
        "other_kinds": 0,
    }
    size = read(url, m.r1, {})[1]
    assert (found["documents"], found["chunks"]) == (size["documents"], size["chunks"])


@needs_database
def test_the_facts_list_the_twelve_leading_kinds_and_count_the_rest(url: str) -> None:
    with client(url) as c:
        assert c.get(f"{C}/status/documents").status_code == 401
        assert c.get(f"{C}/status/documents", headers=READER).json() == {
            "documents": 0,
            "chunks": 0,
            "dated": {"documents": 0, "from": None, "to": None},
            "kinds": [],
            "other_kinds": 0,
        }
    with connect(url, "ingestion") as conn:
        for n in range(14):
            for copy in range(2 if n == 13 else 1):
                add(conn, f"x{n}-{copy}", [0], metadata={"kind": f"kind-{n:02}"})
        conn.execute("UPDATE ingestion.chunks SET batch_seq = 1")
    with client(url) as c:
        found = c.get(f"{C}/status/documents", headers=READER).json()
    leading = [{"kind": "kind-13", "documents": 2}, *({"kind": f"kind-{n:02}", "documents": 1} for n in range(11))]
    assert (found["kinds"], found["other_kinds"]) == (leading, 2)


@needs_database
def test_the_facts_are_read_in_time_on_a_corpus_of_the_reference_s_number_of_documents(url: str) -> None:
    """2,000 documents of five chunks each: well inside the statement timeout, on tables without statistics too."""
    with connect(url) as admin:
        add(admin, "seed", [0])
        admin.execute("UPDATE ingestion.chunks SET batch_seq = 1")
        grown(admin, 2000)
    with client(url, timeout=2.0) as c:
        began = time.monotonic()
        found = c.get(f"{C}/status/documents", headers=READER).json()
        assert found["documents"] == 2001 and time.monotonic() - began < 2.0


# The log line.


@needs_database
def test_an_operation_writes_one_line_with_its_status_and_time(url: str, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="ig_common.http"), client(url) as c:
        assert c.get(f"{C}/status/documents", headers=READER).status_code == 200
        assert c.get("/v1/corpora/none/status/documents", headers=READER).status_code == 404
        assert c.get(f"{C}/status", headers=READER).status_code == 200  # an operation of before: no line
    lines = [record.operation for record in caplog.records if hasattr(record, "operation")]
    assert [(line["name"], line["status"]) for line in lines] == [("getDocumentFacts", 200), ("getDocumentFacts", 404)]
    assert all(0 <= line["seconds"] < 60 for line in lines)


@needs_database
def test_a_request_refused_before_its_operation_has_its_line_too(url: str, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="ig_common.http"), client(url) as c:
        assert c.get("/v1/corpora/%20/status/documents", headers=READER).status_code == 400
        assert c.get(f"{C}/status/documents").status_code == 401
    lines = [
        (record.operation["status"], record.corpus_id) for record in caplog.records if hasattr(record, "operation")
    ]
    assert lines == [(400, " "), (401, "c")]


def test_the_router_s_operations_are_named_as_in_the_contract() -> None:
    """The name is the log line's."""
    paths = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))["paths"]
    for route in scoped.router.routes:
        assert isinstance(route, APIRoute)
        [method] = route.methods
        assert paths[route.path][method.lower()]["operationId"] == route.operation_id
