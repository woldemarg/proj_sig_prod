"""The mention import (03 §5, PL-26): mentions recorded elsewhere enter `entity.mentions` under the corpus's bound
`extractor` profile, without a model.

    python -m ig_entity.mentions <corpus_id> <fixture>

`<fixture>` is the text-free fixture (`fixtures/reference`): per chunk, form ordinals with label and score, imported
under placeholder surfaces. Where `IG_REFERENCE_JOURNAL` names the journal's directory, its mention cache instead,
once the file matches the fixture's checksum: the cache keys a text by the first 16 hexadecimal digits of its SHA-1,
so its rows reach the corpus's chunks through their texts. Either way the source's configuration must be the bound
profile's, every chunk of the corpus must have a row, offsets are null, and a second run changes nothing.
`IG_DATABASE_URL` connects as role `entity`.
"""

import argparse
import hashlib
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
from ig_common import settings
from psycopg.types.json import Jsonb

Rows = list[list[Any]]  # [surface, label, score] per canonical form of a text
Source = Callable[[list[str]], list[Rows | None]]  # the rows of each text of the corpus, None for a text without

PROFILE = """
SELECT p.profile_id, p.config FROM pipeline_api.corpus_profiles_v1 b JOIN pipeline_api.profiles_v1 p USING (profile_id)
WHERE b.corpus_id = %s AND b.kind = 'extractor'
"""
CHUNKS = "SELECT text, text_hash FROM ingestion_api.chunks_v1 WHERE corpus_id = %s ORDER BY chunk_id"
INSERT = """
INSERT INTO entity.mentions (text_hash, extractor_profile, spans)
SELECT text_hash, %s, spans FROM unnest(%s::text[], %s::jsonb[]) u(text_hash, spans)
ON CONFLICT DO NOTHING
"""


def key(text: str) -> str:
    """The prototype's cache key of a text."""
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def placeholder(ordinal: int) -> str:
    """The surface of a fixture's form: its own canonical and word form, longer than two characters, not a number."""
    return f"form{ordinal:05d}"


def read_cache(path: Path) -> tuple[dict[str, Any], dict[str, Rows]]:
    """The cache file's header and its rows by key."""
    header, *rows = (json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
    return header, {row["id"]: row["mentions"] for row in rows}


def from_cache(rows: dict[str, Rows]) -> Source:
    return lambda texts: [rows.get(key(text)) for text in texts]


def from_fixture(chunks: list[list[list[Any]]]) -> Source:
    def rows(texts: list[str]) -> list[Rows | None]:
        if len(texts) != len(chunks):
            raise ValueError(f"the corpus has {len(texts)} chunks, the fixture {len(chunks)}")
        return [[[placeholder(ordinal), label, score] for ordinal, label, score in chunk] for chunk in chunks]

    return rows


def load(conn: psycopg.Connection, corpus_id: str, header: dict[str, Any], source: Source) -> int:
    """Stores the mentions of every chunk of `corpus_id` from `source`, made under `header["config"]`; the number of
    texts stored, 0 when they all were. Refuses a source of another configuration than the bound profile's, or one
    that lacks a chunk."""
    with conn.transaction():
        bound = conn.execute(PROFILE, (corpus_id,)).fetchall()
        if not bound:
            raise ValueError(f"corpus {corpus_id} binds no extractor profile")
        [(profile_id, config)] = bound
        made = {
            "model": config["models"]["default"]["name"],
            "labels": config["labels"],
            "threshold": config["threshold"],
        }
        if header.get("config") != made:
            raise ValueError(f"the mentions were made with {header.get('config')}, the profile {profile_id} is {made}")
        chunks = conn.execute(CHUNKS, (corpus_id,)).fetchall()
        found = source([text for text, _ in chunks])
        if missing := sum(rows is None for rows in found):
            raise ValueError(f"{missing} chunks of corpus {corpus_id} have no mentions in the source")
        spans = {
            text_hash: [
                {"surface": s, "label": label, "score": score, "start": None, "end": None} for s, label, score in rows
            ]
            for (_, text_hash), rows in zip(chunks, found, strict=True)
            if rows is not None
        }
        cursor = conn.execute(INSERT, (profile_id, list(spans), [Jsonb(value) for value in spans.values()]))
        return cursor.rowcount


class Settings(settings.Settings):
    database_url: str
    reference_journal: str = ""  # the journal's directory: its mention cache instead of the fixture's ordinals


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("corpus_id")
    parser.add_argument("fixture", type=Path, help="the text-free fixture's directory")
    args = parser.parse_args()
    config = settings.load(Settings)
    try:
        recorded = json.loads((args.fixture / "mentions.json").read_text(encoding="utf-8"))
        if config.reference_journal:
            path = Path(config.reference_journal) / "mentions.jsonl"
            if hashlib.sha256(path.read_bytes()).hexdigest() != recorded["cache"]["sha256"]:
                raise ValueError(f"{path.name}: SHA-256 differs from the fixture's cache")
            header, rows = read_cache(path)
            source, origin = from_cache(rows), "journal"
        else:
            header, source, origin = recorded["cache"]["header"], from_fixture(recorded["chunks"]), "placeholders"
        with psycopg.connect(config.database_url, autocommit=True) as conn:
            stored = load(conn, args.corpus_id, header, source)
    except (OSError, ValueError) as error:
        sys.exit(str(error))
    print(json.dumps({"corpus_id": args.corpus_id, "mentions": origin, "texts_stored": stored}))


if __name__ == "__main__":
    main()
