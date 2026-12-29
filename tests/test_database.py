"""The database foundation on a real PostgreSQL (11 §5.1, §6, §10; 01 §15 invariants 1 and 7).

`IG_TEST_DATABASE_URL` names an administrator on a disposable server. The module creates a database, migrates it and
drops it at the end; the roles it creates belong to the server and stay. Each role is checked by switching to it with
`SET ROLE`, so every check is the server's own privilege check for that role.
"""

import re
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from ig_common.migrate import apply
from ig_entity import resolve
from pgtest import MIGRATIONS, connect, database, needs_database
from psycopg import errors, sql

ROOT = Path(__file__).resolve().parents[1]
CATALOGUE = ROOT / "docs" / "ssd" / "infrastructure" / "10-contracts-and-data-models.md"
ROUTINES = ROOT / "deploy" / "postgres" / "routines.sql"
USER_SCHEMAS = "SELECT nspname FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname <> 'information_schema'"

pytestmark = needs_database


def catalogue() -> list[tuple[str, str, list[str], set[str]]]:
    """The rows of 10 §8: contract, owner, columns, consumers (the cell's prose resolved to services)."""
    section = CATALOGUE.read_text(encoding="utf-8").split("\n## 8. Read contracts\n")[1].split("\n## ")[0]
    rows = [
        [cell.strip() for cell in line.strip("| ").split(" | ")] for line in section.splitlines() if line[:3] == "| `"
    ]
    services = {row[1].strip("`") for row in rows} | {name for row in rows for name in re.findall(r"`(\w+)`", row[3])}
    phrases = {
        "all": services,
        "all workers": services - {"coordinator", "agent"},  # the phrases as 10 §8 rule 6 defines them
        "all downstream": {"analytics", "description", "navigation"},
    }
    result = []
    for contract, owner, columns, consumers in rows:
        parts = [part.strip() for part in re.sub(r"\([^)]*\)", "", consumers).split(",")]
        result.append(
            (
                contract.strip("`"),
                owner.strip("`"),
                re.findall(r"`(\w+)`", re.sub(r"\([^)]*\)", "", columns)),
                set().union(*({part.strip("`")} if part[0] == "`" else phrases[part] for part in parts)),
            )
        )
    return result


ROWS = catalogue()
SERVICES = sorted({owner for _, owner, _, _ in ROWS}.union(*(consumers for *_, consumers in ROWS)))
API = {service: f"{service}_api" for service in SERVICES} | {owner: c.split(".")[0] for c, owner, _, _ in ROWS}
OWN = {service: {api.removesuffix("_api"), api} for service, api in API.items()}
READERS = {api: {service} for service, api in API.items()}  # api schema -> its owner and its contracts' consumers
for contract, _, _, consumers in ROWS:
    READERS[contract.split(".")[0]] |= consumers
READER = "navigation_reader"  # the navigation API's role: navigation's reads, no write (07 §9, 10 §8 rule 6; PL-59)
READ = {"navigation"} | {api for api, readers in READERS.items() if "navigation" in readers} - {"navigation_api"}


@pytest.fixture(scope="module")
def db(db_url: str) -> Iterator[psycopg.Connection]:
    with connect(db_url) as conn:
        yield conn


def allowed(conn: psycopg.Connection, role: str, statement: str) -> bool:
    """Run `statement` as `role` and roll it back; False when the server refuses it for lack of a privilege."""
    try:
        with conn.transaction(force_rollback=True):
            conn.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
            conn.execute(statement.encode())
    except errors.InsufficientPrivilege:
        return False
    return True


def held(conn: psycopg.Connection, kind: str, role: str, target: str, privileges: str) -> bool:
    """Whether `role` holds any of `privileges` on a schema or a table (`kind` is `schema` or `table`)."""
    query = sql.SQL("SELECT {}(%s, %s, %s)").format(sql.Identifier(f"has_{kind}_privilege"))
    row = conn.execute(query, (role, target, privileges)).fetchone()
    assert row is not None
    return bool(row[0])


def snapshot(conn: psycopg.Connection) -> list[tuple[object, ...]]:
    """Every schema, relation, column list, owner and privilege, the default privileges and the applied files."""
    return conn.execute(
        """
        SELECT n.nspname, n.nspacl::text, c.relname, c.relkind::text, pg_get_userbyid(c.relowner), c.relacl::text,
               (SELECT string_agg(a.attname || ' ' || format_type(a.atttypid, a.atttypmod), ', ' ORDER BY a.attnum)
                FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped)
        FROM pg_namespace n LEFT JOIN pg_class c ON c.relnamespace = n.oid
        WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
        UNION ALL
        SELECT 'default', d.defaclnamespace::regnamespace::text, d.defaclobjtype::text, pg_get_userbyid(d.defaclrole),
               d.defaclacl::text, NULL, NULL FROM pg_default_acl d
        UNION ALL
        SELECT 'ledger', version::text, name, sha256, NULL, NULL, NULL FROM public.schema_migrations
        ORDER BY 1, 2, 3
        """
    ).fetchall()


def test_every_migration_applies_to_an_empty_database_the_same_way_twice_and_a_rerun_changes_nothing(
    db: psycopg.Connection,
) -> None:
    ledger = [name for (name,) in db.execute("SELECT name FROM public.schema_migrations ORDER BY version")]
    assert ledger == sorted(path.name for path in MIGRATIONS.glob("*.sql"))
    with database() as url, connect(url) as second:  # the roles exist on the server by now
        assert apply(second, MIGRATIONS) == ledger
        assert snapshot(second) == snapshot(db)
    assert apply(db, MIGRATIONS) == []


def test_a_failing_migration_leaves_neither_its_objects_nor_its_ledger_row(tmp_path: Path) -> None:
    (tmp_path / "0001_admin_first.sql").write_text("CREATE TABLE public.first (x int);")
    (tmp_path / "0002_admin_second.sql").write_text("CREATE TABLE public.second (x int); SELECT 1 / 0;")
    with database() as url, connect(url) as conn:
        with pytest.raises(errors.DivisionByZero):
            apply(conn, tmp_path)
        assert conn.execute("SELECT name FROM public.schema_migrations").fetchall() == [("0001_admin_first.sql",)]
        assert conn.execute("SELECT to_regclass('public.second')").fetchone() == (None,)
        (tmp_path / "0002_admin_second.sql").write_text("CREATE TABLE public.second (x int);")
        assert apply(conn, tmp_path) == ["0002_admin_second.sql"]


def catalogued(db: psycopg.Connection) -> tuple[list[str], list[tuple[str, str, str]]]:
    """The database's schemas, and its relations as schema, name and kind."""
    relations = db.execute(
        "SELECT n.nspname, c.relname, c.relkind::text FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
        f" WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f') AND n.nspname IN ({USER_SCHEMAS})"
    ).fetchall()
    return [name for (name,) in db.execute(USER_SCHEMAS)], relations


def test_each_role_reads_its_own_schemas_and_the_contracts_it_consumes_and_writes_only_its_own(
    db: psycopg.Connection,
) -> None:
    schemas, relations = catalogued(db)
    assert ("ingestion_api", "batches_v1", "v") in relations
    for service in SERVICES:
        migrator = f"{service}_migrator"
        for schema in schemas:
            # `public` is open to every role by default and holds no table of a service; every service role calls
            # the `pipeline` functions (09 §3) and holds no other right there. A migration role holds the rights of
            # its runtime role, so its views can read the contracts the service consumes.
            usage = schema in OWN[service] or service in READERS.get(schema, ()) or schema in ("public", "pipeline")
            assert held(db, "schema", service, schema, "USAGE") == usage, (service, schema)
            assert held(db, "schema", migrator, schema, "USAGE") == usage, (migrator, schema)
            assert not held(db, "schema", service, schema, "CREATE"), (service, schema)
            assert held(db, "schema", migrator, schema, "CREATE") == (schema in OWN[service]), (migrator, schema)
        for schema, relation, kind in relations:
            name = f'"{schema}"."{relation}"'
            ledger = (schema, relation) == ("public", "schema_migrations")  # readiness reads it (09 §10)
            reads = schema in OWN[service] or service in READERS.get(schema, ()) or ledger
            assert allowed(db, service, f"SELECT FROM {name}") == reads, (service, name)
            writes = schema in OWN[service] and not schema.endswith("_api") and kind in ("r", "p")
            for privilege in ("INSERT", "UPDATE", "DELETE"):
                assert held(db, "table", service, name, privilege) == writes, (service, name, privilege)
            assert not held(db, "table", service, name, "TRUNCATE, REFERENCES, TRIGGER"), (service, name)


def test_the_navigation_api_s_role_reads_what_navigation_reads_writes_nothing_and_runs_the_searches(
    db: psycopg.Connection,
) -> None:
    schemas, relations = catalogued(db)
    assert ("navigation", "served", "r") in relations
    for schema in schemas:  # not `pipeline`: the reader calls none of its functions
        assert held(db, "schema", READER, schema, "USAGE") == (schema in READ or schema == "public"), schema
        assert not held(db, "schema", READER, schema, "CREATE"), schema
    for schema, relation, _ in relations:
        name = f'"{schema}"."{relation}"'
        reads = schema in READ or (schema, relation) == ("public", "schema_migrations")
        assert allowed(db, READER, f"SELECT FROM {name}") == reads, name
        assert not held(db, "table", READER, name, "INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER"), name
    vector = "array_fill(0, ARRAY[384])::vector"
    assert allowed(db, READER, "SELECT * FROM ingestion_api.lexical_search_v1('c', 'x', 1)")
    assert allowed(db, READER, f"SELECT * FROM ingestion_api.dense_search_v1('c', {vector}, 1)")
    assert allowed(db, READER, f"SELECT * FROM ingestion_api.window_search_v1('c', {vector}::halfvec, 1)")


def test_navigation_s_tables_hold_circles_of_concepts_and_communities_and_serve_only_a_layout_they_hold(
    db: psycopg.Connection,
) -> None:
    layout = "'c', '00000000-0000-0000-0000-000000000001', 'layout:packed@x'"  # 07 §5

    def circle(node: str, level: int, parent: str, r: object, x: object = 0, y: object = 0) -> str:
        return f"INSERT INTO navigation.layout_nodes VALUES ({layout}, '{node}', {level}, {parent}, {x}, {y}, {r})"

    with db.transaction(force_rollback=True):
        db.execute(f"INSERT INTO navigation.layouts VALUES ({layout}, 'building', NULL, NULL)".encode())
        db.execute(circle("community:2", 2, "NULL", 1).encode())
        db.execute(circle("concept:1", 0, "'community:2'", 0.5, 0.5).encode())
        for wrong in (
            circle("chunk:3", 0, "NULL", 1),
            circle("concept:3", 3, "NULL", 1),
            circle("concept:3", 0, "'concept:1'", 1),
            *(circle("concept:3", 0, "NULL", r) for r in (0, 1.5, "'NaN'", "'Infinity'")),  # in the unit circle
            circle("concept:3", 0, "NULL", 0.5, x=-1.5),
            circle("concept:3", 0, "NULL", 0.5, y="'NaN'"),
            "UPDATE navigation.layouts SET status = 'served'",
        ):
            with pytest.raises(errors.CheckViolation), db.transaction():
                db.execute(wrong.encode())
        with pytest.raises(errors.ForeignKeyViolation), db.transaction():
            db.execute(f"INSERT INTO navigation.served VALUES ({layout.replace('packed', 'other')})".encode())
        db.execute(f"INSERT INTO navigation.served VALUES ({layout})".encode())
        with pytest.raises(errors.ForeignKeyViolation), db.transaction():
            db.execute("DELETE FROM navigation.layouts")  # the served one stays
        db.execute("DELETE FROM navigation.served")
        db.execute("DELETE FROM navigation.layouts")
        assert db.execute("SELECT count(*) FROM navigation.layout_nodes").fetchone() == (0,)  # its circles went too


def test_the_default_privileges_cover_every_table_and_view_a_migration_role_creates_later(
    db: psycopg.Connection,
) -> None:
    granted = db.execute(
        "SELECT pg_get_userbyid(d.defaclrole), d.defaclnamespace::regnamespace::text, d.defaclobjtype::text,"
        " a.grantee::regrole::text, a.privilege_type FROM pg_default_acl d, aclexplode(d.defaclacl) a"
    ).fetchall()
    expected = set()
    for service, api in API.items():
        migrator, schema = f"{service}_migrator", api.removesuffix("_api")
        expected |= {(migrator, schema, "r", service, p) for p in ("SELECT", "INSERT", "UPDATE", "DELETE")}
        expected |= {(migrator, schema, "S", service, "USAGE")}
        expected |= {(migrator, api, "r", reader, "SELECT") for reader in READERS[api]}
        expected |= {(migrator, s, "r", READER, "SELECT") for s in (api, schema) if s in READ}  # the reader's
    assert sorted(granted) == sorted(expected)


def test_a_runtime_role_cannot_change_its_schemas_and_its_migration_role_can(db: psycopg.Connection) -> None:
    changes = [
        "CREATE TABLE ingestion.probe (x int)",
        "ALTER TABLE ingestion.batches ADD COLUMN probe int",
        "CREATE OR REPLACE VIEW ingestion_api.batches_v1 AS SELECT * FROM ingestion.batches",
        "ALTER VIEW ingestion_api.batches_v1 RENAME TO probe",
    ]
    for statement in changes:
        assert not allowed(db, "ingestion", statement), statement
        assert allowed(db, "ingestion_migrator", statement), statement
    for role in ("ingestion", "ingestion_migrator"):
        assert not allowed(db, role, "CREATE SCHEMA probe"), role
        assert not allowed(db, role, "CREATE TABLE graph.probe (x int)"), role
    consumer = "CREATE VIEW pipeline_api.probe AS SELECT batch_id FROM ingestion_api.batches_v1"
    assert allowed(db, "coordinator_migrator", consumer)


def test_the_entity_role_may_make_a_reresolve_s_temporary_copies(db: psycopg.Connection) -> None:
    for statement in resolve.COPY:  # a temporary table needs the database's TEMPORARY right (03 §7.4)
        assert allowed(db, "entity", statement), statement


def test_a_sealed_batch_has_its_sealing_time_and_an_open_one_has_none(db: psycopg.Connection) -> None:
    insert = "INSERT INTO ingestion.batches (corpus_id, batch_seq, state, sealed_at, chunks_added, chunks_retired,"
    insert += " documents) VALUES ('c', 1, '{}', {}, 0, 0, 0)"
    for state, sealed_at in (("sealed", "NULL"), ("open", "now()")):
        with pytest.raises(errors.CheckViolation), db.transaction(force_rollback=True):
            db.execute(insert.format(state, sealed_at).encode())


def test_the_api_views_have_the_columns_of_the_catalogue(db: psycopg.Connection) -> None:
    columns = {contract: names for contract, _, names, _ in ROWS}
    views = db.execute(
        "SELECT table_schema || '.' || table_name, array_agg(column_name::text ORDER BY ordinal_position)"
        " FROM information_schema.columns WHERE table_schema ~ '_api$' GROUP BY 1"
    ).fetchall()
    for view, names in views:
        assert names == columns[view], view
    assert {contract for contract in columns if "(" not in contract} == {view for view, _ in views}  # all built


def test_the_api_functions_take_the_arguments_and_return_the_columns_of_the_catalogue(db: psycopg.Connection) -> None:
    contracts = {
        contract.split("(")[0]: (contract.removesuffix(")").split("(")[1].split(", "), names)
        for contract, _, names, _ in ROWS
        if "(" in contract
    }
    functions = db.execute(
        "SELECT n.nspname || '.' || p.proname, array_agg(a.name ORDER BY a.n) FILTER (WHERE a.mode = 'i'),"
        " array_agg(a.name ORDER BY a.n) FILTER (WHERE a.mode = 't')"
        " FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace,"
        " unnest(p.proargnames, p.proargmodes) WITH ORDINALITY a(name, mode, n) WHERE n.nspname ~ '_api$' GROUP BY 1"
    )
    assert {function: (given, returned) for function, given, returned in functions} == contracts


def test_the_routines_file_holds_the_live_body_of_every_function(db: psycopg.Connection) -> None:
    """`deploy/postgres/routines.sql` is each function as the migrations leave it, so that its live body is read in one
    place, not across the files that replaced it. A stale file is written anew here, and the test fails until it is
    committed."""
    bodies = db.execute(
        "SELECT pg_get_functiondef(p.oid) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
        " WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'"
        " AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')"  # an extension's
        " ORDER BY n.nspname, p.proname, pg_get_function_identity_arguments(p.oid)"
    ).fetchall()
    header = "-- Generated by tests/test_database.py from a database migrated to the last file; never applied.\n"
    live = (header + "".join(f"\n{body.strip()};\n" for (body,) in bodies)).replace("\r\n", "\n")  # a CRLF checkout's
    if not ROUTINES.exists() or ROUTINES.read_text(encoding="utf-8").replace("\r\n", "\n") != live:
        ROUTINES.write_text(live, encoding="utf-8", newline="\n")
        pytest.fail(f"{ROUTINES.relative_to(ROOT)} was stale and is written anew: commit it")


def test_the_tables_that_grow_with_a_corpus_are_partitioned_by_it_with_one_default_partition(
    db: psycopg.Connection,
) -> None:
    partitioned = sorted(
        db.execute(
            "SELECT t.partrelid::regclass::text, t.partstrat, a.attname, array_agg(pg_get_expr(c.relpartbound, c.oid))"
            " FROM pg_partitioned_table t JOIN pg_attribute a ON (a.attrelid, a.attnum) = (t.partrelid, t.partattrs[0])"
            " JOIN pg_inherits i ON i.inhparent = t.partrelid JOIN pg_class c ON c.oid = i.inhrelid GROUP BY 1, 2, 3"
        ).fetchall()
    )
    tables = [
        "entity.links",
        "graph.chunk_concepts",
        "graph.chunk_entities",
        "ingestion.chunk_vectors",
        "ingestion.chunk_windows",
        "ingestion.chunks",
    ]
    assert partitioned == [(table, "l", "corpus_id", ["DEFAULT"]) for table in tables]
