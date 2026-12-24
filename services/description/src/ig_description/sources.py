"""What a description of version 3 is written from (06 §7.5; `docs/agent/02` §5.2; PL-138): the numbered sources that
the prompt shows, that the text's marks `[n]` name, and that the summary's row stores.

A topic's sources are documents. Its documents are ranked as navigation lists them (`ig_common.documents`), by their
share of its membership weight; those with at least `context.document_floor` of their current chunks in the topic come
first, and the list is filled by share alone up to `context.documents`. A source's text is the document's current chunks
in the topic, in their order in the document: an overlap of two chunks once, chunks left out between two marked `[…]`.
A node without a document to rank, its chunks weighing nothing, takes the documents of its representative chunks, with
a share of 0.

A community's sources are its parts (`docs/agent/02` §5.3): the `context.parts` largest by memberships, or, under
`part_selection` `diverse`, each next the least tied to those before it. A part with a fresh description of the profile
gives that, and one of a domain only its first paragraph, before its passport, since the rest speaks of sources of its
own that the domain would take for its (PL-144); any other gives its passport: its terms, its names by type and its
representative chunks. Beside them stand what joins the parts (the terms and the names two of them hold, their ties in
the run's graph), what leads outside them, the other parts by title, the documents under the parts, and the figures.
Where the sources are the whole of a topic or a community, `whole` says so by their count (PL-146). A community without
a part to read takes the representative chunks' documents too. Under `context.missing_parts` `generate` the parts
without such a description are written before the node, and `missing` says which (PL-142)."""

import itertools
import re
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import psycopg
from ig_common import documents, forms
from psycopg.rows import dict_row, tuple_row

GAP = "\n[…]\n"  # chunks of the document between two of the topic's that are not in the topic
PLACED = """
SELECT c.document_id, d.title, c.chunk_id, c.section_id, c.ordinal, c.char_start, c.char_end, c.text
FROM ingestion_api.chunks_v1 c JOIN ingestion_api.documents_v1 d USING (document_id)
WHERE c.corpus_id = %(corpus)s AND c.batch_seq IS NOT NULL AND c.retired_batch_seq IS NULL
"""
# A topic's documents without navigation's `document_share`, whose join reads every membership of all of them; in the
# rank's order, which a subquery's own ORDER BY does not promise
RANKED = f"""SELECT document_id, title, chunks, share, chunk_id, current_chunks
FROM ({documents.RANKED}) AS ranked ORDER BY share DESC, document_id"""
MEMBERS = f"""{PLACED}
    AND c.document_id = ANY(%(documents)s)
    AND EXISTS (SELECT FROM graph_api.chunk_concepts_v1 m
                WHERE (m.corpus_id, m.chunk_id, m.concept_id) = (c.corpus_id, c.chunk_id, %(id)s))
ORDER BY c.document_id, c.ordinal
"""
REPRESENTATIVE = f"{PLACED} AND c.chunk_id = ANY(%(chunks)s) ORDER BY c.document_id, c.ordinal"

HELD = """
SELECT m.concept_id, m.community_id, c.member_count FROM analytics_api.community_members_v1 m
JOIN graph_api.concepts_v1 c ON c.concept_id = m.concept_id
WHERE m.run_id = %(run)s AND m.community_id IN (
    SELECT %(id)s::bigint
    UNION ALL
    SELECT community_id FROM analytics_api.communities_v1 WHERE run_id = %(run)s AND parent_id = %(id)s)
"""
PARTS = """
SELECT p.node_ref, p.top_terms, p.top_entities, p.entity_profile, p.medoid_chunks, s.title, s.text, s.sources,
       coalesce(s.state = 'fresh' AND s.summary_profile = %(profile)s, false) AS described,
       coalesce(s.state = 'failed' AND s.error->>'code' = 'content_rejected', false) AS declined
FROM description.passports p
LEFT JOIN description.summaries s ON (s.corpus_id, s.node_ref) = (p.corpus_id, p.node_ref) AND s.state <> 'closed'
WHERE p.corpus_id = %(corpus)s AND p.node_ref = ANY(%(refs)s)
"""
TIES = """
WITH ties AS (
    SELECT lo, hi, weight, w_semantic, w_entity FROM ({edges}) e WHERE lo = ANY(%(inside)s) AND hi = ANY(%(inside)s)
)
SELECT * FROM ties
WHERE lo = ANY(%(ranked)s) AND hi = ANY(%(ranked)s) OR weight = (SELECT max(weight) FROM ties)
"""  # the ties between a community's `ranked` parts, and the heaviest between any two
CONCEPT_TIES = TIES.format(
    edges="SELECT concept_lo AS lo, concept_hi AS hi, weight, w_semantic, w_entity"
    " FROM analytics_api.supergraph_edges_v1 WHERE run_id = %(run)s"
)
COMMUNITY_TIES = TIES.format(
    edges="SELECT community_lo AS lo, community_hi AS hi, weight, weight AS w_semantic, 0 AS w_entity"
    " FROM analytics_api.community_edges_v1 WHERE run_id = %(run)s"
)
# What at least two of the described parts hold, and what leads outside them, from the member concepts' stored counts:
# terms by their weight at the community's level, names by their count times the part of all their mentions it is, of
# their count in the community where that is more: a chunk counts once for every topic that holds it
LEADING = """
SELECT * FROM (
    (SELECT true AS shared, item, whole AS chunks, whole_part AS of_item, whole_score AS score FROM scored
     WHERE parts > 1 ORDER BY score DESC, item LIMIT %(shared)s)
    UNION ALL
    (SELECT false, item, outside, outside_part, outside_score AS score FROM scored
     WHERE outside > 0 ORDER BY score DESC, item LIMIT %(rest)s)
) led ORDER BY shared DESC, score DESC, item
"""
COUNTED = """
SELECT {item} AS item, sum({count}) AS whole, coalesce(sum({count}) FILTER (WHERE g.part IS NULL), 0) AS outside,
       count(DISTINCT g.part) AS parts
FROM unnest(%(concepts)s::text[], %(parts)s::integer[]) AS g (concept, part)
JOIN {table} n ON n.corpus_id = %(corpus)s AND n.node_ref = g.concept GROUP BY 1
"""
TERMS = f"""
WITH counted AS ({COUNTED.format(item="n.term", count="n.tf", table="description.node_terms")}), scored AS (
    SELECT c.*, null AS whole_part, null AS outside_part, whole * ln(1 + s.terms_total::float8 / s.nodes / t.f)
           AS whole_score, outside * ln(1 + s.terms_total::float8 / s.nodes / t.f) AS outside_score
    FROM counted c JOIN description.term_totals t ON (t.corpus_id, t.level, t.term) = (%(corpus)s, %(level)s, c.item)
    JOIN description.level_stats s ON (s.corpus_id, s.level) = (t.corpus_id, t.level)
) {LEADING}"""
NAMES = f"""
WITH counted AS ({COUNTED.format(item="n.entity_id", count="n.chunks", table="description.node_entities")}), placed AS (
    SELECT e.canonical_form AS item, c.whole, c.outside, c.parts,
           c.whole::float8 / greatest(c.whole, d.mention_degree) AS whole_part,
           c.outside::float8 / greatest(c.whole, d.mention_degree) AS outside_part
    FROM counted c JOIN graph_api.entity_nodes_v1 d ON d.entity_id = c.item
    JOIN entity_api.entities_v1 e ON e.entity_id = c.item
), scored AS (
    SELECT *, whole * whole_part AS whole_score, outside * outside_part AS outside_score FROM placed
) {LEADING}"""
RUN = "SELECT basis->>'run_id' FROM description.passports WHERE (corpus_id, node_ref) = (%s, %s)"
LABEL_TERMS, LABEL_CHARS = 3, 100  # the top terms that name a node without a title; a label's length
ROUND = str.maketrans("[]", "()")  # square brackets are for the request's own marks
NUMBERED = re.compile(r"\[[^\[\]]*\d[^\[\]]*\]")  # any bracket with a number in it, which a reader takes for a mark
MARKED = re.compile(r"(?:\[\d+\])+")  # a described part's own marks, which name its sources and not this node's
CLOSES = re.compile(r"<\s*/\s*source", re.IGNORECASE)
Row = dict[str, Any]
Fields = dict[str, str]  # of the user template
Listed = list[tuple[str, str, str]]  # nodes named and not described: each one's reference, title and share


def closed(text: str) -> str:
    """Text of the corpus as the prompt holds it: untrusted, it closes no source (06 §4)."""
    return CLOSES.sub("<source", text)


def line(given: str) -> str:
    """A title or a name of the corpus as the prompt holds it: one of several lines is no line of the prompt's own, and
    a number in its brackets is no mark."""
    return closed(" ".join(given.translate(ROUND).split()))


@dataclass(frozen=True)
class Source:
    """One source: what the row stores of it, and what the prompt shows."""

    ref: str
    title: str
    share: float  # its part of the node, by membership weight
    of_item: float | None  # of a document: the part of its current chunks that is in the node, as the floor reads it
    figures: str
    pieces: list[str]  # its text, cut between two of them only
    read: str | None = None  # of a part: `description` or `passport`, what stands for it
    chunk_id: int | None = None  # of a document: its heaviest chunk in the node, where a reader opens it (PL-141)

    def __len__(self) -> int:
        return sum(map(len, self.pieces))

    def shown(self, number: int, keep: int) -> str:
        """The source as the prompt numbers it, its text cut from its end to at most `keep` characters: to whole
        pieces, or within the first one when that alone is longer."""
        whole = bisect_right(list(itertools.accumulate(map(len, self.pieces))), keep)
        text = "".join(self.pieces[:whole]) if whole else self.pieces[0][:keep]
        text = NUMBERED.sub(lambda bracket: bracket[0].translate(ROUND), closed(text))
        return f"[{number}] {line(self.title)} ({self.figures})\n<source>\n{text}\n</source>"

    def stored(self) -> dict[str, Any]:
        given = {"ref": self.ref, "title": self.title, "share": self.share, "of_item": self.of_item}
        given |= {"as": self.read, "chunk_id": self.chunk_id}
        return {k: v for k, v in given.items() if v is not None}


def passes(document: Row, floor: float) -> bool:
    """Whether at least `floor` of a ranked document's current chunks are in the topic."""
    return bool(document["chunks"] / document["current_chunks"] >= floor)


def chosen(ranked: Sequence[Row], count: int, floor: float) -> list[Row]:
    """The `count` documents a topic is described from, of its documents in their rank: first those with at least
    `floor` of their current chunks in it, then by share alone; in their rank."""
    order = sorted(range(len(ranked)), key=lambda n: not passes(ranked[n], floor))
    return [ranked[n] for n in sorted(order[:count])]


def extract(chunks: Sequence[Row]) -> list[str]:
    """A document's `chunks`, in their order in it, as the pieces of one text."""
    pieces = [chunk["text"] for chunk in chunks[:1]]
    for before, chunk in itertools.pairwise(chunks):
        repeated = before["char_end"] - chunk["char_start"]
        if chunk["section_id"] == before["section_id"] and repeated >= 0:
            pieces.append(chunk["text"][repeated:])
        else:  # the splitter drops the white space between two chunks that follow each other
            pieces.append(("\n" if chunk["ordinal"] == before["ordinal"] + 1 else GAP) + chunk["text"])
    return pieces


def topic(conn: psycopg.Connection, named: Row, given: Row) -> tuple[list[Source], Fields, Listed]:
    """The sources of the concept `named` names under the profile's `context`, and its figures for the prompt; no
    source when it has no document to rank."""
    rows = conn.cursor(row_factory=dict_row)
    every = named | {"type": "concept", "cover": 2, "limit": 2**31 - 1}  # no share before a document reaches 2
    ranked = rows.execute(RANKED, every).fetchall()
    count, floor = given["documents"], given["document_floor"]
    picked = chosen(ranked, count, floor)
    texts = _by_document(rows.execute(MEMBERS, named | {"documents": [r["document_id"] for r in picked]}).fetchall())
    made = [
        Source(
            f"document:{r['document_id']}",
            r["title"],
            r["share"],
            r["chunks"] / r["current_chunks"],
            f"{r['share']:.0%} of the subject; {r['chunks']} of its {r['current_chunks']} passages are in the subject",
            extract(texts[r["document_id"]]),
            chunk_id=r["chunk_id"],
        )
        for r in picked
        if r["document_id"] in texts  # retired since the ranking was read
    ]
    passing = sum(passes(r, floor) for r in ranked)
    figures = (
        f"{sum(r['chunks'] for r in ranked)} passages of {len(ranked)} documents; the sources hold"
        f" {sum(s.share for s in made):.0%} of the subject; documents with at least {floor:.0%} of their passages in"
        f" it: {passing}"
    )
    whole = {"whole": f"documents: {len(made)} of {len(ranked)}"} if len(made) == len(ranked) else {}
    return made, {"figures": figures} | whole, []


def representative(
    conn: psycopg.Connection, named: Row, given: Row, chunks: Sequence[int]
) -> tuple[list[Source], Fields, Listed]:
    """The documents of a node's representative `chunks`, in the order the passport ranks them, as its sources."""
    listed = list(chunks[: given["chunks"]])
    rows = conn.cursor(row_factory=dict_row).execute(REPRESENTATIVE, named | {"chunks": listed}).fetchall()
    found = sorted((min(listed.index(c["chunk_id"]) for c in of), of) for of in _by_document(rows).values())
    held = "passages that represent the subject"
    made = [
        Source(f"document:{of[0]['document_id']}", of[0]["title"], 0.0, None, held, extract(of), chunk_id=listed[first])
        for first, of in found[: given["documents"]]
    ]
    figures = "the sources are documents of the passages that represent the subject; their share of it is not known"
    return made, {"figures": figures}, []


@dataclass(frozen=True)
class Parts:
    """A community's parts in the run its passport is based on, by their ids."""

    leaf: bool  # of level 1, whose parts are concepts
    part_of: dict[int, int]  # each member concept's part
    weights: Counter[int]  # the parts' memberships
    ranked: list[int]  # the largest that can be read: the sources and those listed after them
    passports: dict[int, Row]  # of the largest, with what their summaries' rows say
    ties: dict[tuple[int, int], list[float]]
    chosen: list[int]  # its sources


def parts_of(conn: psycopg.Connection, named: Row, given: Row) -> Parts:
    """The parts of the community `named` names, and which of them it is described from under the `context` `given`."""
    rows = conn.cursor(row_factory=tuple_row)
    held = rows.execute(HELD, named).fetchall()
    leaf = all(community == named["id"] for _, community, _ in held)
    part_of = {concept: concept if leaf else community for concept, community, _ in held}
    weights = Counter[int]()
    for concept, _, count in held:
        weights[part_of[concept]] += count
    kind = "concept" if leaf else "community"
    ranked = sorted(weights, key=lambda part: (-weights[part], part))[: given["parts"] + given["children"]]
    found = _passports(conn, named, [f"{kind}:{p}" for p in ranked])
    passports = {int(ref.split(":")[1]): passport for ref, passport in found.items()}
    ranked = [p for p in ranked if p in passports and (passports[p]["title"] or passports[p]["top_terms"])]
    inside = named | {"inside": list(weights), "ranked": ranked}
    ties = {(lo, hi): of for lo, hi, *of in rows.execute(CONCEPT_TIES if leaf else COMMUNITY_TIES, inside)}
    chosen = selected(ranked, given["parts"], ties, given["part_selection"] == "diverse")
    return Parts(leaf, part_of, weights, ranked, passports, ties, chosen)


def missing(
    conn: psycopg.Connection, corpus: str, nodes: Sequence[str], profile: tuple[str, dict[str, Any]]
) -> list[list[str]]:
    """What is written before `nodes` under a `profile` of version 3 whose `context.missing_parts` is `generate`: the
    parts they are described from that have no description to read, and those parts' own, the topics and then the
    communities. A part the model declined is not among them; it is read as its passport."""
    profile_id, config = profile
    below: dict[str, list[str]] = {"concept": [], "community": []}
    asked = config.get("prompt", {}).get("version") == 3 and config["context"].get("missing_parts") == "generate"
    waiting = list(nodes) if asked else []
    while waiting:
        kind, id_ = (node := waiting.pop(0)).split(":")
        if kind == "concept":
            continue
        found = conn.cursor(row_factory=tuple_row).execute(RUN, (corpus, node)).fetchone()
        if found is None:
            continue
        named = {"corpus": corpus, "id": int(id_), "run": found[0], "profile": profile_id}
        parts = parts_of(conn, named, config["context"])
        rows = [parts.passports[p] for p in parts.chosen]
        refs = [r["node_ref"] for r in rows if not r["described"] and not r["declined"]]
        below["concept" if parts.leaf else "community"] += refs
        waiting += [] if parts.leaf else refs
    return [list(dict.fromkeys(level)) for level in below.values() if level]


def community(conn: psycopg.Connection, named: Row, given: Row) -> tuple[list[Source], Fields, Listed]:
    """The parts that the community `named` names is described from under the profile's `context`, what the prompt says
    beside them, and its next largest parts; no source when no part has a passport to read."""
    of = parts_of(conn, named, given)
    leaf, part_of, weights, ranked, passports = of.leaf, of.part_of, of.weights, of.ranked, of.passports
    parts, whole, kind = of.chosen, sum(weights.values()) or 1, "concept" if leaf else "community"
    if not parts:
        return [], {}, []
    others = [p for p in ranked if p not in parts]
    read = [passports[p] for p in parts]
    below = _passports(conn, named, [s["ref"] for p in read if p["described"] for s in p["sources"]])
    shown = [m["chunk_id"] for p in (*read, *below.values()) for m in p["medoid_chunks"]]
    rows = conn.cursor(row_factory=dict_row).execute(REPRESENTATIVE, named | {"chunks": shown})
    chunks = {r["chunk_id"]: r for r in rows}
    made = [_part(passports[p], weights[p] / whole, chunks, given["min_words"], whole=leaf) for p in parts]
    numbers = {part: number for number, part in enumerate(parts, 1)}
    counts = named | {"shared": given["shared"], "rest": given["rest"], "level": 1 if leaf else 2}
    counts |= {"concepts": [f"concept:{c}" for c in part_of], "parts": [numbers.get(p) for p in part_of.values()]}
    leading = {what: conn.execute(query, counts).fetchall() for what, query in (("terms", TERMS), ("names", NAMES))}
    left = len(weights) - len(parts) - len(others)
    unlisted = whole - sum(weights[p] for p in ranked)
    fields = {
        "figures": f"parts: {len(weights)}; passages, each counted once for every topic that holds it: {whole}; the"
        f" sources hold {sum(s.share for s in made):.0%} of the subject"
        + (f"; parts that are neither sources nor listed: {left}, with {unlisted / whole:.0%} of it" if left else ""),
        "shared": _led(leading, True) if len(parts) > 1 else "none: there is one source",
        "ties": _tied(numbers, of.ties),
        "rest": _led(leading, False) if len(weights) > len(parts) else "none: the sources are the whole subject",
        "documents": _under(read, below, chunks, given["documents"]),
    }
    if len(weights) == len(parts):
        fields["whole"] = f"parts: {len(parts)} of {len(weights)}"
    return made, fields, [(f"{kind}:{p}", line(label(passports[p])), f" ({weights[p] / whole:.0%})") for p in others]


def selected(
    ranked: Sequence[int], count: int, ties: Mapping[tuple[int, int], Sequence[float]], diverse: bool
) -> list[int]:
    """The `count` parts a community is described from, of its `ranked` largest: the largest, or, `diverse`, the largest
    and then each next the one with the lightest `ties` to those chosen, of equal ones the larger; in their rank."""
    chosen = list(ranked[: 1 if diverse else count])
    while len(chosen) < min(count, len(ranked)):

        def tied(part: int) -> float:
            return sum(ties[pair][0] for c in chosen if (pair := (min(part, c), max(part, c))) in ties)

        chosen.append(min((p for p in ranked if p not in chosen), key=tied))
    return [p for p in ranked if p in chosen]


def label(of: Row) -> str:
    """A node's title, else its top terms, as another node's prompt names it."""
    return (of["title"] or ", ".join(t["term"] for t in of["top_terms"][:LABEL_TERMS]))[:LABEL_CHARS]


def names(profile: Row | None, entities: Sequence[Row]) -> str:
    """A node's names for the prompt: a line per type of its entity profile, else its top entities."""
    if not profile or not profile["labels"]:
        return ", ".join(line(e["form"]) for e in entities) or "none"
    least = "at least " if profile["capped"] else ""
    return "".join(
        f"\n- {of['label']}: {least}{of['entities']} names, {of['chunks']} mentions; leading:"
        f" {', '.join(line(e['form']) for e in of['top'])}"
        for of in profile["labels"]
    )


def worded(texts: Sequence[str], floor: int) -> list[str]:
    """The passages of at least `floor` words, or the longest one when none is."""
    # ponytail: words as `forms.WORD` finds them, so a script written without spaces counts a passage as few words;
    # a tokeniser per script when a corpus in one arrives
    kept = [t for t in texts if len(forms.WORD.findall(t)) >= floor]
    return kept or sorted(texts, key=len, reverse=True)[:1]


def _passports(conn: psycopg.Connection, named: Row, refs: Sequence[str]) -> dict[str, Row]:
    """The passports of the nodes `refs`, each with its summary, by node."""
    rows = conn.cursor(row_factory=dict_row).execute(PARTS, named | {"refs": list(refs)})
    return {r["node_ref"]: r for r in rows}


def _shown(passport: Row, chunks: Mapping[int, Row], what: str) -> list[str]:
    """`what` of a passport's representative chunks, the current ones, in its order."""
    return [chunks[m["chunk_id"]][what] for m in passport["medoid_chunks"] if m["chunk_id"] in chunks]


def _part(passport: Row, share: float, chunks: Mapping[int, Row], floor: int, whole: bool) -> Source:
    """A community's part as its source, read as its passport or as its fresh description: `whole`, or its first
    paragraph and then the passport."""
    ref, figures = passport["node_ref"], f"{share:.0%} of the subject; "
    if passport["described"]:
        titles = [f'"{line(s["title"])[:LABEL_CHARS]}"' for s in passport["sources"]]  # a sentence may rest on a mark
        named = MARKED.sub(
            lambda of: ", ".join(titles[int(n) - 1] for n in re.findall(r"\d+", of[0])), passport["text"]
        )
        lead, *rest = named.split("\n\n")
        if whole:
            pieces = [lead, *(f"\n\n{paragraph}" for paragraph in rest)]
            figures += "its description, where a source is one of this part's own and none of these"
            return Source(ref, passport["title"], share, None, figures, pieces, "description")
    terms = ", ".join(t["term"] for t in passport["top_terms"]) or "none"
    pieces = [f"Terms: {terms}\nNames: {names(passport['entity_profile'], passport['top_entities'])}"]
    pieces += [f"{GAP}{text}" for text in worded(_shown(passport, chunks, "text"), floor)]
    if not passport["described"]:
        figures += "not described yet: its terms, its names and passages"
        title = label(passport | {"title": None}) or label(passport)
        return Source(ref, title, share, None, figures, pieces, "passport")
    figures += "what it is about, then its terms, its names and passages"
    pieces[0] = f"{lead}\n\n{pieces[0]}"
    return Source(ref, passport["title"], share, None, figures, pieces, "description")


def _led(leading: Mapping[str, Sequence[tuple[Any, ...]]], shared: bool) -> str:
    """The terms and the names that lead among those the parts share, or outside them; a name with its mentions there
    and the part of all its mentions that they are."""
    terms = ", ".join(term for of, term, *_ in leading["terms"] if of is shared) or "none"
    led = [(line(form), n, part) for of, form, n, part, _ in leading["names"] if of is shared]
    names = ", ".join(f"{form} ({n}, {part:.0%} of its mentions)" for form, n, part in led) or "none"
    return f"terms: {terms}; names: {names}"


def _tied(numbers: Mapping[int, int], ties: Mapping[tuple[int, int], Sequence[float]]) -> str:
    """The described parts' ties by their marks, beside the heaviest inside the community; a tie's two terms where
    names weigh in one of them."""
    if len(numbers) < 2:
        return "none: there is one source"
    by_names = any(entity for _, _, entity in ties.values())
    lines = []
    for a, b in itertools.combinations(sorted(numbers), 2):
        weight, semantic, entity = ties.get((a, b), (0, 0, 0))
        two = f" (by content {semantic:.2f}, by names {entity:.2f})" if by_names else ""
        lines.append((sorted((numbers[a], numbers[b])), f"{weight:.2f}{two}" if weight else "none"))
    told = "; ".join(f"[{a}][{b}] {said}" for (a, b), said in sorted(lines))
    heaviest = max((weight for weight, *_ in ties.values()), default=0)
    return told + (f"; the heaviest between two parts of the subject: {heaviest:.2f}" if heaviest else "")


def _under(read: Sequence[Row], below: Mapping[str, Row], chunks: Mapping[int, Row], count: int) -> str:
    """The titles of the documents under each of the parts `read`, `count` at most, by share."""

    def under(node: Row, written: bool) -> dict[str, float]:
        """Those a node's text was `written` from, through its topics for a community; without such a text those of its
        representative chunks, alike."""
        found: dict[str, float] = defaultdict(float)
        for source in (node["sources"] or ()) if written else ():  # none: written since under another version
            if source["ref"].startswith("document:"):
                found[source["title"]] += source["share"]
            elif topic := below.get(source["ref"]):  # one that has closed since has no passport
                for title, share in under(topic, source["as"] == "description").items():
                    found[title] += source["share"] * share
        own = dict.fromkeys(_shown(node, chunks, "title"))
        return found or dict.fromkeys(own, 1 / max(len(own), 1))

    documents = [under(passport, passport["described"]) for passport in read]
    listed = [sorted(of, key=of.__getitem__, reverse=True)[:count] for of in documents]
    titles = ("; ".join(line(title)[:LABEL_CHARS] for title in of) or "none" for of in listed)
    return " | ".join(f"[{number}] {of}" for number, of in enumerate(titles, 1))


def _by_document(rows: Sequence[Row]) -> dict[Any, list[Row]]:
    return {key: list(of) for key, of in itertools.groupby(rows, key=lambda row: row["document_id"])}
