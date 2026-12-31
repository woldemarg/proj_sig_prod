"""The corpus that the tests of a scope and of the operations on one read (07 §7.5; plan A3.1, A3.2)."""

from types import SimpleNamespace
from typing import Any

import psycopg
from ingestiontest import add
from navigationtest import shared, topic
from pgtest import connect

WORDS = ["alp", "beta", "AB-14", "AB-14.02/C", "gam", "none"]


def holding(url: str) -> SimpleNamespace:
    """`shared` with words in its texts, entities of three types, and documents whose metadata carries the two keys in
    every form: `a` a date and a kind, `b` a date of another form and a kind that is no string; `d1` to `d6` one chunk
    each, of concept k2."""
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
        for entity, label in ((m.ada, "a-type"), (m.bo, "B-type"), (m.cy, "Ж"), (m.hub, "Ж")):
            admin.execute("UPDATE entity.entities SET label = %s WHERE entity_id = %s", (label, entity))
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


def lain(*topics: tuple[int, int | None]) -> list[dict[str, Any]]:
    """Topics as a passage names those it lies in: each by its reference and its community's, where it has one."""
    return [{"ref": f"concept:{key}", "community": above and f"community:{above}"} for key, above in topics]


def topical(url: str) -> SimpleNamespace:
    """`holding` with topics grown since its served run: k8 (a0 0.9, a2 0.7) and k9 (a0 0.6) in no community, and k10
    (a0 0.95), put into m3; and a document `lone` whose one chunk, of the text "beta", no topic holds. `lies` is each
    passage's active topics, the three heaviest in their order: a0's k10, then k1 before k8 by its id, and neither k9
    nor k2 (0.4); a1's without the dormant k3; a2's without the retired run's."""
    m = holding(url)
    with connect(url, "ingestion") as conn:
        [lone] = add(conn, "lone", [0], texts=["beta"])
        conn.execute("UPDATE ingestion.chunks SET batch_seq = 1 WHERE chunk_id = %s", (lone,))
    with connect(url) as admin:
        k8, k9 = topic(admin, m.run, 5, {m.a0: 0.9, m.a2: 0.7}), topic(admin, m.run, 6, {m.a0: 0.6})
        k10 = topic(admin, m.run, 7, {m.a0: 0.95})
        admin.execute("INSERT INTO analytics.community_members VALUES (%s, %s, %s)", (m.r1, k10, m.m3))
        [(doc_lone,)] = admin.execute("SELECT document_id FROM ingestion.documents WHERE external_id = 'lone'")
    lies = {
        m.a0: lain((k10, m.m3), (m.k1, m.m1), (k8, None)),
        m.a1: lain((m.k2, m.m1), (m.k1, m.m1)),
        m.a2: lain((k8, None), (m.k1, m.m1)),
        m.b0: lain((m.k1, m.m1)),
        lone: [],
    }
    return SimpleNamespace(**vars(m), k8=k8, k9=k9, k10=k10, lone=lone, doc_lone=doc_lone, lies=lies)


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


def linked(admin: psycopg.Connection) -> None:
    """Six links of each of `grown`'s chunks, three of them names, to 5,000 bridging entities of seven types."""
    admin.execute(
        "WITH grown AS (INSERT INTO entity.entities (corpus_id, canonical_key, canonical_form, label,"
        " resolution_profile, created_change_seq) SELECT 'c', 'grown ' || g, 'Of ' || g, 'type ' || g % 7, 'p', 1"
        " FROM generate_series(0, 4999) g RETURNING entity_id, canonical_key),"
        " nodes AS (INSERT INTO graph.entity_nodes (entity_id, corpus_id, anchor_status, name_status)"
        " SELECT entity_id, 'c', 'bridging', 'bridging' FROM grown)"
        " INSERT INTO graph.chunk_entities (corpus_id, chunk_id, entity_id, link_type, score)"
        " SELECT 'c', chunk_id, entity_id, CASE n % 2 WHEN 0 THEN 'mention' ELSE 'name' END, 0.5"
        " FROM ingestion.chunks CROSS JOIN generate_series(0, 5) n"
        " JOIN grown ON canonical_key = 'grown ' || (chunk_id * (n + 1) + n) % 5000 WHERE text = 'common text'"
        " ON CONFLICT DO NOTHING"
    )


def outdated(url: str) -> None:
    """The statistics taken before corpus `c` came to the tables that every corpus shares, and never since: taken while
    its rows bear another name."""
    with connect(url) as admin, admin.transaction():
        admin.execute("SET LOCAL session_replication_role = replica")  # no foreign key is checked meanwhile
        tables = admin.execute(
            "SELECT c.oid::regclass::text FROM pg_class c JOIN pg_attribute ON attrelid = c.oid"
            " WHERE attname = 'corpus_id' AND relkind = 'r' AND relnamespace <> 'pipeline'::regnamespace"
        ).fetchall()
        for (table,) in tables:
            admin.execute(f"ALTER TABLE {table} SET (autovacuum_enabled = false)")
            admin.execute(f"UPDATE {table} SET corpus_id = 'before' WHERE corpus_id = 'c'")
        admin.execute("ANALYZE")
        for (table,) in tables:
            admin.execute(f"UPDATE {table} SET corpus_id = 'c' WHERE corpus_id = 'before'")
