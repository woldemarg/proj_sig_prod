"""A passport's parts, computed without a database (06 §3, §3.1, §5): a chunk's term counts and the class-based weight
of a node's terms, its ranked entities, its entities by type, its representative chunks and its member sketch. The
refresh jobs read the inputs and store the results."""

import hashlib
import heapq
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

import numpy as np
from ig_common.forms import lemmas, plain

LONGEST = 100  # characters of a term: a longer gram is no word, and a term stays well within `node_terms`' key (PL-75)
MARKUP = re.compile(r"\\[A-Za-z]+")  # a markup command, a backslash and letters: no word, and a break as a line's end


def stop_words(terms: Mapping[str, Any], lang: str | None) -> frozenset[str]:
    """The stop words of a chunk in `lang` under a profile's `terms`: its language's list; without a language, the
    lists `no_language` names; for a language without a list, none (G-11)."""
    lists = terms["stop_words"]
    return frozenset(w for code in (terms["no_language"] if lang is None else [lang]) for w in lists.get(code, ()))


def term_counts(text: str, stop: frozenset[str], ngrams: Sequence[int] = (1, 2), min_letters: int = 0) -> Counter[str]:
    """The n-grams of `text`'s word list in the `ngrams` range, counted line by line as `word_grams` takes them; a gram
    that holds a stop word or a word of fewer than `min_letters` letters (a word of digits only has none), or is longer
    than `LONGEST` characters, is not counted. A word is a stop word by its form before its lemma (PL-116), so a content
    word that shares a lemma with a function word is counted. A markup command is no word, and no gram spans it
    (PL-77)."""
    counts: Counter[str] = Counter()
    for line in MARKUP.sub("\n", text).split("\n"):
        forms = plain(line).split()
        w = lemmas(" ".join(forms)).split()
        out = [f in stop or sum(c.isalpha() for c in word) < min_letters for f, word in zip(forms, w, strict=True)]
        for n in range(ngrams[0], ngrams[1] + 1):
            grams = (" ".join(w[i : i + n]) for i in range(len(w) - n + 1) if not any(out[i : i + n]))
            counts.update(gram for gram in grams if len(gram) <= LONGEST)
    return counts


def kept[K: (str, int)](counts: Mapping[K, int], size: int) -> dict[K, int]:
    """The counts a node stores (`kept_per_node` of its terms, of its entities): its `size` highest, ties by key."""
    return dict(sorted(counts.items(), key=lambda tc: (-tc[1], tc[0]))[:size])


def top_terms(tf: Mapping[str, int], f: Mapping[str, int], a: float, count: int) -> list[dict[str, Any]]:
    """DE-2: `tf(x, c) · log(1 + A / f(x))` over a node's stored counts, `f` the level's totals (this node's included)
    and `a` the level's terms per node; the `count` heaviest, by weight descending, then by term."""
    ranked = sorted(((t, n * math.log1p(a / f[t])) for t, n in tf.items()), key=lambda tw: (-tw[1], tw[0]))
    return [{"term": t, "weight": w} for t, w in ranked[:count]]


def top_entities(rows: Iterable[tuple[int, str, int, float]], count: int) -> list[dict[str, Any]]:
    """DE-3 over (entity_id, form, chunks, specificity) rows, `chunks` being the number of the node's chunks that
    mention the entity: score = chunks · specificity, the `count` best, by score descending, then by entity_id."""
    ranked = sorted(((e, form, n, n * s) for e, form, n, s in rows), key=lambda r: (-r[3], r[0]))
    return [{"entity_id": e, "form": form, "chunks": n, "score": score} for e, form, n, score in ranked[:count]]


def entity_profile(
    rows: Iterable[tuple[int, str, str, int, int]], memberships: int, per_label: int, capped: bool
) -> dict[str, Any]:
    """The node's entities by type (06 §5), over (entity_id, form, label, chunks, mention_degree) rows, `chunks` being
    the number of the node's `memberships` that mention the entity and `mention_degree` of the corpus's chunks. A type's
    names are led by `chunks · of_item`, the part of the entity that lies in the node: 1 at most, as a community's
    `chunks` counts a chunk once for each member concept that holds it."""
    held: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e, form, label, n, degree in rows:
        held[label].append({"entity_id": e, "form": form, "chunks": n, "of_item": n / max(n, degree)})
    labels = []
    for label, entities in sorted(held.items(), key=lambda le: (-len(le[1]), le[0])):
        chunks = sum(e["chunks"] for e in entities)
        top = sorted(entities, key=lambda e: (-e["chunks"] * e["of_item"], e["entity_id"]))[:per_label]
        counts = {"entities": len(entities), "chunks": chunks, "density": chunks / memberships}
        labels.append({"label": label, **counts, "top": top})
    return {"entities": sum(map(len, held.values())), "capped": capped, "labels": labels}


def medoids(
    ids: Sequence[int], vectors: np.ndarray, centroid: np.ndarray, candidates: int, count: int, diversity: float
) -> list[dict[str, Any]]:
    """DE-4: among the `candidates` chunks nearest the centroid by cosine, the next is the one with the highest
    `(1 − diversity) · cos(chunk, centroid) − diversity · max cos(chunk, chosen)` (0 before the first), until `count`
    are chosen; ties go to the lower chunk_id. A chunk listed twice counts once; a zero vector has cosine 0."""
    if not ids:
        return []
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    unit = vectors / np.where(norms == 0, 1, norms)
    near = unit @ (centroid / (np.linalg.norm(centroid) or 1))
    first: dict[int, int] = {}
    for i in sorted(range(len(ids)), key=lambda i: (-near[i], ids[i])):
        first.setdefault(ids[i], i)
    pool = list(first.values())[:candidates]
    chosen: list[int] = []

    def relevance(i: int) -> float:
        redundancy = max((float(unit[i] @ unit[j]) for j in chosen), default=0.0)
        return (1 - diversity) * float(near[i]) - diversity * redundancy

    while pool and len(chosen) < count:
        best = min(pool, key=lambda i: (-relevance(i), ids[i]))
        chosen.append(best)
        pool.remove(best)
    return [{"chunk_id": ids[i], "cosine": float(near[i])} for i in chosen]


def member_hash(member: int) -> int:
    """A member id's 64-bit hash, the same in every process and version: the unkeyed BLAKE2b digest of digest size 8
    of its decimal form, read as a signed big-endian integer, so that it fits `bigint` and sorts as PostgreSQL sorts
    it."""
    return int.from_bytes(hashlib.blake2b(str(member).encode(), digest_size=8).digest(), "big", signed=True)


def sketch(members: Iterable[int], size: int) -> list[int]:
    """The `size` smallest hashes of the member ids, ascending (`members_sketch`)."""
    return heapq.nsmallest(size, {member_hash(m) for m in members})


def similarity(a: Sequence[int], b: Sequence[int], size: int) -> float:
    """The Jaccard similarity of two member sets estimated from their sketches: the share of the `size` smallest
    hashes of their union that are in both; exact when both sets have fewer than `size` members. Both sketches are
    cut at `size`. Two empty sets are the same set."""
    union = heapq.nsmallest(size, set(a) | set(b))
    both = set(a) & set(b)
    return sum(h in both for h in union) / len(union) if union else 1.0
