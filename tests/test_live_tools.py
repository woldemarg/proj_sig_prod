"""The live corpus's tools (plan WP9.7, decisions 28 and 30; `tools/live/live.py`): the factor of the growth sweep and
its choice, and the host extraction's round trip on generated texts: the sealed texts without a mention row, a cache
in the prototype's format, its import (every text a row, a second run storing nothing, a cache made otherwise or
missing a text refused)."""

import json
from pathlib import Path

import live
import psycopg
import pytest
from entitytest import generated
from ig_entity import mentions
from ig_ingestion import journal
from ingestiontest import add, bind_parity
from pgtest import connect, needs_database, rows
from pipelinetest import bind

TEXTS = ["Ada Ito met Bo Lund.", "Bo Lund left Cara.", "Ada Ito met Bo Lund.", "Nothing named here."]
[PARITY] = [p["config"] for p in mentions.PROFILES if p["name"] == "parity"]
GROWTH = live.profile(live.ROOT / "services" / "graph" / "src" / "ig_graph" / "profiles.json", "growth", "parity")


def test_a_factor_scales_the_cosine_distance_of_the_cosine_scale_values_only() -> None:
    config = GROWTH["config"]
    assert live.scaled(config, 1.0) == config
    half = live.scaled(config, 0.5)
    assert {name: half[name] for name in live.SCALED} == {
        "min_assign_threshold": 0.65,
        "max_assign_threshold": 0.725,
        "soft_merge_low": 0.775,
        "min_activation_alignment": 0.6,
        "related_to_min_weight": 0.575,
    }
    assert {k: v for k, v in half.items() if k not in live.SCALED} == {
        k: v for k, v in config.items() if k not in live.SCALED
    }
    assert half["min_assign_threshold"] < half["max_assign_threshold"] < half["soft_merge_low"] < 1  # order kept
    qwen3 = live.profile(live.ROOT / "tools" / "live" / "profiles.json", "growth", "qwen3")
    assert qwen3["config"] == live.scaled(config, 0.9)  # the sweep's choice (docs/reports/stage9-live-profile.md)


def test_the_factor_chosen_is_the_nearest_concept_count_that_leaves_a_related_pair() -> None:
    rows = [
        {"factor": 0.4, "concepts": 380, "related_pairs": 0},  # nearest, but no related pair: out
        {"factor": 0.5, "concepts": 395, "related_pairs": 12},
        {"factor": 0.6, "concepts": 379, "related_pairs": 40},  # as near as 0.5: the lower factor wins
        {"factor": 0.7, "concepts": 600, "related_pairs": 90},
    ]
    assert live.choose(rows, 387)["factor"] == 0.5
    assert live.choose(rows[2:], 387)["factor"] == 0.6


@needs_database
def test_the_host_extraction_round_trip_gives_every_sealed_text_a_row_once(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bind_parity(url)
    bind(url, "c", "parity", extractor=PARITY)
    with connect(url, "ingestion") as conn:
        journal.load(conn, "c", generated([TEXTS[:2], TEXTS[2:]]))
        add(conn, "pending", [0], texts=["Not sealed yet."])  # a chunk of no batch: not listed
    monkeypatch.setenv("IG_DATABASE_URL", psycopg.conninfo.make_conninfo(url, options="-c role=entity"))
    texts, cache = tmp_path / "texts.jsonl", tmp_path / "cache.jsonl"

    def run(command: str, *args: str) -> dict[str, int]:
        monkeypatch.setattr("sys.argv", ["live.py", command, *args])
        assert live.main() == 0
        found: dict[str, int] = json.loads(capsys.readouterr().out)
        return found

    assert run("texts", "c", str(texts))["texts"] == 3  # both sealed batches, each text once
    assert sorted(live.read_texts(texts)) == sorted(set(TEXTS))
    spans = {text: [{"surface": text.split()[0], "label": "person", "score": 0.9}] for text in live.read_texts(texts)}
    live.write_cache(cache, live.header(PARITY, PARITY["library"]["version"]), {**spans, TEXTS[3]: []})

    for refused, message in (
        (live.header(PARITY | {"threshold": 0.3}, PARITY["library"]["version"]), "made otherwise than the profile"),
        (live.header(PARITY, "0.0.1"), "made otherwise than the profile"),
    ):
        live.write_cache(tmp_path / "other.jsonl", refused, spans)
        with pytest.raises(SystemExit, match=message):
            run("import", str(texts), str(tmp_path / "other.jsonl"))
    live.write_cache(tmp_path / "short.jsonl", live.header(PARITY, PARITY["library"]["version"]), {TEXTS[0]: []})
    with pytest.raises(SystemExit, match="2 texts have no row"):
        run("import", str(texts), str(tmp_path / "short.jsonl"))
    assert rows(url, "SELECT count(*) FROM entity.mentions") == [(0,)]

    assert run("import", str(texts), str(cache)) == {"texts": 3, "rows_found": 3, "stored": 3}
    stored = rows(url, "SELECT text_hash, spans FROM entity.mentions ORDER BY 1")
    assert run("import", str(texts), str(cache))["stored"] == 0  # a second run changes nothing
    assert rows(url, "SELECT text_hash, spans FROM entity.mentions ORDER BY 1") == stored
    assert run("texts", "c", str(texts))["texts"] == 0  # every sealed text has its row
    reached = rows(url, "SELECT m.spans FROM ingestion.chunks c JOIN entity.mentions m USING (text_hash)")
    assert len(reached) == len(TEXTS)
    assert {"surface": "Bo", "label": "person", "score": 0.9, "start": None, "end": None} in [
        s for (r,) in reached for s in r
    ]


@needs_database
def test_a_corpus_that_does_not_bind_the_parity_extractor_is_refused(
    url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bind(url, "c", "stub", extractor=[p["config"] for p in mentions.PROFILES if p["name"] == "stub"][0])
    monkeypatch.setenv("IG_DATABASE_URL", psycopg.conninfo.make_conninfo(url, options="-c role=entity"))
    with pytest.raises(SystemExit, match="does not bind the parity extractor"):
        live.texts("c", tmp_path / "texts.jsonl")
