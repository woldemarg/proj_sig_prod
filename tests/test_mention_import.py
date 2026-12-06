"""The mention import (03 §5, PL-26; plan WP3.3): the prototype's cache format on generated texts, the text-free
fixture of the reference corpus, and the journal's own cache where `IG_REFERENCE_JOURNAL` names a local copy."""

import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import psycopg
import pytest
from ig_common.forms import canon
from ig_common.worker import register
from ig_entity import mentions
from ig_ingestion import journal
from ingestiontest import bind_parity
from pgtest import connect, needs_database, rows
from pipelinetest import bind

pytestmark = needs_database

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "reference"
JOURNAL = os.environ.get("IG_REFERENCE_JOURNAL", "")
TEXTS = ["Ada Ito met Bo Lund.", "Bo Lund left Cara.", "Ada Ito met Bo Lund.", "Nothing named here."]


def corpus(url: str, source: journal.Source) -> str:
    """Corpus `c` with the chunks of `source`, sealed, and the parity extractor bound; the profile's id."""
    bind_parity(url)
    with connect(url, "ingestion") as conn:
        journal.load(conn, "c", source)
    with connect(url, "entity") as conn:
        profile = register(conn, "ig_entity")[0]
    bind(url, extractor=profile)
    return profile


def generated(texts: list[str]) -> journal.Source:
    vectors = np.random.default_rng(0).standard_normal((len(texts), 384)).astype(np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    return journal.Source(["d"], texts, vectors, [len(texts)], [len(texts)])


def header(threshold: float = 0.5) -> dict[str, Any]:
    labels = ["person", "organization", "location", "event", "creative work", "product", "date"]
    return {"config": {"model": "knowledgator/gliner-bi-base-v2.0", "labels": labels, "threshold": threshold}}


def write_cache(path: Path, head: dict[str, Any], texts: list[str]) -> Path:
    """A cache in the prototype's format: the header, a row per distinct text, and a stale row."""
    found = {mentions.key(text): [[word, "person", 0.9] for word in text.split()[:2]] for text in texts}
    lines = [head, *({"id": key, "mentions": value} for key, value in found.items()), {"id": "0" * 16, "mentions": []}]
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return path


def stored(url: str) -> list[tuple[Any, ...]]:
    return rows(url, "SELECT text_hash, extractor_profile, spans, lang, truncated FROM entity.mentions ORDER BY 1")


def test_the_cache_import_stores_every_text_once_with_null_offsets_and_a_second_run_changes_nothing(
    url: str, tmp_path: Path
) -> None:
    profile = corpus(url, generated(TEXTS))
    head, found = mentions.read_cache(write_cache(tmp_path / "mentions.jsonl", header(), TEXTS))
    with connect(url, "entity") as conn:
        assert mentions.load(conn, "c", head, mentions.from_cache(found)) == 3  # three distinct texts
        first = stored(url)
        assert mentions.load(conn, "c", head, mentions.from_cache(found)) == 0
    assert stored(url) == first
    by_hash = {text_hash: spans for text_hash, _, spans, _, _ in first}
    [(text_hash,)] = rows(url, "SELECT text_hash FROM ingestion.chunks WHERE ordinal = 0")
    assert by_hash[text_hash] == [
        {"surface": "Ada", "label": "person", "score": 0.9, "start": None, "end": None},
        {"surface": "Ito", "label": "person", "score": 0.9, "start": None, "end": None},
    ]
    assert {(p, lang, truncated) for _, p, _, lang, truncated in first} == {(profile, None, False)}


def test_a_source_of_another_configuration_or_without_a_chunk_or_a_corpus_without_a_profile_is_refused(
    url: str, tmp_path: Path
) -> None:
    corpus(url, generated(TEXTS))
    _, found = mentions.read_cache(write_cache(tmp_path / "mentions.jsonl", header(), TEXTS))
    with connect(url, "entity") as conn:
        with pytest.raises(ValueError, match="made with"):
            mentions.load(conn, "c", header(0.7), mentions.from_cache(found))
        del found[mentions.key(TEXTS[1])]
        with pytest.raises(ValueError, match="1 chunks of corpus c have no mentions"):
            mentions.load(conn, "c", header(), mentions.from_cache(found))
        with pytest.raises(ValueError, match="the corpus has 4 chunks, the fixture 3"):
            mentions.load(conn, "c", header(), mentions.from_fixture([[], [], []]))
        with pytest.raises(ValueError, match="corpus other binds no extractor profile"):
            mentions.load(conn, "other", header(), mentions.from_cache(found))
    assert stored(url) == []


def test_the_fixture_gives_each_chunk_of_the_reference_corpus_its_forms_under_placeholders(url: str) -> None:
    recorded = json.loads((FIXTURE / "mentions.json").read_text(encoding="utf-8"))
    corpus(url, journal.fixture(FIXTURE))
    with connect(url, "entity") as conn:
        source = mentions.from_fixture(recorded["chunks"])
        assert mentions.load(conn, "c", recorded["cache"]["header"], source) == 3115
        assert mentions.load(conn, "c", recorded["cache"]["header"], source) == 0
    spans = rows(
        url,
        "SELECT m.spans FROM ingestion.chunks c JOIN entity.mentions m USING (text_hash) ORDER BY c.chunk_id",
    )
    forms = [[canon(span["surface"]) for span in chunk] for (chunk,) in spans]
    assert forms == [[mentions.placeholder(ordinal) for ordinal, _, _ in chunk] for chunk in recorded["chunks"]]
    assert len({form for chunk in forms for form in chunk}) == recorded["forms"] == 2396


@pytest.mark.skipif(not JOURNAL, reason="IG_REFERENCE_JOURNAL is not set: the texts are local only")
def test_the_journal_cache_reaches_every_chunk_and_numbers_its_forms_as_the_fixture(
    url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    corpus(url, journal.journal(FIXTURE, Path(JOURNAL)))
    monkeypatch.setenv("IG_DATABASE_URL", psycopg.conninfo.make_conninfo(url, options="-c role=entity"))
    monkeypatch.setattr("sys.argv", ["mentions", "c", str(FIXTURE)])
    mentions.main()
    assert json.loads(capsys.readouterr().out) == {"corpus_id": "c", "mentions": "journal", "texts_stored": 3102}
    spans = rows(
        url,
        "SELECT m.spans FROM ingestion.chunks c JOIN entity.mentions m USING (text_hash) ORDER BY c.chunk_id",
    )
    ordinal: dict[str, int] = {}
    numbered = [[ordinal.setdefault(canon(span["surface"]), len(ordinal)) for span in chunk] for (chunk,) in spans]
    recorded = json.loads((FIXTURE / "mentions.json").read_text(encoding="utf-8"))["chunks"]
    assert numbered == [[number for number, _, _ in chunk] for chunk in recorded]


def test_a_journal_cache_that_differs_from_the_fixtures_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    write_cache(tmp_path / "mentions.jsonl", header(), TEXTS)
    monkeypatch.setenv("IG_DATABASE_URL", "postgresql://entity@127.0.0.1:1/none")
    monkeypatch.setenv("IG_REFERENCE_JOURNAL", str(tmp_path))
    monkeypatch.setattr("sys.argv", ["mentions", "c", str(FIXTURE)])
    with pytest.raises(SystemExit, match="SHA-256 differs from the fixture's cache"):
        mentions.main()
