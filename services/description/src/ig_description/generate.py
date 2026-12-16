"""The generation step (06 §7.5 steps 2 to 5, decision 24): a claimed node's summary written by the chat model.

The context is built from the node's current passport: its terms, its entities, the texts of its representative chunks,
and a numbered list of neighbouring nodes (related concepts, or the communities joined to a community by its heaviest
edges and its largest children), each named by its summary's title or its top terms, cut to 100 characters. Under a
profile with `context.children` (the prompt's version 2, PL-102) a community's largest children are its parts instead,
named by their top terms and numbered before its neighbours, and its passages are drawn from the parts' representative
chunks in turn, each chunk once, then from its own; for every node a chunk of fewer than `context.min_words` words is
passed over, and the longest is kept when every one is. The passages are cut to an equal share of characters so that the
request, and a repair's request, stays within the profile's `context.max_input_tokens`, a token estimated as
`context.chars_per_token` characters, and once they are spent the terms, the names and the list are cut from their ends.
The answer is plain text: the body, then a line `Title:` and a line `Links:` with numbers from the list. Of a streamed
answer the body goes to `delta` while it comes, and the closing lines are held back line by line (`Split`). The answer
is parsed at its end and is valid with a title, a body within `output.body_chars` and only link numbers from the list,
and, under the profile's `language` `passages`, a body in the script most of the prompt's passages are written in (none
is asked for when two scripts are tied; the repair's answer is stored in either); sentences are not counted. An invalid
answer, a cut-off one included, takes one repair request that states what failed, not streamed; a second invalid one is
`failed` (`content_rejected`), as is a refusal, without a repair; the stored error carries whether a retry can succeed
(10 §7). The links are stored as the node references their numbers stand for, with the passport's sketch and basis, the
profile, the origin and the usage of both requests. Under the corpus's term-count lock, shared, the store compares that
passport with the node's current one and stores `stale` when the current one has a newer basis and the members shifted
beyond the profile's `stale_shift` (PL-88). A failed generation's usage is counted by the gateway's metrics only: the
row's `usage` is its text's."""

import datetime as dt
import itertools
import math
import re
import unicodedata
import uuid
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

import httpx
import psycopg
from ig_common import forms, gateway
from ig_common.worker import JobFailed, envelope
from psycopg.types.json import Jsonb

from ig_description import passport, summaries

PASSPORT = """
SELECT top_terms, top_entities, medoid_chunks, members_sketch, basis FROM description.passports
WHERE (corpus_id, node_ref) = (%(corpus)s, %(node)s)
"""
TEXTS = "SELECT chunk_id, text FROM ingestion_api.chunks_v1 WHERE corpus_id = %(corpus)s AND chunk_id = ANY(%(chunks)s)"
RELATED = """
SELECT 'concept:' || other FROM (
    SELECT CASE WHEN concept_lo = %(id)s THEN concept_hi ELSE concept_lo END AS other, weight
    FROM graph_api.concept_related_v1 WHERE corpus_id = %(corpus)s AND %(id)s IN (concept_lo, concept_hi)
) related ORDER BY weight DESC, other LIMIT %(count)s
"""
BRIDGED = """
SELECT 'community:' || other FROM (
    SELECT CASE WHEN community_lo = %(id)s THEN community_hi ELSE community_lo END AS other, weight
    FROM analytics_api.community_edges_v1 WHERE run_id = %(run)s AND %(id)s IN (community_lo, community_hi)
) bridged ORDER BY weight DESC, other LIMIT %(count)s
"""
CHILDREN = """
SELECT ref FROM (
    SELECT 'community:' || community_id AS ref, community_id AS id, size AS weight FROM analytics_api.communities_v1
    WHERE run_id = %(run)s AND parent_id = %(id)s
    UNION ALL
    SELECT 'concept:' || m.concept_id, m.concept_id, c.member_count FROM analytics_api.community_members_v1 m
    JOIN graph_api.concepts_v1 c ON c.concept_id = m.concept_id
    WHERE m.run_id = %(run)s AND m.community_id = %(id)s
) children ORDER BY weight DESC, id LIMIT %(count)s
"""  # a level-2 community's level-1 communities, or a level-1 community's concepts
LABELS = """
SELECT p.node_ref, s.title, p.top_terms, p.medoid_chunks FROM description.passports p
LEFT JOIN description.summaries s ON (s.corpus_id, s.node_ref) = (p.corpus_id, p.node_ref) AND s.state <> 'closed'
WHERE p.corpus_id = %(corpus)s AND p.node_ref = ANY(%(refs)s)
"""
CURRENT = """
SELECT p.members_sketch, p.basis, (f.config->'sketch'->>'size')::int FROM description.passports p
JOIN pipeline_api.profiles_v1 f ON f.profile_id = p.passport_profile
WHERE (p.corpus_id, p.node_ref) = (%(corpus)s, %(node)s)
"""
SHARED = "SELECT pg_advisory_xact_lock_shared(hashtext('description.terms'), hashtext(%(corpus)s))"
# `concepts.LOCK`, shared: every passport writer holds it exclusively before its first write, and so before it locks a
# summary row, so a store waits for a passport being written and never meets a writer in the other order
CLOSING = ("title:", "links:")
LINE = re.compile(r"^[ \t*#_]*(title|links):(.*)$", re.IGNORECASE | re.MULTILINE | re.ASCII)  # no look-alike
LABEL_TERMS, LABEL_CHARS = 3, 100  # the top terms that name a neighbour without a title; a label's length
NO_PASSPORT = {"code": "not_found", "message": "the node has no passport", "retryable": False}
UNRATED = 3  # a profile before PL-114 has no `chars_per_token`: its bytes over three, Latin text's characters
GENERATED = "description.summaries.generated.v1"

Ask = Callable[[dict[str, Any], Callable[[str], None] | None], tuple[str, str, dict[str, int]]]
"""A chat completion of a request body: its text, its finish reason and its usage. Given a callable, the answer's text
is passed to it as it comes."""


class Invalid(Exception):
    """An answer that is not a summary of the fixed shape, and what is wrong with it."""


@dataclass(frozen=True)
class Context:
    """A generation's request and what its answer is read against."""

    messages: list[dict[str, str]]
    fields: dict[str, str]  # the user template's fields but the passages
    passages: list[str]  # the representative chunks' texts, whole
    neighbours: list[str]  # the node reference of each number of the list, from 1
    sketch: list[int]  # the member sketch of the passport the context was built from
    basis: dict[str, Any]  # and that passport's basis
    script: str | None  # the script most of the passages are written in, which the answer's must be; None: unchecked


def script(text: str) -> str | None:
    """The script most of `text`'s letters are written in, by the first word of their Unicode names (`LATIN`,
    `CYRILLIC`, `CJK`...), or None without a letter."""
    # ponytail: a script, not a language: two languages of one script pass, and a language written in two scripts
    # (kanji and kana) counts as either; a language detector when a corpus needs one
    letters = Counter(unicodedata.name(c, "?").split()[0] for c in text if c.isalpha())
    return letters.most_common(1)[0][0] if letters else None


def most(scripts: Iterable[str | None]) -> str | None:
    """The script of most of the passages, or None when none has one or two are tied (06 §12 D-2)."""
    ranked = Counter(s for s in scripts if s).most_common(2)
    return ranked[0][0] if ranked and (len(ranked) == 1 or ranked[0][1] > ranked[1][1]) else None


def tokens(text: str, ratio: float) -> int:
    """A text's tokens, estimated from its characters: `ratio` characters, the profile's `context.chars_per_token`, to
    a token, in any script."""
    # ponytail: one ratio, no tokeniser; a script the provider reads at about a character a token (kanji) is
    # underestimated, so a tokeniser, or a ratio per script, when a corpus in one arrives
    return math.ceil(len(text) / ratio)


def composed(
    prompt: dict[str, str], fields: dict[str, str], passages: Sequence[str], bound: int, ratio: float
) -> list[dict[str, str]]:
    """The request's messages, the passages cut to an equal share of characters until the estimate at `ratio`
    characters a token is within `bound`, and once they are spent the fields too, each a list in rank order, so that its
    last items go first."""
    share = max(map(len, passages), default=0)
    keep = max(map(len, fields.values()), default=0)

    def user() -> str:
        cuts = (f"[{n}] {p[:share]}" for n, p in enumerate(passages, 1))
        kept = {name: field[:keep] for name, field in fields.items()}
        return prompt["user"].format(**kept, passages="\n\n".join(cuts))

    text = user()
    while (over := tokens(prompt["system"], ratio) + tokens(text, ratio) - bound) > 0 and (share or keep):
        step = int(ratio * over)
        if share:
            share = max(0, share - max(1, step // len(passages)))
        else:
            keep = max(0, keep - max(1, step // len(fields)))
        text = user()
    return [{"role": "system", "content": prompt["system"]}, {"role": "user", "content": text}]


def context(conn: psycopg.Connection, corpus: str, node: str, config: dict[str, Any]) -> Context | None:
    """The context of `node` under the summary profile `config`, or None when the node has no passport."""
    named: dict[str, Any] = {"corpus": corpus, "node": node}
    found = conn.execute(PASSPORT, named).fetchone()
    if found is None:
        return None
    terms, entities, medoids, sketch, basis = found
    kind, id_ = node.split(":")
    given = config["context"]
    parted = "children" in given  # version 2 (PL-102); version 1 lists a community's children among its neighbours
    named |= {"id": int(id_), "count": given["neighbours"], "run": basis.get("run_id")}
    queries = [RELATED] if kind == "concept" else [BRIDGED] if parted else [BRIDGED, CHILDREN]
    refs = [ref for query in queries for (ref,) in conn.execute(query, named)]
    wanted = named | {"count": given["children"]} if parted and kind == "community" else None
    children = [ref for (ref,) in conn.execute(CHILDREN, wanted)] if wanted else []
    passports = {r: (title, top, m) for r, title, top, m in conn.execute(LABELS, named | {"refs": refs + children})}
    by_terms = {
        r: ", ".join(t["term"] for t in top[:LABEL_TERMS])[:LABEL_CHARS] for r, (_, top, _) in passports.items()
    }
    labels = {r: title[:LABEL_CHARS] if title else by_terms[r] for r, (title, _, _) in passports.items()}
    parts = [ref for ref in children if by_terms.get(ref)]  # a part is named by its terms, not its title
    neighbours = [ref for ref in refs if labels.get(ref)]
    fields = {
        "terms": ", ".join(t["term"] for t in terms) or "none",
        "entities": ", ".join(e["form"] for e in entities) or "none",
        "parts": "\n".join(f"{n}. {by_terms[ref]}" for n, ref in enumerate(parts, 1)) or "none",  # version 1 has none
        "neighbours": "\n".join(f"{n}. {labels[ref]}" for n, ref in enumerate(neighbours, len(parts) + 1)) or "none",
    }
    turns = itertools.zip_longest(*([m["chunk_id"] for m in passports[ref][2]] for ref in parts))
    drawn = [c for turn in turns for c in turn if c is not None] + [m["chunk_id"] for m in medoids]
    chunks = list(dict.fromkeys(drawn))  # the parts' in turn, then its own; each chunk once
    texts: dict[int, str] = dict(conn.execute(TEXTS, named | {"chunks": chunks}).fetchall())
    stored = [texts[c] for c in chunks if c in texts]
    floor = given.get("min_words", 0)
    # ponytail: words as `forms.WORD` finds them, so a script written without spaces counts a passage as few words;
    # a tokeniser per script when a corpus in one arrives
    kept = [t for t in stored if len(forms.WORD.findall(t)) >= floor]
    passages = (kept or sorted(stored, key=len, reverse=True)[:1])[: given["chunks"]]  # all below: the longest, first
    messages = composed(
        config["prompt"], fields, passages, given["max_input_tokens"], given.get("chars_per_token", UNRATED)
    )
    written = most(script(p) for p in passages) if config["language"] == "passages" else None
    return Context(messages, fields, passages, parts + neighbours, sketch, basis, written)


def closing(line: str) -> bool | None:
    """Whether a line is a closing one (`Title:`, `Links:`) as `LINE` reads it: None while what it holds so far could
    still become one."""
    if LINE.match(line):
        return True
    start = line.lstrip(" \t*#_")
    return None if start.isascii() and any(c.startswith(start.lower()) for c in CLOSING) else False


class Split:
    """A streamed answer's body let out as it comes, the closing lines held back however the text is cut."""

    def __init__(self) -> None:
        self.text, self.sent, self.closed = "", 0, False

    def feed(self, piece: str) -> str:
        """`piece` added to the answer; the body text it lets out."""
        start = self.sent
        self.text += piece
        while not self.closed and self.sent < len(self.text):
            begin = self.text.rfind("\n", 0, self.sent) + 1  # the line `sent` is in; past its start only if it is body
            end = self.text.find("\n", self.sent)
            judged = closing(self.text[begin : len(self.text) if end < 0 else end])
            if judged:
                self.closed = True
            elif end >= 0:
                self.sent = end + 1
            elif judged is None:
                break
            else:
                self.sent = len(self.text)
        return self.text[start : self.sent]


def valid(
    text: str, finish: str, count: int, bounds: Sequence[int], written: str | None = None
) -> tuple[str, str, list[int]]:
    """The answer's title, body and link numbers, or `Invalid` naming what fails; its body in the script `written`,
    when given."""
    if finish != "stop":
        raise Invalid(f"the answer was cut off (`{finish}`)")
    found = list(LINE.finditer(text))
    body = (text[: found[0].start()] if found else text).strip()
    named: dict[str, str] = {}
    for m in found:
        named.setdefault(m[1].lower(), m[2].strip(" \t\r*_"))
    if not named.get("title"):
        raise Invalid("it has no `Title:` line with a title")
    if "links" not in named:
        raise Invalid("it has no `Links:` line")
    low, high = bounds
    if not low <= len(body) <= high:
        raise Invalid(f"its text has {len(body)} characters, not {low} to {high}")
    if written and (wrote := script(body)) and wrote != written:  # D-2: the language of most of the passages
        raise Invalid(
            f"its text is in {wrote.title()} script, not in the {written.title()} script most of the passages are in"
        )
    numbers = list(dict.fromkeys(int(n) for n in re.findall(r"\d+", named["links"])))
    if outside := [n for n in numbers if not 1 <= n <= count]:
        raise Invalid(f"`Links:` names {outside}, not in the list 1 to {count}")
    return named["title"], body, numbers


def asked(client: httpx.Client, deadline: float, correlation: str | None = None) -> Ask:
    """The gateway's chat completion, streamed when its pieces are wanted, else whole: a retryable failure is sent again
    (a stream's, until text has come) while `deadline` (`time.monotonic`) allows, and every call, a repair's included,
    ends by it (08 §7). Each carries `correlation` as its correlation id, when given (10 §2)."""
    headers = {"X-Correlation-Id": correlation} if correlation else None

    def ask(body: dict[str, Any], piece: Callable[[str], None] | None) -> tuple[str, str, dict[str, int]]:
        if piece is not None:
            return gateway.streamed(client, body, piece, deadline, headers)
        answer = gateway.request(
            client, "POST", "/v1/chat/completions", body, headers=headers, deadline=deadline, bounded=True
        )
        [choice] = answer["choices"]
        return choice["message"]["content"], choice["finish_reason"], answer["usage"]

    return ask


def generate(
    conn: psycopg.Connection,
    corpus: str,
    node: str,
    token: dt.datetime,
    profile: tuple[str, dict[str, Any]],
    ask: Ask,
    origin: str,
    delta: Callable[[str], None] | None = None,
    correlation: str | None = None,
) -> str | None:
    """The node claimed with `token` generated under the summary `profile` (its id and configuration) and stored, the
    body passed to `delta` as it comes when given: the state written (`fresh`, `stale`, `failed`), or None when the
    claim no longer holds. An `on_demand` summary stored appends `description.summaries.generated.v1` in the store's
    transaction, under the request's `correlation` id (06 §7.5 step 5). `conn` holds no transaction across the call
    (autocommit)."""
    profile_id, config = profile
    built = context(conn, corpus, node, config)
    if built is None:
        return "failed" if summaries.fail(conn, corpus, node, token, NO_PASSPORT) else None
    body = {"model": config["route"], "messages": built.messages, "max_tokens": config["output"]["max_tokens"]}
    bound, ratio = config["context"]["max_input_tokens"], config["context"].get("chars_per_token", UNRATED)
    used: list[dict[str, int]] = []
    split = Split()

    def answered(
        messages: list[dict[str, str]], piece: Callable[[str], None] | None, written: str | None
    ) -> tuple[str, str, list[int]]:
        text, finish, usage = ask(body | {"messages": messages}, piece)
        used.append(usage)
        return valid(text, finish, len(built.neighbours), config["output"]["body_chars"], written)

    def streamed(piece: str) -> None:
        if delta is not None and (body_text := split.feed(piece)):
            delta(body_text)

    try:
        try:
            title, text, numbers = answered(built.messages, None if delta is None else streamed, built.script)
        except Invalid as first:  # the repair's request is fitted to the bound as the first one is
            prompt = config["prompt"] | {"user": config["prompt"]["user"] + "\n\n{repair}"}
            note = config["prompt"]["repair"].format(error=first)
            repair = composed(prompt, built.fields | {"repair": note}, built.passages, bound, ratio)
            # the script is held once: a node of two languages may keep the other one rather than no summary (D-2)
            title, text, numbers = answered(repair, None, None)
    except Invalid as second:
        message = f"the answer failed validation twice: {second}"
        error = {"code": "content_rejected", "message": message, "retryable": False}
        return "failed" if summaries.fail(conn, corpus, node, token, error) else None
    except JobFailed as failure:  # the gateway's not_found is a route it lacks: its configuration, not the node
        code = "upstream_error" if failure.code == "not_found" else failure.code
        error = {"code": code, "message": str(failure), "retryable": failure.retryable}
        return "failed" if summaries.fail(conn, corpus, node, token, error) else None
    usage = {k: sum(u.get(k, 0) for u in used) for k in ("prompt_tokens", "completion_tokens", "total_tokens")}
    links = [built.neighbours[n - 1] for n in numbers]
    usage["requests"] = len(used)
    made = summaries.Summary(title, text, links, built.sketch, built.basis, profile_id, origin, usage)
    with conn.transaction():
        conn.execute(SHARED, {"corpus": corpus})
        current = conn.execute(CURRENT, {"corpus": corpus, "node": node}).fetchone()
        moved = (
            current is not None
            and current[1] != built.basis
            and 1 - passport.similarity(built.sketch, current[0], current[2]) > config["stale_shift"]
        )  # the passport moved on while the model wrote, and the members shifted as the refresh would stale them
        state = "stale" if moved else "fresh"
        if not summaries.store(conn, corpus, node, token, made, state):
            return None
        if origin == "on_demand":  # pre-warming appends one event for its job (06 §7.4)
            cause = correlation or str(uuid.uuid4())
            payload = {"origin": origin, "count": 1, "summary_profile": profile_id, "node_refs": [node]}
            event = envelope(
                GENERATED,
                f"node:{node}",
                payload,
                producer="description",
                corpus_id=corpus,
                correlation_id=cause,
                causation_id=cause,
            )
            conn.execute("SELECT pipeline.publish_event(%s)", (Jsonb(event),))
        return state
