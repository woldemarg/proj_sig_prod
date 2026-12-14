"""The mention import (03 §5, PL-26): mentions recorded elsewhere enter `entity.mentions` under the service's parity
extractor profile, without a model and without a corpus.

    python -m ig_entity.mentions <fixture>

Run it before the journal import (`ig_ingestion.journal`) of a corpus that binds the parity extractor, not `stub`,
so that the `entity.extract` job of each sealed batch finds every text extracted. `<fixture>` is the text-free fixture
(`fixtures/reference`): per chunk, form ordinals with label and score, stored under the chunk's placeholder text with
placeholder surfaces. Where `IG_REFERENCE_JOURNAL` names the journal's directory, its chunk texts and mention cache
instead, once both files match the fixtures' checksums: the cache keys a text by the first 16 hexadecimal digits of
its SHA-1. Either way the source must be made with the profile's model, labels, threshold and library version, every
text must have a row, offsets are null, and a second run changes nothing. `IG_DATABASE_URL` connects as role `entity`.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import psycopg
from ig_common import placeholder_text, settings
from ig_common.profiles import profile_set, register
from psycopg.types.json import Jsonb

Rows = list[list[Any]]  # [surface, label, score] per canonical form of a text
PROFILES = profile_set("ig_entity")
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


def read_cache(data: bytes) -> tuple[dict[str, Any], dict[str, Rows]]:
    """A cache file's header and its rows by key."""
    header, *rows = (json.loads(line) for line in data.decode("utf-8").splitlines() if line.strip())
    return header, {row["id"]: row["mentions"] for row in rows}


def from_cache(texts: list[str], rows: dict[str, Rows]) -> dict[str, Rows]:
    """The cache's rows of `texts`, by text; refuses a text without a row."""
    if missing := sum(key(text) not in rows for text in set(texts)):
        raise ValueError(f"{missing} texts have no row in the mention cache")
    return {text: rows[key(text)] for text in texts}


def from_fixture(chunks: list[list[list[Any]]]) -> dict[str, Rows]:
    """The fixture's rows by the placeholder text of their chunk."""
    return {
        placeholder_text(row): [[placeholder(ordinal), label, score] for ordinal, label, score in chunk]
        for row, chunk in enumerate(chunks)
    }


def parity(conn: psycopg.Connection) -> tuple[str, dict[str, Any]]:
    """The parity extractor profile's id and configuration, registered as the entity process registers its set."""
    [found] = [
        (profile_id, p["config"])
        for p, profile_id in zip(PROFILES, register(conn, "ig_entity"), strict=True)
        if (p["kind"], p["name"]) == ("extractor", "parity")
    ]
    return found


def load(conn: psycopg.Connection, header: dict[str, Any], mentions: dict[str, Rows]) -> int:
    """Stores `mentions` (rows by text), made as `header` says, under the parity extractor profile, which it registers;
    the number of texts stored, 0 when they all were. Refuses a source made otherwise than the profile says."""
    profile_id, config = parity(conn)
    made = {"model": config["models"]["default"]["name"], "labels": config["labels"], "threshold": config["threshold"]}
    if (header.get("config"), header.get("gliner")) != (made, config["library"]["version"]):
        raise ValueError(f"the mentions were made otherwise than the profile {profile_id} says: {header}")
    hashes = [hashlib.sha256(text.encode("utf-8")).hexdigest() for text in mentions]  # as `ingestion.utf8_sha256`
    spans = [
        Jsonb([{"surface": s, "label": label, "score": score, "start": None, "end": None} for s, label, score in rows])
        for rows in mentions.values()
    ]
    return conn.execute(INSERT, (profile_id, hashes, spans)).rowcount


class Settings(settings.Settings):
    database_url: settings.Secret
    reference_journal: str = ""  # the journal's directory: its texts and mention cache instead of the fixture's


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("fixture", type=Path, help="the text-free fixture's directory")
    args = parser.parse_args()
    config = settings.load(Settings)
    try:
        recorded = json.loads((args.fixture / "mentions.json").read_text(encoding="utf-8"))
        if config.reference_journal:
            journal = Path(config.reference_journal)
            expected = json.loads((args.fixture / "fixture.json").read_text(encoding="utf-8"))["journal_sha256"]
            chunks, cache = (journal / "chunks.jsonl").read_bytes(), (journal / "mentions.jsonl").read_bytes()
            for name, data, sha256 in (
                ("chunks.jsonl", chunks, expected["chunks.jsonl"]),
                ("mentions.jsonl", cache, recorded["cache"]["sha256"]),
            ):
                if hashlib.sha256(data).hexdigest() != sha256:
                    raise ValueError(f"{name}: SHA-256 differs from the fixtures'")
            header, rows = read_cache(cache)
            texts = [json.loads(line)["text"] for line in chunks.decode("utf-8").splitlines()]
            mentions, origin = from_cache(texts, rows), "journal"
        else:
            header, mentions, origin = recorded["cache"]["header"], from_fixture(recorded["chunks"]), "placeholders"
        with psycopg.connect(config.database_url, autocommit=True) as conn, conn.transaction():
            stored = load(conn, header, mentions)
    except (OSError, ValueError) as error:
        sys.exit(str(error))
    print(json.dumps({"mentions": origin, "texts": len(mentions), "texts_stored": stored}))


if __name__ == "__main__":
    main()
