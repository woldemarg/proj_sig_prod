"""The description tables and their read contracts (06 §5, §7.1; 10 §8): a summary of another `summary` profile than
the bound one reads as `stale` in `summaries_v1`, and every change of a passport or summary row stamps its
`updated_at` (PL-58), a write of the same values or of a request count alone none (PL-73). Rows are planted: the
passport jobs write them from WP7.3, the generation from Stage 8."""

from typing import Any

import psycopg
import pytest
from pgtest import connect, needs_database, rows
from pipelinetest import bind
from psycopg.types.json import Jsonb

pytestmark = needs_database
STATES = "SELECT corpus_id, node_ref, state FROM description_api.summaries_v1 ORDER BY 1, 2"
STAMP = "SELECT updated_at FROM description.{} WHERE (corpus_id, node_ref) = ('c', 'concept:1')"


def summary(conn: psycopg.Connection, node_ref: str, profile: str, state: str = "fresh", corpus: str = "c") -> None:
    conn.execute(
        "INSERT INTO description.summaries (corpus_id, node_ref, state, title, text, links, summary_profile)"
        " VALUES (%s, %s, %s, 'T', 'text', '[]', %s)",
        (corpus, node_ref, state, profile),
    )


def test_a_summary_of_another_profile_than_the_bound_one_reads_as_stale(url: str) -> None:
    with connect(url) as admin:
        admin.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('d', 't')")
    bound = bind(url, summary={"stale_shift": 0.2})["summary"]
    other = bind(url, "d", "q", summary={})["summary"]  # corpus d binds the other profile
    with connect(url, "description") as conn:
        summary(conn, "concept:1", bound)
        for n, state in enumerate(("fresh", "stale", "generating", "failed", "closed"), start=2):
            summary(conn, f"concept:{n}", other, state)
        summary(conn, "concept:1", bound, corpus="d")
        summary(conn, "concept:2", other, corpus="d")
    with connect(url, "navigation_reader") as conn:  # as the map reads it
        assert conn.execute(STATES).fetchall() == [
            ("c", "concept:1", "fresh"),
            ("c", "concept:2", "stale"),  # read so: its text was written under another profile (06 §7.1)
            ("c", "concept:3", "stale"),
            ("c", "concept:4", "generating"),  # a claim or a failure keeps its state, and its cool-down
            ("c", "concept:5", "failed"),
            ("c", "concept:6", "closed"),
            ("d", "concept:1", "stale"),  # each corpus against its own binding
            ("d", "concept:2", "fresh"),
        ]
    with connect(url, "coordinator") as conn:
        conn.execute("DELETE FROM pipeline.corpus_profiles WHERE corpus_id = 'c' AND kind = 'summary'")
    assert rows(url, STATES)[:6] == [  # nothing to compare with: every row keeps its state
        ("c", "concept:1", "fresh"),
        ("c", "concept:2", "fresh"),
        ("c", "concept:3", "stale"),
        ("c", "concept:4", "generating"),
        ("c", "concept:5", "failed"),
        ("c", "concept:6", "closed"),
    ]


def test_a_fresh_description_is_upgradable_while_a_part_read_as_its_passport_has_a_fresh_one(url: str) -> None:
    with connect(url) as admin:
        admin.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('d', 't')")
    bound = bind(url, summary={"stale_shift": 0.2})["summary"]
    other = bind(url, "d", "q", summary={})["summary"]
    upgradable = "SELECT upgradable FROM description_api.summaries_v1 WHERE node_ref = 'community:9'"
    source = {"ref": "concept:1", "title": "t", "share": 1.0}

    def read(sources: list[dict[str, Any]] | None, part: str, whole: str = "fresh", of: str = bound) -> bool:
        with connect(url) as admin:
            admin.execute("DELETE FROM description.summaries")
            summary(admin, "community:9", bound, whole)
            if part != "absent":
                summary(admin, "concept:1", of, part)
            given = None if sources is None else Jsonb(sources)
            admin.execute("UPDATE description.summaries SET sources = %s WHERE node_ref = 'community:9'", (given,))
        [(found,)] = rows(url, upgradable)
        return bool(found) if found is not None else pytest.fail("upgradable is null")

    passport = [source | {"as": "passport"}]
    assert read(passport, "fresh") is True
    assert not any(read(passport, part) for part in ("absent", "stale", "generating", "failed", "closed"))
    assert not read(passport, "fresh", of=other)  # written under another profile: it reads as stale
    assert not any(read(passport, "fresh", whole) for whole in ("stale", "generating", "failed"))
    assert not read([source | {"as": "description"}], "fresh")  # as a rewrite stores it
    assert not read([source | {"ref": "concept:2", "as": "passport"}, source], "fresh")
    assert not read(None, "fresh") and not read([], "fresh")  # an earlier version's summary
    with connect(url) as admin, pytest.raises(psycopg.errors.CheckViolation):  # one such row would break every read
        admin.execute("UPDATE description.summaries SET sources = 'null'")
    with connect(url, "coordinator") as conn:
        conn.execute("DELETE FROM pipeline.corpus_profiles WHERE corpus_id = 'c' AND kind = 'summary'")
    assert not read(passport, "fresh")  # nothing is bound, so nothing would write it


@pytest.mark.parametrize("table", ["passports", "summaries"])
def test_every_change_of_a_passport_or_summary_row_moves_its_updated_at(url: str, table: str) -> None:
    with connect(url, "description") as conn:
        if table == "summaries":
            summary(conn, "concept:1", "summary:p@000000000000")
        else:
            conn.execute(
                "INSERT INTO description.passports (corpus_id, node_ref, top_terms, top_entities, medoid_chunks,"
                " member_count, members_sketch, basis, passport_profile)"
                " VALUES ('c', 'concept:1', '[]', '[]', '[]', 1, '{1}', '{\"epoch\": 1}', 'passport:p@000000000000')"
            )

        def stamp(change: str) -> object:
            conn.execute(f"UPDATE description.{table} SET {change} WHERE node_ref = 'concept:1'")
            return conn.execute(STAMP.format(table)).fetchone()[0]

        first = conn.execute(STAMP.format(table)).fetchone()[0]
        with conn.transaction():  # two changes in one transaction are two stamps
            second = stamp("basis = '{\"epoch\": 2}'")
            third = stamp("basis = '{\"epoch\": 3}'")
        assert first < second < third
        assert stamp("basis = '{\"epoch\": 3}'") == third  # a repeat (06 §7.6) is no change
        assert stamp("updated_at = '2000-01-01'") == third  # nor can a writer set the stamp
        if table == "summaries":
            assert stamp("requests = requests + 1") == third  # a request counted changes nothing a reader shows


def test_the_description_tables_refuse_rows_their_readers_cannot_use(url: str) -> None:
    with connect(url, "description") as conn:
        for refused in (
            "INSERT INTO description.node_terms VALUES ('c', 'chunk:1', 'x', 1)",  # concepts and communities only
            "INSERT INTO description.node_terms VALUES ('c', 'concept:0', 'x', 1)",  # as common.schema.json writes one
            "INSERT INTO description.node_terms VALUES ('c', 'concept:1', 'x', 0)",
            "INSERT INTO description.node_entities VALUES ('c', 'community:1', 1, 1)",  # concepts only (PL-135)
            "INSERT INTO description.node_entities VALUES ('c', 'concept:1', 1, 0)",
            "INSERT INTO description.term_totals VALUES ('c', 3, 'x', 1)",  # levels 0, 1 and 2 (PL-57)
            "INSERT INTO description.term_totals VALUES ('c', 0, 'x', 0)",  # a term no node holds has no row
            "INSERT INTO description.applied (corpus_id, stream, epoch) VALUES ('c', 'communities', 1)",
            "INSERT INTO description.applied (corpus_id, stream, run_id) VALUES ('c', 'concepts', gen_random_uuid())",
            "INSERT INTO description.summaries (corpus_id, node_ref, state, summary_profile)"
            " VALUES ('c', 'concept:1', 'absent', 'p')",  # absent is no row (06 §7.1)
        ):
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(refused)
        conn.execute("INSERT INTO description.applied (corpus_id, stream, epoch) VALUES ('c', 'concepts', 1)")
        conn.execute(
            "INSERT INTO description.applied (corpus_id, stream, run_id) VALUES ('c', 'communities', %s)",
            ("00000000-0000-0000-0000-000000000001",),
        )
