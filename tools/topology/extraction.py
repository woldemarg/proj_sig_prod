"""The extractor's server against public labelled text and against itself (#278:
`docs/plans/joint-calibration-experiments.md`, stage 2 and control 3; #282: `docs/plans/scale-rehearsal-experiments.md`,
stage 3a), through the product's own client
(`ig_entity.extract.Remote`), as the `multilingual` extractor profile has the worker ask it (`entities`), with the
profile's labels unless `--labels` names others.

    extraction.py fetch <out> [--dataset NAME] [--rows N] [--languages L ..]
                                          the first N sentences of each language's test part of a public labelled set
                                          (WikiANN by default) as tokens and tags, from the dataset server
    extraction.py check <design> <sentences> <out> [--labels L ..]
                                          per language and threshold of the design's shortlist stage, the precision,
                                          recall and F1 on person, organisation and location (exact character spans),
                                          from one request a sentence at the lowest threshold
    extraction.py same <design> <texts> <out> [--seed S]
                                          control 3: the design's `controls.sample` of the export's texts asked at each
                                          of its `controls.asked` thresholds, against the lowest threshold's spans
                                          filtered by score; `passed` when no span apart is beyond the
                                          boundary
    extraction.py leak <design> <vectors> <out>
                                          #282's stage 3a: the design's `dates.sample` of the export's chunks with a
                                          link of `dates.label`, asked with the profile's labels and it, last, and
                                          without it, against `dates`' bounds (`leak`); the texts from
                                          `<vectors>.texts.json`

The server's route is `IG_EXTRACTOR_URL` and its key, where it asks for one, `IG_EXTRACTOR_KEY`, both read from the
environment and never written out. A request the route
refuses (an error that is not the server's absence) is counted and its sentence left out. Public data; no cost.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
from collections import defaultdict
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import topology

TAGS = ["O", "B-PER", "I-PER", "B-ORG", "I-ORG", "B-LOC", "I-LOC"]  # WikiANN's tags, in their order
LABELS = {"PER": "person", "ORG": "organization", "LOC": "location"}  # the profile's labels of its three
ROWS = "https://datasets-server.huggingface.co/rows"
PAGE = 100  # rows the dataset server gives at once
IN_FLIGHT = 4
Span = tuple[int, int, str]


def gold(tokens: list[str], tags: list[int]) -> tuple[str, set[Span]]:
    """The sentence as its tokens joined by spaces, and its labelled spans as character offsets: a `B-` tag, or an
    `I-` tag that does not continue a span of its type, opens a span."""
    text, spans, open_span = " ".join(tokens), set(), None
    start = 0
    for token, tag in zip(tokens, tags, strict=True):
        name = TAGS[tag]
        if name == "O" or name.startswith("B-") or open_span is None or open_span[2] != LABELS[name[2:]]:
            if open_span is not None:
                spans.add(open_span)
            open_span = None if name == "O" else (start, start + len(token), LABELS[name[2:]])
        else:
            open_span = (open_span[0], start + len(token), open_span[2])
        start += len(token) + 1
    if open_span is not None:
        spans.add(open_span)
    return text, spans


def measure(truth: list[set[Span]], found: list[list[dict[str, Any]]], thresholds: list[float]) -> dict[str, Any]:
    """Micro precision, recall and F1 at each threshold: a span of the three labels scored at or above it is right
    when the gold set holds its exact offsets and label."""
    scores = {}
    for t in thresholds:
        hit = predicted = 0
        for spans, entities in zip(truth, found, strict=True):
            kept = {
                (e["start"], e["end"], e["label"])
                for e in entities
                if e["score"] >= t and e["label"] in LABELS.values()
            }
            hit, predicted = hit + len(kept & spans), predicted + len(kept)
        total = sum(len(spans) for spans in truth)
        precision, recall = hit / predicted if predicted else 0.0, hit / total if total else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        scores[str(t)] = {"precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4)}
    return scores


def same(
    low: list[list[dict[str, Any]]], asked: dict[float, list[list[dict[str, Any]] | None]], boundary: float
) -> dict[str, Any]:
    """Control 3: per threshold, the texts whose spans asked at it equal the lowest threshold's spans scored at or
    above it, and the spans that differ; a span apart whose score, in either request, lies within `boundary` of the
    threshold is the boundary's (a request's scores may move in the last digits), any other is beyond it. A text the
    route refused at a threshold is counted there, not compared."""
    found = {}
    for t, answers in asked.items():
        equal = apart = beyond = refused = 0
        for mine, theirs in zip(low, answers, strict=True):
            if theirs is None:
                refused += 1
                continue
            scores = defaultdict(list)
            for e in [*theirs, *mine]:
                scores[e["start"], e["end"], e["label"]].append(e["score"])
            kept = {(e["start"], e["end"], e["label"]) for e in mine if e["score"] >= t}
            given = {(e["start"], e["end"], e["label"]) for e in theirs}
            differ = kept ^ given
            equal += not differ
            apart += len(differ)
            beyond += sum(all(abs(score - t) > boundary for score in scores[key]) for key in differ)
        found[str(t)] = {"texts": len(low), "equal": equal, "spans_apart": apart, "beyond_boundary": beyond}
        found[str(t)]["refused"] = refused
    return found


def leak(
    full: Sequence[list[dict[str, Any]] | None],
    reduced: Sequence[list[dict[str, Any]] | None],
    label: str,
    bounds: dict[str, float],
) -> dict[str, Any]:
    """Stage 3a's check (`docs/plans/scale-rehearsal-experiments.md`): texts asked with every label (`full`) and
    without `label` (`reduced`); a text the route refused either way is left out. `returned`: the share of the label's
    spans that another span of the reduced request overlaps; `changed`: the other spans the reduced request lacks or
    adds, apart from those over a former span of the label, over the other spans. Dropping the label `passed` when
    both are under their `bounds`, on at least one span of the label."""

    def overlaps(start: int, end: int, spans: Iterable[tuple[int, ...]]) -> bool:
        return any(start < span[1] and span[0] < end for span in spans)

    texts = spans = returned = others = changed = 0
    for mine, theirs in zip(full, reduced, strict=True):
        if mine is None or theirs is None:
            continue
        dated = [(e["start"], e["end"]) for e in mine if e["label"] == label]
        kept = {(e["start"], e["end"], e["label"]) for e in mine if e["label"] != label}
        given = {(e["start"], e["end"], e["label"]) for e in theirs}
        texts, spans, others = texts + 1, spans + len(dated), others + len(kept)
        returned += sum(overlaps(a, b, given) for a, b in dated)
        changed += len(kept - given) + sum(not overlaps(start, end, dated) for start, end, _ in given - kept)
    found = {"texts": texts, "spans": spans, "returned": round(returned / spans, 4) if spans else 0.0}
    found |= {"others": others, "changed": round(changed / others, 4) if others else 0.0}
    under = found["returned"] < bounds["returned"] and found["changed"] < bounds["changed"]
    return found | {"passed": spans > 0 and under}  # no span of the label asked again is no evidence


def requested(named: list[str], label: str) -> tuple[list[str], list[str]]:
    """Stage 3a's two requests: `named` with `label` last, and without it, whether or not `named` holds it."""
    without = [name for name in named if name != label]
    return [*without, label], without


def ask(
    texts: list[str], threshold: float, labels: list[str] | None = None
) -> tuple[list[list[dict[str, Any]] | None], int]:
    """Each text's spans at `threshold`, under the profile's labels or `labels`, none for a text the route refuses,
    and the count of those."""
    from ig_entity.extract import Remote, entities  # the entity service's client, only where a server is asked

    profile = topology.profiles("ig_entity", "multilingual")
    remote = Remote(profile, os.environ["IG_EXTRACTOR_URL"], 1, key=os.environ.get("IG_EXTRACTOR_KEY", ""))
    asked = profile | {"labels": labels or profile["labels"], "threshold": threshold}

    def one(text: str) -> list[dict[str, Any]] | None:
        try:
            return entities(remote, [text], asked)[0]
        except httpx.HTTPStatusError:
            return None

    with ThreadPoolExecutor(IN_FLIGHT) as pool:
        answers = list(pool.map(one, texts))
    return answers, sum(answer is None for answer in answers)


def fetch(dataset: str, language: str, rows: int) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    with httpx.Client(timeout=60) as source:
        for offset in range(0, rows, PAGE):
            params: dict[str, str | int] = {"dataset": dataset, "config": language, "split": "test"}
            params |= {"offset": offset, "length": PAGE}
            page = source.get(ROWS, params=params).raise_for_status().json()["rows"]
            found += [{"tokens": r["row"]["tokens"], "tags": r["row"]["ner_tags"]} for r in page]
    return found[:rows]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    got = commands.add_parser("fetch")
    got.add_argument("out", type=Path)
    got.add_argument("--dataset", default="unimelb-nlp/wikiann")
    got.add_argument("--rows", type=int, default=1000)
    got.add_argument("--languages", nargs="+", default=["uk", "ru", "en"])
    checked = commands.add_parser("check")
    controlled = commands.add_parser("same")
    for command in (checked, controlled):
        command.add_argument("design", type=Path)
        command.add_argument("input", type=Path)
        command.add_argument("out", type=Path)
    controlled.add_argument("--seed", type=int, default=0)
    checked.add_argument("--labels", nargs="+")  # the profile's when not given
    leaked = commands.add_parser("leak")
    for name in ("design", "vectors", "out"):
        leaked.add_argument(name, type=Path)
    args = parser.parse_args()
    if args.command == "fetch":
        found = {language: fetch(args.dataset, language, args.rows) for language in args.languages}
        args.out.write_text(json.dumps({"dataset": args.dataset, "sentences": found}), encoding="utf-8")
        return 0
    if args.command == "leak":
        dates = json.loads(args.design.read_text(encoding="utf-8"))["rule"]["dates"]
        with np.load(args.vectors) as data:
            links, scores, labels = data["links"], data["link_scores"], data["link_labels"]
        dated = (links[:, 2] == 0) & (labels == dates["label"]) & (scores >= dates["threshold"])
        rows = sorted(set(links[dated, 0].tolist()))
        texts = json.loads(Path(f"{args.vectors}.texts.json").read_text(encoding="utf-8"))
        chosen = [texts[row] for row in sorted(random.Random(dates["seed"]).sample(rows, dates["sample"]))]
        every, without = requested(topology.profiles("ig_entity", "multilingual")["labels"], dates["label"])
        full, refused = ask(chosen, dates["threshold"], every)
        reduced = ask(chosen, dates["threshold"], without)[0]
        leaked_at = leak(full, reduced, dates["label"], dates)
        leaked_at |= {"chunks_with_the_label": len(rows), "refused_full": refused}
        args.out.write_text(json.dumps(leaked_at, indent=1), encoding="utf-8")
        print(json.dumps(leaked_at, indent=1))
        return 0
    rule = json.loads(args.design.read_text(encoding="utf-8"))["rule"]["joint"]
    thresholds, controls = rule["shortlist"]["thresholds"], rule["controls"]
    if args.command == "check":
        given = json.loads(args.input.read_text(encoding="utf-8"))
        result: dict[str, Any] = {"dataset": given["dataset"], "f1": {}, "scores": {}, "sentences": {}, "refused": {}}
        for language, sentences in given["sentences"].items():
            pairs = [gold(s["tokens"], s["tags"]) for s in sentences]
            answers, refused = ask([text for text, _ in pairs], min(thresholds), args.labels)
            truth = [spans for (_, spans), answer in zip(pairs, answers, strict=True) if answer is not None]
            scores = measure(truth, [answer for answer in answers if answer is not None], thresholds)
            result["scores"][language], result["sentences"][language] = scores, len(truth)
            result["f1"][language], result["refused"][language] = {t: s["f1"] for t, s in scores.items()}, refused
    else:
        texts = json.loads(args.input.read_text(encoding="utf-8"))
        chosen = [texts[i] for i in sorted(random.Random(args.seed).sample(range(len(texts)), controls["sample"]))]
        low, refused = ask(chosen, min(thresholds))
        kept_texts = [text for text, answer in zip(chosen, low, strict=True) if answer is not None]
        asked = {t: ask(kept_texts, t)[0] for t in controls["asked"]}
        result = same([a for a in low if a is not None], asked, controls["boundary"])
        result |= {"refused_lowest": refused}
        result["passed"] = all(result[str(t)]["beyond_boundary"] == 0 for t in controls["asked"])
    args.out.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result if args.command == "same" else result["f1"], indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
