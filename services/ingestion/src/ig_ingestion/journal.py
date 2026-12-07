"""The journal import (02 ING-13, §7.6): the prototype's reference corpus, sealed in its eight recorded batches.

    python -m ig_ingestion.journal <corpus_id> <fixture>

`<fixture>` is the text-free fixture (`fixtures/reference`): the vectors, the document and batch boundaries, and the
journal's checksums. Alone, it gives each chunk a placeholder text and each document an opaque name; where
`IG_REFERENCE_JOURNAL` names the journal's directory, the journal's own texts and titles, once its files match the
checksums. `IG_DATABASE_URL` connects as role `ingestion`. The corpus binds the parity profiles of `profiles.json` (or,
from a caller of `load`, another chunking and embedding profile set) and holds no other document. Each batch not
sealed yet is one transaction under the corpus's seal lock: a second run changes nothing, and a stopped one is
completed.
"""

import argparse
import dataclasses
import hashlib
import itertools
import json
import sys
from importlib.resources import files
from pathlib import Path
from typing import Any

import numpy as np
import psycopg
from ig_common import placeholder_text, settings
from psycopg.types.json import Jsonb

from ig_ingestion.sealing import LOCK, seal

PROFILES = files("ig_ingestion").joinpath("profiles.json")  # the parity profiles: the reference run's
PARITY: list[dict[str, Any]] = json.loads(PROFILES.read_text(encoding="utf-8"))
SEPARATOR = "\n\n"  # between the chunk texts of an imported version's one section

# One statement a document: its chunks, then their vectors as text, each value the repr of a float32 widened to a
# float64, which pgvector's `strtof` reads back as the same float32.
CHUNKS = """
WITH added AS (
    INSERT INTO ingestion.chunks (corpus_id, document_id, document_version, chunking_profile, ordinal, section_id, text,
                                  char_start, char_end)
    SELECT %(corpus)s, %(document)s, 1, %(chunking)s, n - 1, %(section)s, text, start, start + char_length(text)
    FROM unnest(%(texts)s::text[], %(starts)s::integer[]) WITH ORDINALITY u(text, start, n)
    RETURNING chunk_id, ordinal
)
INSERT INTO ingestion.chunk_vectors (corpus_id, chunk_id, embedding_profile, vector)
SELECT %(corpus)s, chunk_id, %(embedding)s, (%(vectors)s::text[])[ordinal + 1]::public.vector FROM added
"""
COUNTS = "SELECT coalesce(array_agg(chunks_added ORDER BY batch_seq), '{}') FROM ingestion.batches WHERE corpus_id = %s"


@dataclasses.dataclass(frozen=True)
class Source:
    """The corpus in journal order: a text and a vector a row; a name a document (its `external_id` and title)."""

    names: list[str]
    texts: list[str]
    vectors: np.ndarray
    document_ends: list[int]
    batch_ends: list[int]


def fixture(directory: Path) -> Source:
    recorded = json.loads((directory / "fixture.json").read_text(encoding="utf-8"))
    vectors = np.load(directory / "vectors.npy")
    names = [f"document-{n:02d}" for n in range(1, len(recorded["document_ends"]) + 1)]
    texts = [placeholder_text(row) for row in range(len(vectors))]
    return Source(names, texts, vectors, recorded["document_ends"], recorded["batch_ends"])


def journal(fixture_directory: Path, directory: Path) -> Source:
    """The texts and titles of the journal the fixture was captured from, as its checksums show; the vectors stay the
    fixture's, which the parity tests pin to the same checksum."""
    base = fixture(fixture_directory)
    recorded = json.loads((fixture_directory / "fixture.json").read_text(encoding="utf-8"))["journal_sha256"]
    for name, expected in recorded.items():
        if hashlib.sha256((directory / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"{name}: SHA-256 differs from the fixture's journal")
    with (directory / "chunks.jsonl").open(encoding="utf-8") as lines:
        rows = [json.loads(line) for line in lines]
    names = [rows[end - 1]["article"] for end in base.document_ends]  # the title; its secondary label is not kept
    return dataclasses.replace(base, names=names, texts=[row["text"] for row in rows])


def _register(
    conn: psycopg.Connection, corpus_id: str, profiles: dict[str, str], name: str, texts: list[str], vectors: np.ndarray
) -> None:
    """A ready document whose version's content is its one section: the chunk texts joined (02 §7.6)."""
    [(document,)] = conn.execute(
        "INSERT INTO ingestion.documents (corpus_id, external_id, title, current_version)"
        " VALUES (%s, %s, %s, 1) RETURNING document_id",
        (corpus_id, name, name),
    ).fetchall()
    text = SEPARATOR.join(texts)
    content = text.encode()
    conn.execute(
        "INSERT INTO ingestion.document_versions (document_id, document_version, content_hash, byte_size, state,"
        " chunking_profile, embedding_profile, ready_at) VALUES (%s, 1, %s, %s, 'ready', %s, %s, now())",
        (document, hashlib.sha256(content).hexdigest(), len(content), profiles["chunking"], profiles["embedding"]),
    )
    [(section,)] = conn.execute(
        "INSERT INTO ingestion.sections (document_id, document_version, chunking_profile, section_ordinal, text,"
        " char_start, char_end) VALUES (%s, 1, %s, 0, %s, 0, %s) RETURNING section_id",
        (document, profiles["chunking"], text, len(text)),
    ).fetchall()
    conn.execute(
        CHUNKS,
        {
            "corpus": corpus_id,
            "document": document,
            "chunking": profiles["chunking"],
            "embedding": profiles["embedding"],
            "section": section,
            "texts": texts,
            "starts": list(itertools.accumulate((len(t) + len(SEPARATOR) for t in texts[:-1]), initial=0)),
            "vectors": [str(vector.tolist()) for vector in vectors],
        },
    )


def _imported(
    conn: psycopg.Connection, corpus_id: str, profiles: dict[str, str], names: list[str], sizes: list[int]
) -> int:
    """How many of the journal's batches `corpus_id` has sealed; refuses a corpus that does not bind `profiles`, holds
    another document, or has batches other than the journal's first ones, chunk for chunk."""
    query = "SELECT kind, profile_id FROM pipeline_api.corpus_profiles_v1 WHERE corpus_id = %s AND kind = ANY(%s)"
    if dict(conn.execute(query, (corpus_id, list(profiles))).fetchall()) != profiles:
        raise ValueError(
            "bind the profiles alongside the corpus's other profiles (PUT unbinds the kinds it does not list):"
            f" PUT /v1/corpora/{corpus_id} with {json.dumps(profiles)}"
        )
    query = "SELECT count(*) FROM ingestion.documents WHERE corpus_id = %s AND external_id <> ALL(%s)"
    if conn.execute(query, (corpus_id, names)).fetchall()[0][0]:
        raise ValueError(f"corpus {corpus_id} holds other documents")
    [(counts,)] = conn.execute(COUNTS, (corpus_id,)).fetchall()
    if counts != sizes[: len(counts)]:
        raise ValueError(f"corpus {corpus_id} has batches of {counts} chunks, the journal {sizes}")
    return len(counts)


def load(
    conn: psycopg.Connection, corpus_id: str, source: Source, profile_set: list[dict[str, Any]] = PARITY
) -> list[int]:
    """Registers and seals the batches of `source` that `corpus_id` has not sealed; their numbers. `profile_set` is the
    chunking and embedding profiles the corpus binds. `conn` is an autocommit connection of role `ingestion`. A batch
    is one transaction under the corpus's seal lock: the corpus checked, the batch registered and sealed, the corpus
    checked again. A stopped run leaves nothing pending for another seal to cut, and a batch other than the journal's
    is never committed."""
    query = "SELECT pipeline.register_profile(%s, %s, %s)"
    profiles = {
        p["kind"]: conn.execute(query, (p["kind"], p["name"], Jsonb(p["config"]))).fetchall()[0][0] for p in profile_set
    }
    [(name, dimensions)] = [(p["name"], p["config"]["dimensions"]) for p in profile_set if p["kind"] == "embedding"]
    if source.vectors.shape[1] != dimensions:  # the writer checks the length (plan decision 9)
        raise ValueError(f"the vectors have {source.vectors.shape[1]} dimensions, the {name} profile {dimensions}")
    documents = list(zip(source.names, itertools.pairwise([0, *source.document_ends]), strict=True))
    batches = list(itertools.pairwise([0, *source.batch_ends]))
    sizes = [last - first for first, last in batches]
    added = []
    for seq, (first, last) in enumerate(batches, 1):
        with conn.transaction():
            conn.execute(f"SELECT pg_advisory_xact_lock({LOCK})", (corpus_id,))  # the corpus holds still until commit
            if _imported(conn, corpus_id, profiles, source.names, sizes) >= seq:
                continue
            for name, (start, end) in documents:
                if first <= start and end <= last:
                    _register(conn, corpus_id, profiles, name, source.texts[start:end], source.vectors[start:end])
            seal(conn, corpus_id)
            _imported(conn, corpus_id, profiles, source.names, sizes)
        added.append(seq)
    return added


class Settings(settings.Settings):
    database_url: settings.Secret
    reference_journal: str = ""  # the journal's directory: its texts and titles instead of the placeholders


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("corpus_id")
    parser.add_argument("fixture", type=Path, help="the text-free fixture's directory")
    args = parser.parse_args()
    config = settings.load(Settings)
    try:
        if config.reference_journal:
            source, text = journal(args.fixture, Path(config.reference_journal)), "journal"
        else:
            source, text = fixture(args.fixture), "placeholders"
        with psycopg.connect(config.database_url, autocommit=True) as conn:
            sealed = load(conn, args.corpus_id, source)
    except (OSError, ValueError) as error:
        sys.exit(str(error))
    print(json.dumps({"corpus_id": args.corpus_id, "text": text, "sealed": sealed}))


if __name__ == "__main__":
    main()
