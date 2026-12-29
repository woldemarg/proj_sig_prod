"""The live profile sets (02 §3.2, 04 §3; PL-97): ingestion's and graph's `live.json`, registered at start beside
`profiles.json` under the ids the live tools registered, once; a registered profile that no corpus binds holds no
worker back."""

import json
import tomllib
from pathlib import Path
from typing import Any, cast

import pytest
from ig_common.profiles import profile_set, register
from ig_ingestion.worker import RoutesReady
from ingestiontest import Gateway, client_of
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import bind

ROOT = Path(__file__).resolve().parents[1]
SETS = [("ig_ingestion", "ingestion"), ("ig_graph", "graph"), ("ig_analytics", "analytics")]  # package, role
MULTILINGUAL = [  # #260's profiles: per embedder its growth profile centred by script, and their analytics profile
    "growth:qwen3-multilingual@5799069d212a",  # PL-131: centred on its run's current rows, N0 1,500, eps 0.015
    "growth:gemini-multilingual@3694a195137b",
    "analytics:multilingual@a93adc83efa7",  # with PL-124's share bound, PL-128's grain and PL-129's term at weight 0
]
IDS = {  # the ids under which the live tools registered these profiles (M-demo's live corpus), then the gemini pair,
    # then the chunking that the multilingual extractor reads whole, L3.1b's 960 / 128 (`chunking:probe-960` there)
    "ig_ingestion": [
        "embedding:live@fc80c26ee7e3",
        "embedding:qwen3@ca9b4ffcdd5b",
        "embedding:gemini@55c0ad726fd7",
        "chunking:multilingual@020910d65670",
        "windows:sentence@b83de222f820",
    ],
    "ig_graph": ["growth:qwen3@10e7da0c3853", "growth:gemini@37ae42aaede1", *MULTILINGUAL[:2]],
    "ig_analytics": MULTILINGUAL[2:],
}
EXTRACTORS = ["extractor:parity@f06b608d3e49", "extractor:multilingual@eb3f8d76eff5"]  # PL-127: without `date`


def started(url: str) -> dict[str, list[str]]:
    """What each service registers at its start, as its role: the ids of its sets."""
    ids = {}
    for package, role in SETS:
        with connect(url, role) as conn:
            ids[package] = register(conn, package)
    return ids


@needs_database
def test_each_live_set_has_the_ids_the_tools_registered_and_a_second_start_adds_nothing(url: str) -> None:
    first = started(url)
    assert {package: ids[len(profile_set(package)) :] for package, ids in first.items()} == IDS  # after profiles.json
    registered = rows(url, "SELECT profile_id, registered_by FROM pipeline.profiles ORDER BY 1")
    assert started(url) == first
    assert rows(url, "SELECT profile_id, registered_by FROM pipeline.profiles ORDER BY 1") == registered


def test_the_live_embeddings_are_the_parity_route_uncentred_the_gate_corpus_s_qwen3_and_the_gemini_route() -> None:
    [parity] = [p for p in profile_set("ig_ingestion") if p["kind"] == "embedding"]
    gate = json.loads((ROOT / "tools/retrieval/profiles.json").read_text(encoding="utf-8"))
    [qwen3] = [p for p in gate if p["kind"] == "embedding"]  # the gate corpus's tool keeps its own
    live, *others, gemini = [p for p in profile_set("ig_ingestion", "live.json") if p["kind"] == "embedding"]
    assert [live, *others] == [parity | {"name": "live", "config": parity["config"] | {"centring": "none"}}, qwen3]
    config = gemini["config"]
    route = json.loads((ROOT / "deploy/compose/gateway.gemini.json").read_text(encoding="utf-8"))["routes"][
        config["route"]
    ]
    assert gemini["name"] == "gemini" and (config["centring"], config["storage"]) == ("none", "full")
    assert [config[key] for key in ("expected_model", "dimensions", "normalise", "query_prefix", "passage_prefix")] == [
        route[key] for key in ("model", "dimensions", "normalize", "query_prefix", "passage_prefix")
    ]  # what the ingestion worker checks against the gateway's routes before it claims


def test_the_live_chunking_is_parity_s_cut_at_what_the_multilingual_extractor_reads_whole() -> None:
    [parity] = [p for p in profile_set("ig_ingestion") if p["kind"] == "chunking"]
    [live] = [p for p in profile_set("ig_ingestion", "live.json") if p["kind"] == "chunking"]
    [extractor] = [p["config"] for p in profile_set("ig_entity") if p["name"] == "multilingual"]
    size = {"chunk_size": extractor["max_chunk_chars"]}  # 960, with parity's overlap and separators (L3.1b)
    assert live == parity | {"name": "multilingual", "config": parity["config"] | size}


def test_the_live_windows_are_the_sentences_that_the_bench_chose() -> None:
    [windows] = [p for p in profile_set("ig_ingestion", "live.json") if p["kind"] == "windows"]
    of = json.loads((ROOT / "tools/agent/design.json").read_text(encoding="utf-8"))["narrow"]
    config = {"sentences": 1, "step": 1, "least": of["least"], "most": of["most"]}
    assert windows == {"kind": "windows", "name": "sentence", "config": config}


def test_the_multilingual_extractor_names_the_reference_s_labels_but_date_and_parity_keeps_all_seven() -> None:
    """PL-127: dates link unrelated topics most, so the live extractor leaves `date` out; `parity`'s labels are the
    header of the recorded mentions, the reference fixture's."""
    labels = {p["name"]: p["config"]["labels"] for p in profile_set("ig_entity") if p["kind"] == "extractor"}
    recorded = json.loads((ROOT / "fixtures/reference/mentions.json").read_text(encoding="utf-8"))
    header = recorded["cache"]["header"]["config"]["labels"]
    assert labels["parity"] == header and len(header) == 7 and "date" in header
    assert labels["multilingual"] == [label for label in header if label != "date"]


def test_the_lock_installs_the_gliner_every_real_extractor_pins() -> None:
    """The library's version is part of an extractor profile and of its id (03 §9): the model image installs the
    lock's, and `extract.load` refuses another, so the lock moves only with new extractor profiles."""
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    locked = {package["version"] for package in lock["package"] if package["name"] == "gliner"}
    pinned = {p["config"]["library"]["version"] for p in profile_set("ig_entity") if "library" in p["config"]}
    assert locked == pinned


@needs_database
def test_the_extractors_register_under_the_ids_pinned_for_their_labels(url: str) -> None:
    with connect(url, "entity") as conn:
        assert register(conn, "ig_entity")[:2] == EXTRACTORS


@needs_database
def test_a_registered_qwen3_profile_that_no_corpus_binds_holds_ingestion_back_only_once_bound(url: str) -> None:
    started(url)
    gateway = Gateway()  # its routes serve no Qwen3 route, as the stub stack's do
    assert RoutesReady(role_url(url, "ingestion"), client_of(gateway))()
    [qwen3] = [p["config"] for p in profile_set("ig_ingestion", "live.json") if p["name"] == "qwen3"]
    bind(url, "c", "qwen3", embedding=qwen3)
    assert not RoutesReady(role_url(url, "ingestion"), client_of(gateway))()


def test_a_service_without_its_profiles_json_does_not_start() -> None:  # only `live.json` is optional
    with pytest.raises(FileNotFoundError):
        register(cast(Any, None), "ig_common")  # read before any statement, so no connection is asked
