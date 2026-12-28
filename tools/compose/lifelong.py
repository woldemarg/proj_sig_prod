"""The lifelong demonstration (`docs/plans/lifelong-demo.md`): every saved text loaded in the acts of a scenario, one
batch an epoch, each epoch's statistics and frame recorded while its run is served, and two tables made of them.

    uv run python tools/compose/lifelong.py build <set> --pool <code>=<folder>... [--titles <path>...]
    uv run python tools/compose/lifelong.py list <set>
    IG_API_TOKEN=<admin's> IG_ADMIN_DATABASE_URL=<…> COMPOSE_PROJECT_NAME=<…> IG_CHAT_PROVIDER=<the stack's, or empty> \
        [IG_BROWSER=<a Chromium-family binary>] \
        uv run python tools/compose/lifelong.py run <API URL> <corpus_id> <set> <run> [--minutes 60]
    uv run python tools/compose/lifelong.py table <set> <run>

`<set>` is `evals/demos/lifelong/set`, which git ignores, where the demonstration of that folder reads it; `<run>` is a
folder of the run's own under `evals/runs/`.

`build` reads each pool (a genre's saved texts, named `<number>-<topic>-<language>.txt`, at any depth) and the scenario
(`scenario.json` of that folder: the acts, each a genre's topics in some languages, topic by topic or `mixed`, and at
most one retirement, the last act), and writes the set: the texts in load order, as the ingestion worker reads them,
`manifest.json` (each document's act, wave, labels, title, hash, characters and chunks under the `multilingual` chunking
profile) and `documents.jsonl`, the same documents and the last act's retirements as the loader's records (02 §6.5),
which the demonstration loads and `run` too; `list` writes it for a set that was built before. A text no act or two acts
select, or a repeated title, stops it before anything is written. A title comes from the manifests under `--titles` by
the saved bytes' hash, else the file's stem; a repeated one gets its language, then its genre and topic, then its id. An
act is cut into waves of at most the scenario's `cap` chunks, under the stack's seal (`IG_INGESTION_SEAL_MAX_CHUNKS`),
so that a wave is one batch and one epoch.

`run` creates the corpus and loads the waves with `waves.load`: each served step's file (`<run>/wave-<n>.json`,
`retirement.json`) gains its statistics, read live from the database (`IG_ADMIN_DATABASE_URL`) and the gateway of the
project `COMPOSE_PROJECT_NAME` names, and its frame (`frame-<epoch>.png`, by `frame.mjs`, when `IG_BROWSER` names a
browser). A step not served within `--minutes`, its documents' wait included, stops the run; a step whose frame fails
writes no file; either is taken again by the next run. `table` writes `acts.md` (one row an act, at its last epoch) and
`epochs.csv`, and the acts' numbers into the run's record, `run.json`, which `run` began (`run.py`).
"""

import argparse
import csv
import hashlib
import itertools
import json
import math
import os
import re
import statistics
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, NamedTuple, TypedDict

import demo
import httpx
import numpy as np
import psycopg
import waves
from ig_ingestion import loader, worker
from run import bindings, leave

sys.path.append(str(Path(__file__).resolve().parents[1] / "topology"))  # as pytest's `pythonpath` has it
import topology  # noqa: E402
from corpus import chunks as counted  # noqa: E402

FRAME = Path(__file__).with_name("frame.mjs")
SCENARIO = Path(__file__).resolve().parents[2] / "evals" / "demos" / "lifelong" / "scenario.json"
NAME = re.compile(r"(?P<number>\d+)-(?P<topic>[^-]+)-(?P<language>[^-.]+)\.txt")
Label = Literal["topic", "genre", "language"]
LABELLINGS: tuple[Label, ...] = ("topic", "genre", "language")
TOKENS, CALLER = "ig_gateway_tokens_total", "ingestion"  # the gateway's counter of the embedding model's tokens
Query = Callable[[str, dict[str, Any]], list[tuple[Any, ...]]]

# An epoch's counts (graph_api.epochs_v1); the active concepts' memberships: one-membership concepts, concepts, the ten
# largest's and all (a sum is `numeric`, cast: a step file holds no `Decimal`); a run's metrics (analytics_api.runs_v1).
COUNTS = "SELECT counts FROM graph_api.epochs_v1 WHERE corpus_id = %(corpus)s AND epoch = %(epoch)s"
SHAPE = """
SELECT count(*) FILTER (WHERE member_count = 1), count(*),
       (SELECT coalesce(sum(member_count), 0)::bigint FROM (
            SELECT member_count FROM graph_api.concepts_v1 WHERE corpus_id = %(corpus)s AND status = 'active'
            ORDER BY member_count DESC LIMIT 10) top),
       coalesce(sum(member_count), 0)::bigint
FROM graph_api.concepts_v1 WHERE corpus_id = %(corpus)s AND status = 'active'
"""
METRICS = "SELECT metrics FROM analytics_api.runs_v1 WHERE run_id = %(run)s"
# The corpus's current chunks (sealed, not retired) by document and by the level-1 community, and its parent, of each
# chunk's strongest concept (the lower id on a tie, as `topology.strongest`) in run `run`; null where the chunk holds no
# concept or its concept is in no community of the run.
LABELS = """
WITH current AS (
    SELECT c.chunk_id, d.external_id
    FROM ingestion_api.chunks_v1 c JOIN ingestion_api.documents_v1 d USING (document_id)
    WHERE c.corpus_id = %(corpus)s AND c.batch_seq IS NOT NULL AND c.retired_batch_seq IS NULL
), strongest AS (
    SELECT DISTINCT ON (m.chunk_id) m.chunk_id, m.concept_id FROM graph_api.chunk_concepts_v1 m
    WHERE m.corpus_id = %(corpus)s ORDER BY m.chunk_id, m.weight DESC, m.concept_id
)
SELECT k.external_id, l1.community_id, c1.parent_id, count(*)
FROM current k LEFT JOIN strongest s USING (chunk_id)
LEFT JOIN analytics_api.community_members_v1 l1 ON l1.run_id = %(run)s AND l1.concept_id = s.concept_id
LEFT JOIN analytics_api.communities_v1 c1 ON c1.run_id = %(run)s AND c1.community_id = l1.community_id
GROUP BY 1, 2, 3 ORDER BY 1, 2, 3
"""


class Row(TypedDict):
    id: str
    act: int
    wave: int
    genre: str
    topic: str  # `<genre>-<topic>`: the pools reuse topic codes
    language: str
    title: str
    sha256: str  # of the text as written
    characters: int
    chunks: int


@dataclass(frozen=True)
class Act:
    act: int
    part: str
    shows: str
    genre: str
    topics: tuple[str, ...] = ()
    languages: tuple[str, ...] = ()
    order: Literal["topics", "mixed"] = "topics"
    every: int = 0  # a retirement: every `every`-th document of `genre`, by topic and language

    def arrives(self) -> str:
        if self.every:
            return f"{self.genre}: 1 in {self.every} retired"
        return f"{self.genre}: {', '.join(self.topics)}; {', '.join(self.languages)}"


class Text(NamedTuple):
    genre: str
    topic: str
    language: str
    number: int
    path: Path
    name: str  # below its pool


class Reads(NamedTuple):
    """The recorder's live reads: the database, the gateway's token counter, and an epoch's frame saved to a path."""

    query: Query
    tokens: Callable[[], float]
    frame: Callable[[int, Path], None]


def scenario(data: dict[str, Any]) -> tuple[int, list[Act]]:
    """The scenario's cap and acts, checked where they come in."""
    try:
        cap = int(data["cap"])
        rows: list[dict[str, Any]] = [
            {k: tuple(v) if isinstance(v, list) else v for k, v in row.items()} for row in data["acts"]
        ]
        acts = [Act(**row) for row in rows]
    except (KeyError, TypeError, ValueError) as error:
        raise SystemExit(f"the scenario's cap and acts: {error!r}") from None
    if [act.act for act in acts] != list(range(1, len(acts) + 1)):
        raise SystemExit("the scenario's acts are numbered 1, 2, … in their order")
    if wrong := [act.act for act in acts if act.order not in ("topics", "mixed")]:
        raise SystemExit(f"acts {wrong}: an order is `topics` or `mixed`")
    if wrong := [act.act for act in acts if act.every < 0]:
        raise SystemExit(f"acts {wrong}: a retirement's `every` is at least 1")
    if (retiring := [act.act for act in acts if act.every]) and retiring != [acts[-1].act]:
        raise SystemExit(f"acts {retiring}: a retirement is the last act, and the only one")
    return cap, acts


def pooled(pools: Mapping[str, Path]) -> list[Text]:
    """Every `.txt` file of each pool, in path order, under the pool's genre code."""
    found, wrong = [], []
    for genre, root in pools.items():
        for path in sorted(root.rglob("*.txt")):
            name = path.relative_to(root).as_posix()
            if match := NAME.fullmatch(path.name):
                found.append(Text(genre, match["topic"], match["language"], int(match["number"]), path, name))
            else:
                wrong.append(f"{genre} {name}")
    if wrong:
        raise SystemExit(f"not a saved text's name: {', '.join(wrong)}")
    return found


def named(sources: Iterable[Path]) -> dict[str, str]:
    """Each hash's title in the JSON lists of rows with a `sha256` and a `title` under `sources` (files, or folders at
    any depth); the first in sorted order where two differ."""
    found: dict[str, set[str]] = {}
    for source in sources:
        for path in [source] if source.is_file() else sorted(source.rglob("*.json")):
            rows = json.loads(path.read_text(encoding="utf-8"))
            for row in rows if isinstance(rows, list) else []:
                if isinstance(row, dict) and {"sha256", "title"} <= row.keys():
                    found.setdefault(row["sha256"], set()).add(row["title"])
    return {digest: min(titles) for digest, titles in found.items()}


def ordered(texts: list[Text], act: Act) -> list[Text]:
    """An act's texts: topic by topic, each by number and then language in the act's order; or `mixed`, one text of
    each (topic, language) group in turn, the groups in the act's order."""
    rank = {(t, lang): (i, j) for i, t in enumerate(act.topics) for j, lang in enumerate(act.languages)}
    mine = [text for text in texts if text.genre == act.genre and (text.topic, text.language) in rank]
    if act.order == "topics":
        return sorted(mine, key=lambda x: (rank[x.topic, x.language][0], x.number, rank[x.topic, x.language][1]))
    groups: dict[tuple[int, int], list[Text]] = {}
    for text in sorted(mine, key=lambda x: (x.number, x.name)):
        groups.setdefault(rank[text.topic, text.language], []).append(text)
    lanes = [groups[key] for key in sorted(groups)]
    return [text for turn in itertools.zip_longest(*lanes) for text in turn if text is not None]


def unique(rows: list[Row]) -> None:
    """Each repeated title told apart by its language, then also its topic, then also its id; only as far as needed."""
    forms: list[Callable[[Row], str]] = [
        lambda r: r["title"],
        lambda r: f"{r['title']} ({r['language']})",
        lambda r: f"{r['title']} ({r['language']}, {r['topic']})",
        lambda r: f"{r['title']} ({r['language']}, {r['topic']}, {r['id']})",
    ]
    level = [0] * len(rows)
    for _ in forms[1:]:
        counted = Counter(forms[k](row) for k, row in zip(level, rows, strict=True))
        level = [k + (counted[forms[k](row)] > 1) for k, row in zip(level, rows, strict=True)]
    titles = [forms[k](row) for k, row in zip(level, rows, strict=True)]
    if repeated := sorted(title for title, n in Counter(titles).items() if n > 1):
        raise SystemExit(f"titles still repeated: {repeated}")
    for row, title in zip(rows, titles, strict=True):
        row["title"] = title


def cut(sized: list[tuple[int, int]], cap: int) -> list[int]:
    """Each document's wave, from its act and chunks in load order: a wave holds one act's documents up to `cap`
    chunks; a larger document is a wave alone."""
    found, wave, held, act = [], 0, 0, None
    for of, chunks in sized:
        if of != act or held + chunks > cap:
            wave, held, act = wave + 1, 0, of
        held += chunks
        found.append(wave)
    return found


def retiring(rows: list[Row], act: Act) -> list[str]:
    """The ids a retirement act retires: every `every`-th document of its genre in each (topic, language) group."""
    groups: dict[tuple[str, str], list[str]] = {}
    for row in rows:
        if row["genre"] == act.genre:
            groups.setdefault((row["topic"], row["language"]), []).append(row["id"])
    return [i for ids in groups.values() for i in ids[act.every - 1 :: act.every]]


def assembled(acts: list[Act], texts: list[Text], titles: Mapping[str, str], cap: int) -> dict[str, tuple[Row, bytes]]:
    """The set's documents in load order, by id, each with its text; each text in exactly one act, a repeat of an
    earlier text's bytes dropped."""
    sequence = [(act, text) for act in acts if not act.every for text in ordered(texts, act)]
    seen = Counter(text for _, text in sequence)
    if twice := sorted({f"{text.genre} {text.name}" for text, n in seen.items() if n > 1}):
        raise SystemExit(f"two acts select: {', '.join(twice)}")
    if none := [f"{text.genre} {text.name}" for text in texts if text not in seen]:
        raise SystemExit(f"no act selects: {', '.join(none)}")
    found: dict[str, tuple[Row, bytes]] = {}
    held: set[str] = set()
    for act, text in sequence:
        saved = text.path.read_bytes()
        content = worker._parse(saved)  # as the ingestion worker reads it
        body = content.encode()
        if (digest := hashlib.sha256(body).hexdigest()) in held:
            continue
        held.add(digest)
        id_ = f"{len(found) + 1:04d}-{text.genre}-{text.topic}-{text.language}"
        title = titles.get(hashlib.sha256(saved).hexdigest(), text.path.stem)
        row = Row(id=id_, act=act.act, wave=0, genre=text.genre, topic=f"{text.genre}-{text.topic}",
                  language=text.language, title=title, sha256=digest, characters=len(content),
                  chunks=counted(body))  # fmt: skip
        found[id_] = row, body
    rows = [row for row, _ in found.values()]
    unique(rows)
    for row, wave in zip(rows, cut([(row["act"], row["chunks"]) for row in rows], cap), strict=True):
        row["wave"] = wave
    return found


def build(path: Path, pools: Mapping[str, Path], sources: Iterable[Path], out: Path) -> None:
    """The set in `out` from `pools` by the scenario at `path` (see the module's text)."""
    if out.exists():
        raise SystemExit(f"{out} exists already: a set is built once")
    data = path.read_bytes()
    cap, acts = scenario(json.loads(data))
    found = assembled(acts, pooled(pools), named(sources), cap)
    rows = [row for row, _ in found.values()]
    manifest: dict[str, Any] = {
        "scenario": hashlib.sha256(data).hexdigest(),
        "cap": cap,
        "acts": [{"act": a.act, "part": a.part, "arrives": a.arrives(), "shows": a.shows} for a in acts],
        "documents": rows,
    }
    if acts[-1].every:
        manifest["retire"] = {"act": acts[-1].act, "ids": retiring(rows, acts[-1])}
    for row, body in found.values():
        (folder := out / "texts" / f"{row['act']:02d}").mkdir(parents=True, exist_ok=True)
        (folder / f"{row['id']}.txt").write_bytes(body)
    (out / "manifest.json").write_bytes(json.dumps(manifest, ensure_ascii=False, indent=1).encode() + b"\n")
    (out / "documents.jsonl").write_bytes(records(manifest))


def records(manifest: dict[str, Any]) -> bytes:
    """The set's `documents.jsonl`: the manifest's documents in their order, then its retirements."""
    found: list[dict[str, Any]] = [
        {"external_id": row["id"], "title": row["title"], "path": f"texts/{row['act']:02d}/{row['id']}.txt"}
        for row in manifest["documents"]
    ]
    found += [{"op": "retire", "external_id": one} for one in manifest.get("retire", {}).get("ids", [])]
    return "".join(f"{json.dumps(record)}\n" for record in found).encode()


def documents_of(folder: Path, manifest: dict[str, Any]) -> list[loader.Document]:
    """The documents of the set's records, which are the manifest's to the byte, or nothing is loaded."""
    at = folder / "documents.jsonl"
    if not at.exists() or at.read_bytes() != records(manifest):
        raise SystemExit(f"{at} is not this manifest's: `lifelong.py list {folder}` writes it")
    return [one for one in loader.jsonl(at) if isinstance(one, loader.Document)]


def flat(prefix: str, value: Any) -> dict[str, Any]:
    """A nested mapping's leaves under dotted keys."""
    if not isinstance(value, dict):
        return {prefix: value}
    return {key: leaf for name, inner in value.items() for key, leaf in flat(f"{prefix}.{name}", inner).items()}


def composition(rows: list[Row], sign: int = 1) -> dict[str, Any]:
    """Documents, chunks and characters, in all and by genre, language and topic; negative for a retirement."""

    def summed(some: list[Row]) -> dict[str, int]:
        return {"documents": sign * len(some), "chunks": sign * sum(r["chunks"] for r in some),
                "characters": sign * sum(r["characters"] for r in some)}  # fmt: skip

    found: dict[str, Any] = summed(rows)
    for label in LABELLINGS:
        values = sorted({row[label] for row in rows})
        found[label] = {v: summed([r for r in rows if r[label] == v]) for v in values}
    return found


def agreement(assigned: list[Any], truth: list[str]) -> tuple[float | None, float | None]:
    """`topology.agreement`, or no number for a labelling with fewer than two values."""
    return topology.agreement(assigned, np.array(truth)) if len(set(truth)) > 1 else (None, None)


def agreements(groups: list[tuple[Any, ...]], rows: Mapping[str, Mapping[str, str]]) -> dict[str, Any]:
    """The level-1 and level-2 communities' AMI and purity against each labelling, one entry a current chunk (`LABELS`'s
    rows spread out); the chunks counted and left out, and their documents; and the language split: level 1's AMI
    against language inside each topic held in more than one language, the topics' mean by their chunks."""
    kept = [(rows[i], l1, l2) for i, l1, l2, n in groups if l1 is not None for _ in range(n)]
    found: dict[str, Any] = {"chunks": len(kept), "left_out": sum(n for _, l1, _, n in groups if l1 is None)}
    found["documents"] = len({document for document, *_ in groups})
    for level, at in (("l1", 1), ("l2", 2)):
        for label in LABELLINGS:
            ami, purity = agreement([chunk[at] for chunk in kept], [chunk[0][label] for chunk in kept])
            found |= {f"{level}.{label}.ami": ami, f"{level}.{label}.purity": purity}
    topics: dict[str, list[tuple[Any, str]]] = {}
    for row, l1, _ in kept:
        topics.setdefault(row["topic"], []).append((l1, row["language"]))
    split = [(len(pairs), agreement([g for g, _ in pairs], [lg for _, lg in pairs])[0]) for pairs in topics.values()]
    held = [(n, ami) for n, ami in split if ami is not None]  # a topic in one language gives none
    found["language_split"] = round(sum(n * a for n, a in held) / sum(n for n, _ in held), 4) if held else None
    return found


def recorder(manifest: dict[str, Any], corpus: str, out: Path, reads: Reads) -> waves.Each:
    """What a served step's file gains: its frame, its statistics (flat, for the tables) and the arrived and current
    documents' composition."""
    rows: list[Row] = manifest["documents"]
    retired = set(manifest.get("retire", {}).get("ids", []))
    labels = {row["id"]: {"topic": row["topic"], "genre": row["genre"], "language": row["language"]} for row in rows}

    def each(step: dict[str, Any]) -> dict[str, Any]:
        epoch = step["epoch"]
        frame = out / f"frame-{epoch['epoch']:03d}.png"
        reads.frame(epoch["epoch"], frame)
        if "wave" in step:
            arrived, sign = [r for r in rows if r["wave"] == step["wave"]], 1
            current, act = [r for r in rows if r["wave"] <= step["wave"]], arrived[0]["act"]
        else:
            arrived, sign = [r for r in rows if r["id"] in retired], -1
            current, act = [r for r in rows if r["id"] not in retired], manifest["retire"]["act"]
        run_id = epoch["run"]["run_id"]
        [(counts,)] = reads.query(COUNTS, {"corpus": corpus, "epoch": epoch["epoch"]})
        [(single, concepts, largest, members)] = reads.query(SHAPE, {"corpus": corpus})
        [(metrics,)] = reads.query(METRICS, {"run": run_id})
        sealed, finished = (
            datetime.fromisoformat(at) for at in (epoch["batch"]["sealed_at"], epoch["run"]["finished_at"])
        )
        found: dict[str, Any] = {
            "act": act,
            "epoch": epoch["epoch"],
            "batch": epoch["through_batch_seq"],
            "seal_to_run_seconds": round((finished - sealed).total_seconds(), 1),
            "frame": frame.name if frame.exists() else None,
            "tokens": reads.tokens(),
            "shape.single": single / concepts if concepts else None,
            "shape.top10": largest / members if members else None,
        }
        parts = {"arrived": composition(arrived, sign), "corpus": composition(current)}
        for name, part in parts.items():
            found |= {f"{name}.{kind}": part[kind] for kind in ("documents", "chunks", "characters")}
            found |= {f"{name}.{kind}.{v}": part[label][v][kind] for label in LABELLINGS[1:]
                      for v in part[label] for kind in ("documents", "chunks")}  # fmt: skip
        found |= flat("counts", counts or {}) | flat("run", metrics or {})
        found |= {f"{m['layer']}.{m['marker']}": m["value"] for m in step["health"]["markers"]}
        found |= flat("labels", agreements(reads.query(LABELS, {"corpus": corpus, "run": run_id}), labels))
        return {"statistics": found} | parts

    return each


def run(
    api: httpx.Client,
    corpus: str,
    folder: Path,
    out: Path,
    reads: Reads,
    sleep: loader.Sleep = time.sleep,
    polls: int = waves.POLLS,
) -> None:
    """The set in `folder` loaded into `corpus` wave by wave, each step recorded into `out`; a run's folder holds one
    set's run (`set.json`, with the gateway's token counter at its start), and a re-run resumes it."""
    data = (folder / "manifest.json").read_bytes()
    manifest, digest = json.loads(data), hashlib.sha256(data).hexdigest()
    documents = documents_of(folder, manifest)
    out.mkdir(parents=True, exist_ok=True)
    if begins := not (mark := out / "set.json").exists():  # with the gateway's counter as the run begins, for `table`
        begun = json.dumps({"manifest": digest, "corpus": corpus, "tokens": reads.tokens()})
    elif (held := json.loads(mark.read_text(encoding="utf-8")))["manifest"] != digest or held["corpus"] != corpus:
        raise SystemExit(f"{out} holds the run of another set or corpus")
    api.put(f"/v1/corpora/{corpus}", json={"title": corpus}).raise_for_status()
    of = {"name": "lifelong", "version": None, "sha256": digest}
    if begins or (out / "run.json").exists():  # a run from before there was a record goes on without one
        leave(out, suite="lifelong", dataset=of, profiles=bindings(api, corpus))
    if begins:  # after the record, so that a start that fails is begun again and not taken for a run without one
        mark.write_text(begun, encoding="utf-8")
    rows: list[Row] = manifest["documents"]
    parts: list[list[loader.Document]] = [[] for _ in range(max(row["wave"] for row in rows))]
    for row, document in zip(rows, documents, strict=True):
        parts[row["wave"] - 1].append(document)
    titles = {row["id"]: row["title"] for row in rows}
    retire = (len(parts), [titles[i] for i in manifest["retire"]["ids"]]) if "retire" in manifest else None
    waves.load(api, corpus, parts, out, sleep, polls, retire, recorder(manifest, corpus, out, reads))


def moved(before: dict[str, Any], after: dict[str, Any]) -> float | None:
    """The median distance the communities on both maps travelled, as a share of the map's diameter (2); a step's map is
    its top level only (`waves.settled`)."""
    old, new = ({n["node_ref"]: (n["x"], n["y"]) for n in found["nodes"]} for found in (before, after))
    both = [math.dist(old[ref], new[ref]) for ref in old.keys() & new.keys()]
    return round(statistics.median(both) / 2, 4) if both else None


HEADER = [
    "| Act: what arrived | Corpus: documents · tokens read, millions | Graph: concepts · `RELATED_TO` pairs"
    " | Map: domains (level 2) · groups (level 1) | Largest domain, % | Single-membership concepts, %"
    " | Topic purity of the groups, % | Language split, % · centring moves |",
    "|---|---:|---:|---:|---:|---:|---:|---:|",
]
SHOWN = (  # the statistics of the table's columns, beside the tokens read
    "labels.documents",
    "latent.concepts",
    "latent.related_edges",
    "supergraph.communities_l2",
    "supergraph.communities_l1",
    "supergraph.share_max_l2",
    "shape.single",
    "labels.l1.topic.purity",
    "labels.language_split",
    "latent.centring_shift_count",
)
DEFINITIONS = [
    "**Tokens read** is cumulative: the tokens the embedding model reported for the corpus's chunks since the run"
    " began, the overlap two neighbouring chunks share counted in both; a retirement lowers the documents, not them.",
    "**Topic purity** is the share of current chunks whose level-1 group's most frequent topic is their own; it rises"
    " as groups get smaller, so it is read with the map's column. The chance-corrected AMI is in `epochs.csv`.",
    "**Corpus: documents** are the current chunks' documents in the database: a document the stack failed, or retired,"
    " is not among them.",
    "**Graph** counts the served run's active concepts and the pairs between them: a concept a retirement left without"
    " a chunk is not among them, though the epoch's `counts` (in `epochs.csv`) still hold it.",
    "**Language split** is 100 × level 1's AMI against language inside each topic the corpus holds in more than one"
    " language, the topics' mean by their chunks: 0, a topic's languages share its groups; 100, each of its groups"
    " holds one language. A dash: no such topic yet.",
    "**Centring moves** count the moves of the adaptive centring's frame so far (`centring_shift_count`).",
]


def number(value: Any) -> str:
    return "–" if value is None else f"{value:,.0f}"


def percent(value: Any, digits: int = 0) -> str:
    return "–" if value is None else f"{100 * value:.{digits}f}"


def table(folder: Path, out: Path) -> tuple[Path, Path]:
    """`acts.md` and `epochs.csv` of the run in `out`, from its step files."""
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    files = sorted(out.glob("wave-*.json"), key=lambda path: int(path.stem.split("-")[1]))
    files += [out / "retirement.json"] if (out / "retirement.json").exists() else []
    lines: list[dict[str, Any]] = []
    read, counted, before = 0.0, json.loads((out / "set.json").read_text(encoding="utf-8"))["tokens"], None
    for path in files:
        step = json.loads(path.read_text(encoding="utf-8"))
        found = step["statistics"]
        tokens = found.get("tokens") or 0.0
        read, counted = read + (tokens - counted if tokens >= counted else tokens), tokens  # a fall: a restart from 0
        shift = None if before is None else moved(before, step["map"])
        lines.append({"step": path.stem, "tokens_read": read, "moved": shift} | found)
        before = step["map"]
    columns = list(dict.fromkeys(key for line in lines for key in line))
    with (epochs := out / "epochs.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, columns)
        writer.writeheader()
        writer.writerows(lines)
    last = {line["act"]: line for line in lines}
    rows, kept = [], []
    for act in manifest["acts"]:
        if (line := last.get(act["act"])) is None:
            continue
        s: dict[str, Any] = {key: line.get(key) for key in ("act", "tokens_read", *SHOWN)}
        kept.append(s)
        cells = [
            f"{act['act']} · {act['arrives']} — {act['shows']}",
            f"{number(s['labels.documents'])} · {s['tokens_read'] / 1e6:.2f}",
            f"{number(s['latent.concepts'])} · {number(s['latent.related_edges'])}",
            f"{number(s['supergraph.communities_l2'])} · {number(s['supergraph.communities_l1'])}",
            percent(s["supergraph.share_max_l2"]),
            percent(s["shape.single"]),
            percent(s["labels.l1.topic.purity"]),
            f"{percent(s['labels.language_split'], 1)} · {number(s['latent.centring_shift_count'])}",
        ]
        rows.append("| " + " | ".join(cells) + " |")
    if (record := out / "run.json").exists() and files:  # a run from before there was one has none
        began = datetime.fromisoformat(json.loads(record.read_text(encoding="utf-8"))["started"])
        ended = datetime.fromisoformat(json.loads(files[-1].read_text(encoding="utf-8"))["epoch"]["run"]["finished_at"])
        leave(out, seconds=round((ended - began).total_seconds()), metrics={"acts": kept})
    text = ["# The lifelong demonstration: the acts", ""]
    text += [f"Run `{out.name}`; one row an act, read at its last epoch.", ""]
    (acts := out / "acts.md").write_text("\n".join([*text, *HEADER, *rows, "", *DEFINITIONS, ""]), encoding="utf-8")
    return acts, epochs


def database(url: str) -> Query:
    """A query on the database at `url`, a connection each: a run lasts hours."""

    def query(sql: str, params: dict[str, Any]) -> list[tuple[Any, ...]]:
        with psycopg.connect(url) as conn:
            return conn.execute(sql, params).fetchall()

    return query


def gateway() -> float:
    """The embedding model's tokens the gateway has counted for ingestion since its start (`demo.metrics`)."""
    return sum(value for name, label, value in demo.metrics() if name == TOKENS and label.get("caller") == CALLER)


def framer(page: str, corpus: str) -> Callable[[int, Path], None]:
    """An epoch's frame by `frame.mjs`, with the browser `IG_BROWSER` names; none without one."""

    def frame(epoch: int, path: Path) -> None:
        if not os.environ.get("IG_BROWSER"):
            return
        path.unlink(missing_ok=True)
        command = ["node", str(FRAME), page, corpus, str(epoch), str(path)]
        done = subprocess.run(command, capture_output=True, text=True, timeout=300)
        if done.returncode or not path.exists():
            raise SystemExit(f"the frame of epoch {epoch}: {done.stderr.strip()[-800:] or 'none written'}")

    return frame


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    built = commands.add_parser("build", help="the set from the saved pools")
    built.add_argument("out", type=Path, help="the set's folder, new")
    built.add_argument("--pool", action="append", required=True, metavar="CODE=FOLDER", help="a genre's saved texts")
    built.add_argument("--titles", action="append", type=Path, default=[], help="manifests naming texts by hash")
    built.add_argument("--scenario", type=Path, default=SCENARIO)
    wrote = commands.add_parser("list", help="the set's file of records, for one that was built before")
    wrote.add_argument("folder", type=Path, help="the set's folder")
    ran = commands.add_parser("run", help="the set loaded wave by wave, each epoch recorded")
    ran.add_argument("api", help="the API's base URL, the edge proxy's, which serves the page too")
    ran.add_argument("corpus_id")
    ran.add_argument("folder", type=Path, help="the set's folder")
    ran.add_argument("out", type=Path, help="the run's folder, under evals/runs/")
    ran.add_argument(
        "--minutes", type=float, default=waves.POLL * waves.POLLS / 60, help="a step's deadline: its every wait"
    )
    tabled = commands.add_parser("table", help="acts.md and epochs.csv of a run")
    tabled.add_argument("folder", type=Path)
    tabled.add_argument("out", type=Path)
    args = parser.parse_args()
    if args.command == "build":
        pools = {code: Path(folder) for code, _, folder in (pool.partition("=") for pool in args.pool)}
        build(args.scenario, pools, args.titles, args.out)
    elif args.command == "list":
        manifest = json.loads((args.folder / "manifest.json").read_text(encoding="utf-8"))
        (args.folder / "documents.jsonl").write_bytes(records(manifest))
    elif args.command == "table":
        print(*table(args.folder, args.out), sep="\n")
    else:
        token, url = os.environ.get("IG_API_TOKEN", "").strip(), os.environ.get("IG_ADMIN_DATABASE_URL", "")
        if not token or not url or not os.environ.get("COMPOSE_PROJECT_NAME"):  # the stack's gateway counts the tokens
            parser.error("IG_API_TOKEN (an admin's), IG_ADMIN_DATABASE_URL and COMPOSE_PROJECT_NAME are needed")
        reads = Reads(database(url), gateway, framer(args.api, args.corpus_id))
        polls = max(1, round(args.minutes * 60 / waves.POLL))
        with httpx.Client(base_url=args.api, headers={"Authorization": f"Bearer {token}"}, timeout=60) as api:
            run(api, args.corpus_id, args.folder, args.out, reads, polls=polls)


if __name__ == "__main__":
    main()
