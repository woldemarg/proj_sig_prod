"""The live corpus's growth profile and host tools (plan WP9.7, decisions 28 to 30; PL-64), run on the host:

    live.py embed <vectors.npy>                  the journal's chunk texts, embedded by the host's Qwen3 server
    live.py sweep <vectors.npy>                  the growth engine on them at a grid of factors, and the choice
    live.py texts <corpus> <texts.jsonl>         a corpus's sealed texts that have no mention row yet
    live.py extract <texts.jsonl> <cache.jsonl>  the entity service's extraction of them, on the host's GPU
    live.py import <texts.jsonl> <cache.jsonl>   their mention rows into the corpus's database

`embed` reads the journal's chunk texts (`IG_REFERENCE_JOURNAL`, checked against `fixtures/reference/fixture.json`)
and sends them to the Qwen3 server of `tools/retrieval/embedder.py` (`IG_EMBEDDER_URL`, by default its own address),
as the gate's `qwen3` embedding profile embeds a passage: no prefix, unit length, no centring.

`sweep` grows those vectors through the engine offline (`ig_graph.engine.replay`), in the reference corpus's eight
batches, once per factor `s` of `GRID`. A factor scales the cosine distance of every cosine-scale value of the parity
growth profile (`SCALED`): a value `v` becomes `1 - s * (1 - v)`. A component shared by all vectors raises every
cosine, and the parity vectors were centred to take it out; the factor keeps each value below 1 and the values in
their order. It grows the reference's own vectors under the parity profile the same way, and chooses the factor whose
concept count is nearest the reference's among those that leave a related pair; the graph service's `live.json` holds
the profile it gives (`docs/reports/stage9-live-profile.md`).

`texts` reads, as role `entity` (`IG_DATABASE_URL`), the distinct texts of the corpus's sealed chunks that have no
mention row under the parity extractor profile. `extract` runs in an interpreter that has the entity service's `model`
extra with GPU support, the library version the profile pins and the model's local cache (`fresh.py`'s, on this
host): the service's own `load`, `_predict` and `best_spans`, in the handler's order and portions, after a check of
free GPU memory. It writes a mention cache in the prototype's format, which `ig_entity.mentions` reads: a header with
the model, labels, threshold and library version, then a row per text, keyed by the first 16 hexadecimal digits of its
SHA-1. A text the model fails on gets no row. `import` stores the rows with `ig_entity.mentions.load`: every text
must have a row, a cache made otherwise than the profile says is refused, and a second run stores nothing.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.util
import json
import os
import sys
import types
import urllib.request
from concurrent.futures import ProcessPoolExecutor
from importlib import metadata
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # numpy is imported where it is used: `texts` and `import` run in the entity image
    import numpy as np

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "fixtures" / "reference"
ENTITY_PROFILES = ROOT / "services" / "entity" / "src" / "ig_entity" / "profiles.json"
EMBEDDER = os.environ.get("IG_EMBEDDER_URL", "http://127.0.0.1:8090")
SCALED = (  # the growth profile's values on the cosine scale (`ig_graph.engine`)
    "min_assign_threshold",
    "max_assign_threshold",
    "soft_merge_low",
    "min_activation_alignment",
    "related_to_min_weight",
)
GRID = (0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0)
PORTION = 64  # texts per request, the route's `max_batch`
FREE = 3 * 2**30  # the GPU memory the extraction needs free


def profile(path: Path, kind: str, name: str) -> dict[str, Any]:
    """The profile of a profiles file by kind and name."""
    [found] = [p for p in json.loads(path.read_text(encoding="utf-8")) if (p["kind"], p["name"]) == (kind, name)]
    return found  # type: ignore[no-any-return]


def scaled(config: dict[str, Any], factor: float) -> dict[str, Any]:
    """A growth configuration with the cosine distance of each of its `SCALED` values multiplied by `factor`."""
    return config | {name: round(1 - factor * (1 - config[name]), 6) for name in SCALED}


def grown(vectors: np.ndarray, config: dict[str, Any]) -> dict[str, int]:
    """The concepts, related pairs and memberships after the reference corpus's batches are grown under `config`."""
    engine = importlib.import_module("ig_graph.engine")
    fixture = json.loads((FIXTURE / "fixture.json").read_text(encoding="utf-8"))
    fields = engine.EngineConfig.__dataclass_fields__
    settings = engine.EngineConfig(**{name: value for name, value in config.items() if name in fields})
    *_, (snapshot, _) = engine.replay(engine.ConceptStore(), vectors, fixture["batch_ends"], settings)
    return {
        "concepts": len(snapshot.centroids),
        "related_pairs": len(snapshot.edge_src),
        "memberships": len(snapshot.act_chunk),
    }


def choose(rows: list[dict[str, Any]], reference: int) -> dict[str, Any]:
    """The row whose concept count is nearest `reference` among those with a related pair; the lower factor on a tie."""
    return min((r for r in rows if r["related_pairs"]), key=lambda r: (abs(r["concepts"] - reference), r["factor"]))


def journal_texts() -> list[str]:
    """The journal's chunk texts, in order, checked against the fixture's checksum."""
    data = (Path(os.environ["IG_REFERENCE_JOURNAL"]) / "chunks.jsonl").read_bytes()
    expected = json.loads((FIXTURE / "fixture.json").read_text(encoding="utf-8"))["journal_sha256"]["chunks.jsonl"]
    if hashlib.sha256(data).hexdigest() != expected:
        sys.exit("chunks.jsonl: SHA-256 differs from the fixture's")
    return [json.loads(line)["text"] for line in data.decode("utf-8").splitlines()]


def embed(out: Path) -> int:
    import numpy as np

    route = profile(ROOT / "tools" / "retrieval" / "profiles.json", "embedding", "qwen3")["config"]
    texts = journal_texts()
    vectors = []
    for start in range(0, len(texts), PORTION):
        body = {
            "model": route["expected_model"],
            "input": [route["passage_prefix"] + t for t in texts[start : start + PORTION]],
        }
        request = urllib.request.Request(
            f"{EMBEDDER}/v1/embeddings", json.dumps(body).encode(), {"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(request, timeout=300) as answer:
            vectors += [row["embedding"] for row in sorted(json.load(answer)["data"], key=lambda r: r["index"])]
    matrix = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1)
    if matrix.shape != (len(texts), route["dimensions"]) or not np.allclose(norms, 1, atol=1e-4):
        sys.exit(f"vectors of shape {matrix.shape}, norms {norms.min():.5f} to {norms.max():.5f}")
    np.save(out, matrix)
    print(json.dumps({"texts": len(texts), "dimensions": matrix.shape[1], "mean_cosine": mean_cosine(matrix)}))
    return 0


def mean_cosine(vectors: np.ndarray) -> float:
    """The mean cosine of two different rows, of unit vectors."""
    total = vectors.sum(axis=0)
    n = len(vectors)
    return round(float((total @ total - n) / (n * (n - 1))), 4)


def sweep(source: Path) -> int:
    # one numeric thread per growth, pinned as the image pins it (`ig_graph.latent.NUMERIC`, 04 §4), before NumPy
    # loads here and before the pool starts its processes, which take it from the environment
    os.environ |= {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "OPENBLAS_CORETYPE": "Haswell"}
    import numpy as np

    parity = profile(ROOT / "services" / "graph" / "src" / "ig_graph" / "profiles.json", "growth", "parity")["config"]
    reference_vectors, vectors = np.load(FIXTURE / "vectors.npy"), np.load(source)
    print(f"Qwen3 vectors: {vectors.shape}, mean cosine {mean_cosine(vectors)}\n")
    print("| factor | " + " | ".join(SCALED) + " | concepts | related pairs | memberships |")
    print("|---:|" + "---:|" * (len(SCALED) + 3), flush=True)
    with ProcessPoolExecutor(min(len(GRID) + 1, os.cpu_count() or 1)) as pool:  # a process a growth, one thread each
        pending = pool.submit(grown, reference_vectors, parity)
        runs = {factor: pool.submit(grown, vectors, scaled(parity, factor)) for factor in GRID}
        rows = []
        for factor, run in runs.items():
            rows.append({"factor": factor, **run.result()})
            values = [f"{scaled(parity, factor)[name]:.3f}" for name in SCALED] + [
                str(v) for v in run.result().values()
            ]
            print(f"| {factor} | " + " | ".join(values) + " |", flush=True)
        reference = pending.result()
    print(
        f"\nreference (its own vectors, mean cosine {mean_cosine(reference_vectors)}, the parity profile): {reference}"
    )
    chosen = choose(rows, reference["concepts"])
    print(f"\nchosen: {json.dumps(chosen)}; the profile: {json.dumps(scaled(parity, chosen['factor']))}")
    return 0


def texts(corpus: str, out: Path) -> int:
    psycopg = importlib.import_module("psycopg")
    mentions = importlib.import_module("ig_entity.mentions")
    with psycopg.connect(os.environ["IG_DATABASE_URL"]) as conn:
        bound = conn.execute(BOUND, (corpus,)).fetchall()
        if bound != [(mentions.parity(conn)[0],)]:
            sys.exit(f"corpus {corpus} does not bind the parity extractor profile")
        found = [text for (text,) in conn.execute(UNEXTRACTED, (corpus,))]
    out.write_text("".join(json.dumps({"text": text}) + "\n" for text in found), encoding="utf-8")
    print(json.dumps({"corpus": corpus, "texts": len(found)}))
    return 0


BOUND = "SELECT profile_id FROM pipeline_api.corpus_profiles_v1 WHERE corpus_id = %s AND kind = 'extractor'"
UNEXTRACTED = """
SELECT DISTINCT c.text FROM ingestion_api.chunks_v1 c
JOIN pipeline_api.corpus_profiles_v1 p ON (p.corpus_id, p.kind) = (c.corpus_id, 'extractor')
WHERE c.corpus_id = %s AND c.batch_seq IS NOT NULL
  AND NOT EXISTS (SELECT FROM entity.mentions m WHERE (m.text_hash, m.extractor_profile) = (c.text_hash, p.profile_id))
ORDER BY 1
"""


def read_texts(path: Path) -> list[str]:
    return [json.loads(line)["text"] for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def header(config: dict[str, Any], library: str) -> dict[str, Any]:
    """A mention cache's header: what made it, as `ig_entity.mentions.load` compares it with the profile."""
    made = {"model": config["models"]["default"]["name"], "labels": config["labels"], "threshold": config["threshold"]}
    return {"config": made, "gliner": library}


def write_cache(path: Path, head: dict[str, Any], spans: dict[str, list[dict[str, Any]]]) -> None:
    """A mention cache in the prototype's format: `head`, then a row per text, keyed as `ig_entity.mentions.key`."""
    rows = (
        {
            "id": hashlib.sha1(text.encode("utf-8")).hexdigest()[:16],
            "mentions": [[s["surface"], s["label"], s["score"]] for s in found],
        }
        for text, found in spans.items()
    )
    path.write_text("".join(json.dumps(line) + "\n" for line in (head, *rows)), encoding="utf-8")


def extract(source: Path, out: Path) -> int:
    """In the host's interpreter: the service's extraction of `source`'s texts, in the handler's order and portions."""
    sys.path.insert(0, str(ROOT / "tools" / "parity"))
    if importlib.util.find_spec("psycopg") is None:  # the host's interpreter: stand-ins for the database it never uses
        stand_in = types.ModuleType("stand_in")
        vars(stand_in).update(dict.fromkeys(("Connection", "Jsonb", "JobFailed", "Task"), object))
        names = ("psycopg", "psycopg.types", "psycopg.types.json", "ig_common.worker")
        sys.modules.update(dict.fromkeys(names, stand_in))
    service = importlib.import_module("fresh").service_extract()
    torch = importlib.import_module("torch")
    free, _ = torch.cuda.mem_get_info()
    if free < FREE:
        sys.exit(f"{free / 2**30:.1f} GiB of GPU memory free, {FREE / 2**30:.0f} needed: stop")
    config = profile(ENTITY_PROFILES, "extractor", "parity")["config"]
    batch = 16 if free >= 6e9 else 8  # as `fresh.py` measured on this host
    predict = service.load(config, "cuda", batch)
    todo = sorted(set(read_texts(source)), key=lambda t: (len(t), hashlib.sha256(t.encode("utf-8")).hexdigest()))
    spans, failed = {}, 0
    for start in range(0, len(todo), batch):
        portion = todo[start : start + batch]
        done, _ = service._predict(predict, portion, config)
        for text, found in zip(portion, done, strict=True):
            if found is None:
                failed += 1
            else:
                spans[text] = service.best_spans(found)
    write_cache(out, header(config, metadata.version("gliner")), spans)
    print(json.dumps({"texts": len(todo), "extracted": len(spans), "failed": failed}))
    return 0


def import_(source: Path, cache: Path) -> int:
    psycopg = importlib.import_module("psycopg")
    mentions = importlib.import_module("ig_entity.mentions")
    wanted = read_texts(source)
    try:
        head, rows = mentions.read_cache(cache.read_bytes())
        found = mentions.from_cache(wanted, rows)
        with psycopg.connect(os.environ["IG_DATABASE_URL"], autocommit=True) as conn, conn.transaction():
            stored = mentions.load(conn, head, found)
    except ValueError as error:
        sys.exit(str(error))
    print(json.dumps({"texts": len(set(wanted)), "rows_found": len(found), "stored": stored}))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("embed").add_argument("vectors", type=Path)
    commands.add_parser("sweep").add_argument("vectors", type=Path)
    reading = commands.add_parser("texts")
    reading.add_argument("corpus")
    reading.add_argument("texts", type=Path)
    for name in ("extract", "import"):
        command = commands.add_parser(name)
        command.add_argument("texts", type=Path)
        command.add_argument("cache", type=Path)
    args = parser.parse_args()
    if args.command in ("embed", "sweep"):
        return {"embed": embed, "sweep": sweep}[args.command](args.vectors)
    if args.command == "texts":
        return texts(args.corpus, args.texts)
    return {"extract": extract, "import": import_}[args.command](args.texts, args.cache)


if __name__ == "__main__":
    sys.exit(main())
