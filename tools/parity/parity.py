"""Latent parity between the prototype's growth engine and its copy in `services/graph` (plan WP0.2; 04 §10).

    parity.py capture            prototype's interpreter: the journal (IG_REFERENCE_JOURNAL) -> the text-free fixture
                                 and the engine settings of the prototype (IG_PROTOTYPE_DIR)
    parity.py reference <name>   any environment: the prototype's own engine (IG_PROTOTYPE_DIR) grows the fixture;
                                 its counts and digests after every batch go to `<name>.json`
    parity.py replay [<name>]    the copy (`ig_graph.engine`) grows the fixture and must equal `<name>.json`
                                 (default `pinned`) batch by batch; exit 1 at the first difference

The engine's results depend on the BLAS library behind scipy, its thread count and its kernel (see
`docs/reports/stage0-parity-spike.md`), so a reference is only comparable under the variables it recorded.
`pinned.json` is the service image's; the prototype's own environment's, `prototype.json`, equal to it batch by batch,
left the repository with M-run (PL-103) and is in the history at M-demo's merge.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import platform
import sys
import time
from collections.abc import Iterator, Mapping
from dataclasses import asdict
from importlib import metadata
from pathlib import Path
from typing import Any

import numpy as np

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "reference"
JOURNAL_SHA256 = {
    "embeddings.mmap": "feae8a46a9aa05bf40d6b9b33db403060492d3b6194b5750704752fcc247a87a",
    "chunks.jsonl": "3b2ffdea34df9209c5cdbce8ab7c36fe1807ff2d84e5e4af686bf5a06a21c72e",
}
DOCUMENTS_PER_BATCH = 5  # as the reference run was batched
COUNTS = ("concepts", "memberships", "relations")
NUMERIC_VARIABLES = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "OPENBLAS_CORETYPE")


def _sha256(*arrays: np.ndarray) -> str:
    h = hashlib.sha256()
    for array in arrays:
        h.update(np.ascontiguousarray(array).tobytes())
    return h.hexdigest()


def digest(snapshot: Any) -> dict[str, Any]:
    """Counts and SHA-256 of the snapshot's arrays as stored (dtype and row order included)."""
    return {
        "concepts": len(snapshot.centroids),
        "memberships": len(snapshot.act_chunk),
        "relations": len(snapshot.edge_src),
        "centroids_sha256": _sha256(snapshot.centroids),
        "memberships_sha256": _sha256(snapshot.act_chunk, snapshot.act_concept, snapshot.act_weight),
        "relations_sha256": _sha256(snapshot.edge_src, snapshot.edge_tgt, snapshot.edge_weight),
    }


def boundaries(documents: list[str], per_batch: int) -> tuple[list[int], list[int]]:
    """(row after each document, row after each batch); documents are numbered by first appearance."""
    number = {name: i for i, name in enumerate(dict.fromkeys(documents))}
    ordinal = [number[name] for name in documents]
    if ordinal != sorted(ordinal):
        sys.exit("every document's rows must be contiguous")
    document_ends = [
        row + 1 for row in range(len(ordinal)) if row + 1 == len(ordinal) or ordinal[row + 1] != ordinal[row]
    ]
    batch_ends = [end for i, end in enumerate(document_ends, 1) if i % per_batch == 0 or i == len(document_ends)]
    return document_ends, batch_ends


def check_pinned(recorded: Mapping[str, str | None]) -> None:
    """Refuse to compare under numeric settings other than those the reference was recorded with."""
    current = {name: os.environ.get(name) for name in recorded}
    if current != recorded:
        wanted = " ".join(f"{name}={value}" for name, value in recorded.items() if value is not None)
        sys.exit(f"the reference was recorded with {wanted or 'none of ' + ', '.join(recorded)} set; now {current}")


def environment() -> dict[str, Any]:
    """The numeric stack as loaded (call after the engine ran); a version names its installer, because builds of
    the same version differ."""
    from threadpoolctl import threadpool_info

    def installed(name: str) -> str:
        installer = metadata.distribution(name).read_text("INSTALLER") or "unknown installer"
        return f"{metadata.version(name)} ({installer.strip()})"

    keys = ("internal_api", "version", "num_threads", "architecture")
    return {
        "python": platform.python_version(),
        "system": f"{platform.system()} {platform.machine()}",
        **{name: installed(name) for name in ("numpy", "scipy", "scikit-learn")},
        "threadpools": [{key: pool.get(key) for key in keys} for pool in threadpool_info()],
        "variables": {name: os.environ.get(name) for name in NUMERIC_VARIABLES},
    }


def grow(engine: Any) -> Iterator[tuple[int, float, dict[str, Any]]]:
    """(batch number, seconds, digest) after every batch of the fixture, grown by `engine`."""
    fixture = json.loads((FIXTURE / "fixture.json").read_text(encoding="utf-8"))
    x = np.load(FIXTURE / "vectors.npy")
    config = engine.EngineConfig(**fixture["engine"])
    clock = time.perf_counter()
    for number, (snapshot, _) in enumerate(engine.replay(engine.ConceptStore(), x, fixture["batch_ends"], config), 1):
        now = time.perf_counter()
        seconds, clock = now - clock, now  # the engine computes a batch when the loop asks for it
        yield number, seconds, digest(snapshot)


def prototype(module: str) -> Any:
    sys.path.insert(0, os.environ["IG_PROTOTYPE_DIR"])
    return importlib.import_module(module)


def capture() -> int:
    journal = Path(os.environ["IG_REFERENCE_JOURNAL"])
    for name, expected in JOURNAL_SHA256.items():
        if hashlib.sha256((journal / name).read_bytes()).hexdigest() != expected:
            sys.exit(f"{name}: SHA-256 differs from the recorded journal")
    meta = json.loads((journal / "embeddings_meta.json").read_text(encoding="utf-8"))
    x = np.fromfile(journal / "embeddings.mmap", dtype=np.float32).reshape(meta["rows"], meta["dim"])
    with (journal / "chunks.jsonl").open(encoding="utf-8") as lines:
        chunks = [json.loads(line) for line in lines]
    if [chunk["id"] for chunk in chunks] != list(range(len(x))):
        sys.exit("chunk ids must equal the vector rows")
    document_ends, batch_ends = boundaries([chunk["article"] for chunk in chunks], DOCUMENTS_PER_BATCH)
    FIXTURE.mkdir(parents=True, exist_ok=True)
    np.save(FIXTURE / "vectors.npy", x)
    fixture = {
        "journal_sha256": JOURNAL_SHA256,
        "document_ends": document_ends,
        "batch_ends": batch_ends,
        "engine": asdict(prototype("v3_combined_graph.settings").load_settings().engine),
    }
    (FIXTURE / "fixture.json").write_text(json.dumps(fixture, indent=1) + "\n", encoding="utf-8")
    return 0


def reference(name: str) -> int:
    batches = []
    for number, seconds, got in grow(prototype("v3_combined_graph.engine")):
        print(
            json.dumps({"batch": number, "seconds": round(seconds, 1)} | {key: got[key] for key in COUNTS}), flush=True
        )
        batches.append(got)
    recorded = {"environment": environment(), "batches": batches}
    (FIXTURE / f"{name}.json").write_text(json.dumps(recorded, indent=1) + "\n", encoding="utf-8")
    return 0


def replay(name: str) -> int:
    from ig_graph import engine

    expected = json.loads((FIXTURE / f"{name}.json").read_text(encoding="utf-8"))
    check_pinned(expected["environment"]["variables"])
    for (number, seconds, got), wanted in zip(grow(engine), expected["batches"], strict=True):
        differs = sorted(key for key in got if got[key] != wanted[key])
        print(
            json.dumps({"batch": number, "seconds": round(seconds, 1)} | {key: got[key] for key in COUNTS}), flush=True
        )
        if differs:
            print(json.dumps({"first_difference": number, "differs": differs, "environment": environment()}))
            return 1
    print(json.dumps({"equal": name, "environment": environment()}))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["capture", "reference", "replay"])
    parser.add_argument("name", nargs="?", help="the reference file, without .json (replay: default pinned)")
    args = parser.parse_args()
    if args.command == "capture":
        return capture()
    if args.command == "reference":
        if args.name is None:
            parser.error("reference needs a name, so that it never overwrites pinned.json by default")
        return reference(args.name)
    return replay(args.name or "pinned")


if __name__ == "__main__":
    sys.exit(main())
