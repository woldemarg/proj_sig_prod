"""The labelled multilingual set of the topology experiments (`docs/plans/multilingual-topology-experiments.md`): for
each topic code and edition, `linked` articles whose subject every edition holds (language links from the first
edition) and `independent` members of the same category, fetched as the corpus loader fetches them
(`ig_ingestion.loader.fetch`) and written as `<nn>-<topic>-<edition>.txt`, so that the loader's path order
interleaves topics and editions, with `manifest.json` beside them. Where the spec gives an edition's `rows` a topic
(at its level or a topic's, the topic's first), the edition's independent articles are taken until the edition's
articles in the topic reach that many chunks, as the stack's `multilingual` chunking profile splits them, and the files
are numbered in three digits; `linked` may then be 0, which asks for no language link. A spec with `"rendered": true`
reads each page as the source renders it (`action=parse`), its header, notices, licence, navigation, contents and
notes' marks left out (`Rendered`): for a source whose plain extract leaves its works out (text in blocks, or
transcluded scans).

    corpus.py <spec> <out> [--user-agent AGENT]

The spec lives outside the repository; its categories name the topics, which the experiments know only by code:

    {"seed": 42, "linked": 5, "independent": 5, "min_length": 3000, "rows": {"<edition>": <chunks>, ...},
     "editions": {"<edition>": "<MediaWiki API URL>", ...},
     "topics": {"t01": {"<edition>": "<category>", ..., "exclude": ["<subcategory>", ...], "rows": {...}}, ...}}

A category's articles are its own and those of its direct subcategories but the excluded ones (a subcategory bound to
one place); a topic with `"subcategories": false` takes its categories' own articles only. A topic's draw depends on
the seed and its code alone, so a topic can be built again on its own with the same articles. An article shorter
than `min_length` characters, a disambiguation page or one the source fails to give is passed over; a topic and
edition left short of articles, or of rows, stops the build. Public pages; no cost.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import time
from collections.abc import Iterator
from html.parser import HTMLParser
from importlib.resources import files
from pathlib import Path
from typing import Any

import httpx
from ig_ingestion import splitter
from ig_ingestion.loader import DELAY, RETRIES, USER_AGENT, WAIT, Document, Sleep, _asked, fetch

BASE = {"action": "query", "format": "json", "formatversion": "2"}
BATCH = 50  # titles a MediaWiki query takes at once
[CHUNKING] = [  # the stack's chunking profile of a multilingual corpus, which counts an article's rows
    p["config"]
    for p in json.loads(files("ig_ingestion").joinpath("live.json").read_text(encoding="utf-8"))
    if p["kind"] == "chunking" and p["name"] == "multilingual"
]


def chunks(text: bytes) -> int:
    """The rows of an article's text under `CHUNKING`."""
    size, overlap, separators = CHUNKING["chunk_size"], CHUNKING["chunk_overlap"], CHUNKING["separators"]
    return len(splitter.split(text.decode(), size, overlap, separators))


def get(source: httpx.Client, url: str, params: dict[str, str], sleep: Sleep, pause: float = DELAY) -> Any:
    """One request's answer, after a pause of `pause` seconds; a 429 is waited as the loader waits it (`Retry-After`,
    within `WAIT` seconds a request)."""
    sleep(pause)
    waited, response = 0.0, source.get(url, params=params)
    while response.status_code == 429 and waited + (asked := _asked(response)) <= WAIT:
        sleep(asked)
        waited += asked
        response = source.get(url, params=params)
    return response.raise_for_status().json()


def query(source: httpx.Client, url: str, params: dict[str, str], sleep: Sleep) -> Iterator[dict[str, Any]]:
    """Every part of a query's answer, its continuation followed (`get`)."""
    more: dict[str, str] = {}
    while True:
        answer = get(source, url, BASE | params | more, sleep)
        yield answer.get("query", {})
        if "continue" not in answer:
            return
        more = answer["continue"]


def listing(source: httpx.Client, url: str, category: str, sleep: Sleep) -> list[dict[str, Any]]:
    """A category's members, articles and subcategories."""
    params = {"list": "categorymembers", "cmtitle": category, "cmtype": "page|subcat", "cmlimit": "max"}
    return [member for part in query(source, url, params, sleep) for member in part.get("categorymembers", [])]


def members(
    source: httpx.Client, url: str, category: str, exclude: set[str], sleep: Sleep, deep: bool = True
) -> list[str]:
    """The articles of `category` and, when `deep`, of its direct subcategories but those `exclude` names, sorted, once
    each."""
    found, subcategories = set(), []
    for member in listing(source, url, category, sleep):
        if member["ns"] == 14 and deep and member["title"] not in exclude:
            subcategories.append(member["title"])
        elif member["ns"] == 0:
            found.add(member["title"])
    for subcategory in subcategories:
        found.update(m["title"] for m in listing(source, url, subcategory, sleep) if m["ns"] == 0)
    return sorted(found)


def links(source: httpx.Client, url: str, titles: list[str], edition: str, sleep: Sleep) -> dict[str, str]:
    """Each title's article in `edition`, for the titles that link one."""
    found = {}
    for start in range(0, len(titles), BATCH):
        batch = "|".join(titles[start : start + BATCH])
        params = {"prop": "langlinks", "lllang": edition, "lllimit": "max", "titles": batch}
        for part in query(source, url, params, sleep):
            found.update({p["title"]: p["langlinks"][0]["title"] for p in part.get("pages", []) if p.get("langlinks")})
    return found


class Rendered(HTMLParser):
    """A rendered page's text, a paragraph a block, without scripts, styles and the elements whose class `SKIP` names.
    The source's markup closes every element it opens, which the depth of a left-out element counts on."""

    SKIP = {"ws-noexport", "noprint", "headertemplate", "metadata", "licenseContainer", "navbox", "toc", "reference"}
    VOID = {"area", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
    BLOCK = {"p", "div", "br", "li", "tr", "table", "blockquote", "pre", "dd", "dt", "h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skipped = 0  # the open elements of a left-out one

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        classes = set((dict(attrs).get("class") or "").split())
        if tag not in self.VOID and (self.skipped or tag in ("script", "style") or classes & self.SKIP):
            self.skipped += 1
        elif tag in self.BLOCK and not self.skipped:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self.skipped and tag not in self.VOID:
            self.skipped -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.skipped:
            self.parts.append(data.replace("\n", " "))  # a line break in the markup is a space

    def text(self) -> str:
        lines = (" ".join(line.split()) for line in "".join(self.parts).split("\n"))
        return "\n\n".join(line for line in lines if line)


def rendered(source: httpx.Client, title: str, sleep: Sleep, url: str) -> Document | Exception:
    """The page of `title` as the source at `url` renders it, as text (`Rendered`), under the title the source gives it,
    or the last failure of its `RETRIES` tries (an error, no page, a disambiguation page), as `fetch` tries a title."""
    params = BASE | {"action": "parse", "page": title, "prop": "text|properties", "redirects": "1"}
    failure: Exception = Exception("no try")
    for attempt in range(RETRIES):
        try:
            page = get(source, url, params | {"disableeditsection": "1"}, sleep, DELAY * 2**attempt)["parse"]
            if "disambiguation" in page.get("properties", {}):
                raise LookupError("a disambiguation page")
        except (httpx.HTTPError, ValueError, KeyError, LookupError) as error:
            failure = error
        else:
            reader = Rendered()
            reader.feed(page["text"])
            return Document(page["title"], page["title"], reader.text().encode(), "text/plain")
    return failure


Chosen = tuple[dict[str, str], dict[str, bytes], str]  # a title per edition, the texts, the kind


def take(
    source: httpx.Client,
    candidates: list[dict[str, str]],
    count: int,
    spec: dict[str, Any],
    sleep: Sleep,
    kind: str,
    rows: int | None = None,
) -> list[Chosen]:
    """The first `count` candidates (a title per edition) whose every article is long enough, with their texts; with
    `rows`, as many as it takes for their chunks to reach that many (none for fewer than one)."""
    taken: list[Chosen] = []
    held = 0
    read = rendered if spec.get("rendered") else fetch
    for candidate in candidates:
        if (len(taken) if rows is None else held) >= (count if rows is None else rows):
            break
        fetched = [read(source, title, sleep, url=spec["editions"][e]) for e, title in candidate.items()]
        texts = [t.content for t in fetched if isinstance(t, Document) and isinstance(t.content, bytes)]
        texts = [text for text in texts if len(text.decode()) >= spec["min_length"]]
        if len(texts) == len(candidate):
            taken.append((candidate, dict(zip(candidate, texts, strict=True)), kind))
            held += sum(map(chunks, texts))
    return taken


def build(spec: dict[str, Any], out: Path, source: httpx.Client, sleep: Sleep = time.sleep) -> list[dict[str, Any]]:
    """The set written into `out`, and its manifest: per file, its topic, edition, title, kind and SHA-256."""
    manifest = []
    lead, *others = spec["editions"]
    out.mkdir(parents=True, exist_ok=True)
    for topic, categories in spec["topics"].items():
        rng, exclude = random.Random(f"{spec['seed']}-{topic}"), set(categories.get("exclude", []))
        deep, rows = categories.get("subcategories", True), spec.get("rows", {}) | categories.get("rows", {})
        pool = {e: members(source, url, categories[e], exclude, sleep, deep) for e, url in spec["editions"].items()}
        linked: list[dict[str, str]] = []
        if spec["linked"]:
            found = {e: links(source, spec["editions"][lead], pool[lead], e, sleep) for e in others}
            linked = [
                {lead: t} | {e: found[e][t] for e in others} for t in pool[lead] if all(t in found[e] for e in others)
            ]
            rng.shuffle(linked)
        chosen = take(source, linked, spec["linked"], spec, sleep, "linked")
        for edition in spec["editions"]:
            used = {titles[edition]: texts[edition] for titles, texts, kind in chosen if kind == "linked"}
            rest = [{edition: t} for t in pool[edition] if t not in used]
            rng.shuffle(rest)
            need = rows[edition] - sum(map(chunks, used.values())) if edition in rows else None
            chosen += (got := take(source, rest, spec["independent"], spec, sleep, "independent", need))
            if need is not None and sum(chunks(texts[edition]) for _, texts, _ in got) < need:
                raise SystemExit(f"{topic}: too few rows in {edition}; widen its categories or lower the rows")
        manifest += write(out, topic, chosen, spec, rows)
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return manifest


def write(
    out: Path, topic: str, chosen: list[Chosen], spec: dict[str, Any], rows: dict[str, int]
) -> list[dict[str, Any]]:
    """A topic's files, numbered per edition (linked articles first) in three digits where a spec counts rows, and
    their manifest entries; a topic and edition counted by articles short of `linked` + `independent` stops the
    build."""
    entries, rank = [], dict.fromkeys(spec["editions"], 0)
    width = 3 if spec.get("rows") or any("rows" in t for t in spec["topics"].values()) else 2
    for titles, texts, kind in chosen:
        for edition, text in texts.items():
            rank[edition] += 1
            name = f"{rank[edition]:0{width}d}-{topic}-{edition}.txt"
            (out / name).write_bytes(text)
            entries.append(
                {"file": name, "topic": topic, "edition": edition, "title": titles[edition], "kind": kind}
                | {"sha256": hashlib.sha256(text).hexdigest()}
            )
    if short := [e for e, n in rank.items() if e not in rows and n < spec["linked"] + spec["independent"]]:
        raise SystemExit(f"{topic}: too few articles in {', '.join(short)}; widen its categories or lower the counts")
    return entries


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("spec", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--user-agent", default=USER_AGENT, help="sent to the article source; name a contact there")
    args = parser.parse_args(argv)
    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    with httpx.Client(headers={"User-Agent": args.user_agent}, timeout=60) as source:
        manifest = build(spec, args.out, source)
    print(f"{len(manifest)} articles in {len(spec['topics'])} topics", file=sys.stderr)


if __name__ == "__main__":
    main()
