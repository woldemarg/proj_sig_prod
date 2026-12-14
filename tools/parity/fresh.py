"""A fresh extraction of the reference corpus (plan WP3.11; 12 Stage 3 risks; 03 §9): the service's own extraction
code, run offline on the journal's texts, against the prototype's mention cache. It reports; it gates nothing.

    fresh.py   the model image (or an interpreter with the entity service and its `model` extra), the model
               files where `HF_HUB_CACHE` names them, IG_REFERENCE_JOURNAL and IG_PROTOTYPE_DIR; a GPU
               -> a JSON summary on stdout

No worker, no queue, no database: `ig_entity.extract`'s `load`, `_predict`, `best_spans` and `release` run batch by
batch, as the reference corpus is sealed (`fixture.json`), on each batch's distinct texts not extracted before, in
the handler's order (by length, then text hash) and portions, after one sentence has warmed the model up, as a
worker's start-up does; the allocator's cache is given back after each batch, as a worker does after each job, and
each batch's peak memory is reported. The free GPU memory picks the portion: 16 texts from 6 GB, else 8; a fault of
the device then stops the run (plan decision 12). The comparison is per chunk, on canonical forms; the five numbers
of the Stage 3 gate are counted by the prototype's own entity code from each set of forms.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import sys
import time
from collections import Counter
from collections.abc import Callable
from importlib import metadata
from pathlib import Path
from typing import Any

from entities import CAPS, journal
from parity import FIXTURE, prototype

ROOT = Path(__file__).resolve().parents[2]
PROFILES = ROOT / "services" / "entity" / "src" / "ig_entity" / "profiles.json"
GATE = {"anchors": 2396, "bridging_anchors": 522, "attachments": 1681, "comention_edges": 1198, "bridging_names": 815}


def compare(
    cached: list[list[list[Any]]], fresh: list[list[dict[str, Any]]], canon: Callable[[str], str]
) -> dict[str, Any]:
    """Per chunk, the cache's mentions `[surface, label, score]` against a fresh run's spans, by canonical form."""
    found = Counter[str]()
    deltas: list[float] = []
    for old, new in zip(cached, fresh, strict=True):
        before = {canon(surface): (label, score) for surface, label, score in old}
        after = {canon(span["surface"]): (span["label"], span["score"]) for span in new}
        common = before.keys() & after.keys()
        found["chunks"] += 1
        found["chunks_differing"] += before.keys() != after.keys()
        found["forms_cached"] += len(before)
        found["forms_fresh"] += len(after)
        found["forms_lost"] += len(before.keys() - after.keys())
        found["forms_gained"] += len(after.keys() - before.keys())
        found["labels_changed"] += sum(before[form][0] != after[form][0] for form in common)
        found["scores_changed"] += sum(before[form][1] != after[form][1] for form in common)
        deltas += [abs(before[form][1] - after[form][1]) for form in common]
    return dict(found) | {"score_delta_max": max(deltas, default=0.0)}


def numbers(texts: list[str], forms: list[list[str]]) -> dict[str, int]:
    """The five numbers of the Stage 3 gate (12 Stage 3), by the prototype's `EntityGraph` over the whole corpus."""
    graph = prototype("v4_entity_bridges.graph").EntityGraph
    built = graph.build(forms, len(forms), CAPS["max_degree"], CAPS["link_degree"])
    names = graph.names(texts, forms, CAPS["bridge_degree"])
    keys = ("anchors", "bridging_anchors", "attachments", "comention_edges")
    return {key: int(built.counts[key]) for key in keys} | {"bridging_names": int(names.counts["bridging_anchors"])}


def service_extract() -> Any:
    """`ig_entity.extract`, from this checkout."""
    sys.path[:0] = [str(ROOT / "services" / "entity" / "src"), str(ROOT / "libs" / "ig_common" / "src")]
    return importlib.import_module("ig_entity.extract")


def run() -> int:
    torch = importlib.import_module("torch")
    texts, _, cache, keys = journal()
    extract = service_extract()
    canon = importlib.import_module("ig_common.forms").canon
    cached = [cache[key] for key in keys]
    if (before := numbers(texts, [[canon(surface) for surface, _, _ in row] for row in cached])) != GATE:
        sys.exit(f"the cache's forms do not give the gate's numbers: {before}")
    [config] = [p["config"] for p in json.loads(PROFILES.read_text(encoding="utf-8")) if p["name"] == "parity"]
    free, total = torch.cuda.mem_get_info()
    batch = 16 if free >= 6e9 else 8
    started = time.perf_counter()
    predict = extract.load(config, "cuda", batch)
    predict(["A sentence that warms the model up."], config["labels"], config["threshold"])
    loaded = time.perf_counter() - started

    spans: dict[str, list[dict[str, Any]]] = {}
    failed, start_row = 0, 0
    peaks: list[tuple[int, int]] = []  # each batch's peak (allocated, reserved); the cache is given back after it
    started = time.perf_counter()
    for end_row in json.loads((FIXTURE / "fixture.json").read_text(encoding="utf-8"))["batch_ends"]:
        added = {text for text in texts[start_row:end_row] if text not in spans}
        todo = sorted((len(text), hashlib.sha256(text.encode("utf-8")).hexdigest(), text) for text in added)
        for start in range(0, len(todo), batch):
            portion = [text for _, _, text in todo[start : start + batch]]
            done, _ = extract._predict(predict, portion, config)
            for text, found in zip(portion, done, strict=True):
                spans[text] = [] if found is None else extract.best_spans(found)
                failed += found is None
        peaks.append((torch.cuda.max_memory_allocated(), torch.cuda.max_memory_reserved()))
        extract.release()  # as a worker does after each job (03 §9)
        torch.cuda.reset_peak_memory_stats()
        start_row = end_row
    seconds = time.perf_counter() - started

    fresh = [spans[text] for text in texts]
    summary = {
        "texts": len(spans),
        "failed": failed,
        "truncated": sum(len(extract.TOKEN.findall(text)) > config["max_tokens"] for text in spans),
        "batch_size": batch,
        "gpu_gib_free_of_total": [round(free / 2**30, 2), round(total / 2**30, 2)],
        "import_and_load_seconds": round(loaded, 1),
        "extract_seconds": round(seconds, 1),
        "texts_per_second": round(len(spans) / seconds, 1),
        "peak_allocated_gib": round(max(allocated for allocated, _ in peaks) / 2**30, 2),
        "peak_reserved_gib": round(max(reserved for _, reserved in peaks) / 2**30, 2),
        "reserved_gib_by_batch": [round(reserved / 2**30, 2) for _, reserved in peaks],
        "device": torch.cuda.get_device_name(),
        "versions": {name: metadata.version(name) for name in ("gliner", "transformers", "torch")}
        | {"cuda": torch.version.cuda},
        "comparison": compare(cached, fresh, canon),
        "numbers_fresh": numbers(texts, [[canon(span["surface"]) for span in row] for row in fresh]),
    }
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(run())
