"""The mention import (03 §5, PL-26; plan WP3.3): the prototype's cache format on a generated journal, the text-free
fixture of the reference corpus, and the journal's own cache where `IG_REFERENCE_JOURNAL` names a local copy. The
import needs no corpus; a corpus imported afterwards finds its texts' mentions through `text_hash`."""

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import psycopg
import pytest
from ig_common.forms import canon
from ig_entity import mentions
from ig_ingestion import journal
from ingestiontest import bind_parity
from pgtest import connect, needs_database, rows

pytestmark = needs_database

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "reference"
JOURNAL = os.environ.get("IG_REFERENCE_JOURNAL", "")
TEXTS = ["Ada Ito met Bo Lund.", "Bo Lund left Cara.", "Ada Ito met Bo Lund.", "Nothing named here."]
[PARITY] = [p for p in mentions.PROFILES if p["name"] == "parity"]
REACHED = """
SELECT m.spans, m.extractor_profile FROM ingestion.chunks c LEFT JOIN entity.mentions m USING (text_hash)
ORDER BY c.chunk_id
"""


def header(threshold: float = 0.5, library: str = "0.2.29") -> dict[str, Any]:
    made = {"model": PARITY["config"]["models"]["default"]["name"], "labels": PARITY["config"]["labels"]}
    return {"config": made | {"threshold": threshold}, "gliner": library}


def write_cache(path: Path, head: dict[str, Any], texts: list[str]) -> Path:
    """A cache in the prototype's format: the header, a row per distinct text (the last without mentions), a stale
    row."""
    found = {mentions.key(text): [[word, "person", 0.9] for word in text.split()[:2]] for text in texts}
    found[mentions.key(texts[-1])] = []
    lines = [head, *({"id": key, "mentions": value} for key, value in found.items()), {"id": "0" * 16, "mentions": []}]
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return path


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def generated_journal(tmp_path: Path, texts: list[str]) -> tuple[Path, Path]:
    """A journal of `texts` with its mention cache, and a fixture directory that holds their checksums."""
    directory, fixture = tmp_path / "journal", tmp_path / "fixture"
    directory.mkdir(parents=True)
    fixture.mkdir()
    chunks = directory / "chunks.jsonl"
    chunks.write_text("".join(json.dumps({"text": text}) + "\n" for text in texts), encoding="utf-8")
    cache = write_cache(directory / "mentions.jsonl", header(), texts)
    (fixture / "fixture.json").write_text(json.dumps({"journal_sha256": {"chunks.jsonl": sha256(chunks)}}))
    (fixture / "mentions.json").write_text(json.dumps({"cache": {"sha256": sha256(cache)}}))
    return directory, fixture


def imported(
    url: str, fixture: Path, directory: Path | None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> dict[str, Any]:
    """`python -m ig_entity.mentions <fixture>` as role `entity`, with the journal `directory` or none; its output."""
    monkeypatch.setenv("IG_DATABASE_URL", psycopg.conninfo.make_conninfo(url, options="-c role=entity"))
    if directory is None:
        monkeypatch.delenv("IG_REFERENCE_JOURNAL", raising=False)
    else:
        monkeypatch.setenv("IG_REFERENCE_JOURNAL", str(directory))
    monkeypatch.setattr("sys.argv", ["mentions", str(fixture)])
    mentions.main()
    output: dict[str, Any] = json.loads(capsys.readouterr().out)
    return output


def corpus(url: str, source: journal.Source) -> None:
    """Corpus `c` with the chunks of `source`, sealed."""
    bind_parity(url)
    with connect(url, "ingestion") as conn:
        journal.load(conn, "c", source)


def generated(texts: list[str]) -> journal.Source:
    vectors = np.random.default_rng(0).standard_normal((len(texts), 384)).astype(np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    return journal.Source(["d"], texts, vectors, [len(texts)], [len(texts)])


def stored(url: str) -> list[tuple[Any, ...]]:
    return rows(url, "SELECT text_hash, extractor_profile, spans, lang, truncated FROM entity.mentions ORDER BY 1")


def test_a_journal_s_cache_reaches_every_chunk_once_with_null_offsets_and_a_second_run_changes_nothing(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    directory, fixture = generated_journal(tmp_path, TEXTS)
    assert imported(url, fixture, directory, monkeypatch, capsys) == {
        "mentions": "journal",
        "texts": 3,
        "texts_stored": 3,
    }
    first = stored(url)
    assert imported(url, fixture, directory, monkeypatch, capsys)["texts_stored"] == 0
    assert stored(url) == first
    corpus(url, generated(TEXTS))  # the corpus comes after its mentions, as a sealed batch's extraction needs
    [(parity,)] = rows(
        url, "SELECT profile_id FROM pipeline_api.profiles_v1 WHERE config = %s::jsonb", json.dumps(PARITY["config"])
    )
    reached = rows(url, REACHED)
    assert {profile for _, profile in reached} == {parity}
    assert reached[0][0] == [
        {"surface": "Ada", "label": "person", "score": 0.9, "start": None, "end": None},
        {"surface": "Ito", "label": "person", "score": 0.9, "start": None, "end": None},
    ]
    assert reached[3][0] == []  # a text without mentions has its row (03 §7.2 step 5)
    assert {(lang, truncated) for _, _, _, lang, truncated in first} == {(None, False)}


def test_a_source_made_otherwise_or_without_a_text_or_unlike_its_checksums_is_refused(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    directory, _ = generated_journal(tmp_path, TEXTS)
    _, found = mentions.read_cache((directory / "mentions.jsonl").read_bytes())
    with connect(url, "entity") as conn:
        for made in (header(threshold=0.7), header(library="0.2.30")):
            with pytest.raises(ValueError, match="made otherwise than the profile"):
                mentions.load(conn, made, mentions.from_cache(TEXTS, found))
    del found[mentions.key(TEXTS[1])]
    with pytest.raises(ValueError, match="1 texts have no row in the mention cache"):
        mentions.from_cache(TEXTS, found)
    for name in ("chunks.jsonl", "mentions.jsonl"):
        directory, fixture = generated_journal(tmp_path / name, TEXTS)
        with (directory / name).open("a", encoding="utf-8") as tampered:
            tampered.write("\n")
        with pytest.raises(SystemExit, match=f"{name}: SHA-256 differs from the fixtures'"):
            imported(url, fixture, directory, monkeypatch, capsys)
    assert stored(url) == []


def test_the_fixture_gives_each_chunk_of_the_reference_corpus_its_forms(
    url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    recorded = json.loads((FIXTURE / "mentions.json").read_text(encoding="utf-8"))
    output = imported(url, FIXTURE, None, monkeypatch, capsys)
    assert output == {"mentions": "placeholders", "texts": 3115, "texts_stored": 3115}
    corpus(url, journal.fixture(FIXTURE))
    forms = [[canon(span["surface"]) for span in spans] for spans, _ in rows(url, REACHED)]
    assert forms == [[mentions.placeholder(ordinal) for ordinal, _, _ in chunk] for chunk in recorded["chunks"]]
    assert len({form for chunk in forms for form in chunk}) == recorded["forms"] == 2396


@pytest.mark.skipif(not JOURNAL, reason="IG_REFERENCE_JOURNAL is not set: the texts are local only")
def test_the_journal_cache_reaches_every_chunk_and_numbers_its_forms_as_the_fixture(
    url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    output = imported(url, FIXTURE, Path(JOURNAL), monkeypatch, capsys)
    assert output == {"mentions": "journal", "texts": 3102, "texts_stored": 3102}
    corpus(url, journal.journal(FIXTURE, Path(JOURNAL)))
    ordinal: dict[str, int] = {}
    numbered = [
        [ordinal.setdefault(canon(span["surface"]), len(ordinal)) for span in spans] for spans, _ in rows(url, REACHED)
    ]
    recorded = json.loads((FIXTURE / "mentions.json").read_text(encoding="utf-8"))["chunks"]
    assert numbered == [[number for number, _, _ in chunk] for chunk in recorded]


def test_the_fixture_s_rows_reach_no_chunk_of_real_texts(url: str) -> None:
    recorded = json.loads((FIXTURE / "mentions.json").read_text(encoding="utf-8"))
    with connect(url, "entity") as conn:
        assert mentions.load(conn, recorded["cache"]["header"], mentions.from_fixture(recorded["chunks"])) == 3115
    corpus(url, generated(TEXTS))  # each row is keyed by its placeholder text, never by a position
    assert {spans for spans, _ in rows(url, REACHED)} == {None}
