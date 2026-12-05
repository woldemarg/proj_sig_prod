"""Forward-only migrations in one global order (11 §5.1): `IG_ADMIN_DATABASE_URL=... python -m ig_common.migrate`.

The files are `NNNN_<owner>_<slug>.sql` in one directory, applied in version order. An `admin` file runs as the
connecting role, a cluster administrator: it creates roles and schemas. Any other file runs as `<owner>_migrator`, the
role that owns that service's schemas. Each file is applied in one transaction with its row in
`public.schema_migrations`. An applied file never changes, and no file is added before the last applied one.
"""

import dataclasses
import hashlib
import logging
import re
from collections.abc import Mapping
from pathlib import Path

import psycopg
from psycopg import sql

from ig_common import logs, settings

NAME = re.compile(r"(\d{4})_([a-z]+)_[a-z0-9_]+\.sql")
LEDGER = """CREATE TABLE IF NOT EXISTS public.schema_migrations (
    version integer PRIMARY KEY, name text NOT NULL, sha256 text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now()
)"""
log = logging.getLogger("ig_common.migrate")


@dataclasses.dataclass(frozen=True)
class Migration:
    version: int
    name: str
    owner: str
    sql: bytes
    sha256: str


@dataclasses.dataclass(frozen=True)
class Settings:
    admin_database_url: str  # not the services' IG_DATABASE_URL: no service runs as the administrator (11 §6)
    migrations: str = "deploy/postgres/migrations"


def read(directory: Path) -> list[Migration]:
    """The directory's `.sql` files in version order; refuses a file outside the naming rule or a repeated version.

    The digest ignores line endings, so checkouts with CRLF and LF files agree on what was applied.
    """
    found: list[Migration] = []
    for path in sorted(directory.glob("*.sql")):  # four-digit versions: name order is version order
        match = NAME.fullmatch(path.name)
        if match is None:
            raise ValueError(f"{path.name}: a migration is named NNNN_<owner>_<slug>.sql")
        data = path.read_bytes()
        digest = hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()
        found.append(Migration(int(match[1]), path.name, match[2], data, digest))
        if len(found) > 1 and found[-2].version == found[-1].version:
            raise ValueError(f"{found[-2].name} and {path.name} share version {match[1]}")
    return found


def pending(files: list[Migration], applied: Mapping[int, tuple[str, str]]) -> list[Migration]:
    """The files not yet applied. `applied` maps a version to the name and SHA-256 recorded when it was applied."""
    on_disk = {m.version: m for m in files}
    for version, (name, sha256) in applied.items():
        current = on_disk.get(version)
        if current is None or current.name != name:
            raise ValueError(f"{name} was applied and is no longer in the directory")
        if current.sha256 != sha256:
            raise ValueError(f"{name} changed after it was applied; add a new migration instead")
    last = max(applied, default=0)
    new = [m for m in files if m.version not in applied]
    early = [m.name for m in new if m.version < last]
    if early:
        raise ValueError(f"{', '.join(early)} would run after a later version; renumber after {last:04d}")
    return new


def apply(conn: psycopg.Connection, directory: Path) -> list[str]:
    """Apply the pending files on an autocommit connection; returns their names."""
    conn.execute(LEDGER)
    rows = conn.execute("SELECT version, name, sha256 FROM public.schema_migrations").fetchall()
    todo = pending(read(directory), {version: (name, sha256) for version, name, sha256 in rows})
    for m in todo:
        with conn.transaction():
            conn.execute(
                "INSERT INTO public.schema_migrations (version, name, sha256) VALUES (%s, %s, %s)",
                (m.version, m.name, m.sha256),
            )
            if m.owner != "admin":
                conn.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(f"{m.owner}_migrator")))
            conn.execute(m.sql)
        log.info("applied %s", m.name)
    return [m.name for m in todo]


def main() -> None:
    config = settings.load(Settings)
    logs.configure("migrate")
    with psycopg.connect(config.admin_database_url, autocommit=True) as conn:
        apply(conn, Path(config.migrations))


if __name__ == "__main__":
    main()
