"""Whether the map can place a question (docs/plans/agent-plan-and-answers.md, S0): of what was planted for it, the
share that lies in the few nodes of the map that lead for it. No model is asked.

    IG_API_URL=<the proxy> IG_API_TOKEN=<a reader's> python places.py <set> <corpus> <run> [<nodes>]

`<run>` is a folder that `ready.py check` left `where.json` in, and `<nodes>` how many lead, five if left out. The nodes
are those that the agent's own tools give:

- **ranked**: the communities that `find_nodes` puts first for the question's words, by their best topic;
- **passages**: the communities that hold the most of the passages nearest to the question, which a turn opens with;
- **largest**: the largest communities, whatever is asked: what the other two have to beat;
- **topics**: the topics that `find_nodes` puts first.

Beside a share stands what the nodes hold of the whole corpus: five nodes of a small map hold much of anything. An
overview has no planted passage and a comparison gives no list of what to find, so neither is a part of it. Prints
shares, no name of the corpus's.
"""

import json
import os
import sys
import uuid
from collections import Counter
from collections.abc import Callable, Iterable
from pathlib import Path
from statistics import fmean, median
from typing import Any

import httpx
from agent_gate import table
from ig_agent import catalogue
from ig_agent.loop import NEAREST
from ig_agent.navigation import Navigation, Reader
from planted import told

Json = dict[str, Any]
ROOM, HALF = 1_000_000, 0.5  # characters of a result, so that none is cut; the share that S0 asks for
UNNAMED = ("subject", "question")  # what a sweep goes by that names no thing
NAMELESS = "sweep of no name"
WAYS = ("ranked", "passages", "largest", "topics")
Key = tuple[str, str]


class Placed:
    """A served corpus, by the agent's tools."""

    def __init__(self, client: httpx.Client, corpus: str, leading: int) -> None:
        self.navigation, self.corpus, self.reader = Navigation(client), corpus, Reader("", "", str(uuid.uuid4()))
        self.leading, self.held = leading, dict[str, set[str]]()

    def asked(self, name: str, **given: Any) -> Json:
        result = catalogue.run(self.navigation, name, given, self.corpus, self.reader, ROOM)
        if result.error:
            raise SystemExit(f"{name}: {result.error['message']}")
        found: Json = json.loads(result.content)
        return found

    def chunks(self, node: str) -> set[str]:
        """The passages that lie in a node."""
        if node not in self.held:
            refs = set[str]()
            more: dict[str, str] | None = {}
            while more is not None:
                page = self.asked("facet", by="chunk", scope={"all": [{"in": [node]}]}, limit=100, **more)
                refs |= {one["ref"] for one in page["items"]}
                more = {"cursor": page["next_cursor"]} if page.get("next_cursor") else None
            self.held[node] = refs
        return self.held[node]

    def ranked(self, query: str, level: int) -> list[str]:
        return [one["ref"] for one in self.asked("find_nodes", query=query, level=level, limit=self.leading)["nodes"]]

    def level(self, **given: str) -> list[str]:
        """The nodes of a level of the map: all of them, or none is read."""
        found = self.asked("map", **given)
        if found.get("truncated"):
            raise SystemExit("map: a level was cut; raise IG_NAVIGATION_MAX_NODES and IG_NAVIGATION_MAX_EDGES")
        return [one["ref"] for one in found["nodes"]]

    def largest(self) -> list[str]:
        under = [node for domain in self.level() for node in self.level(parent=domain)]
        return sorted(under, key=lambda node: -len(self.chunks(node)))

    def nearest(self, query: str, among: list[str]) -> list[str]:
        """Of some nodes, those with the most of the passages nearest to a question; the larger one where two tie."""
        near = {one["ref"] for one in self.asked("search", query=catalogue.one_thing(query), k=NEAREST)["results"]}
        counts = Counter({node: len(self.chunks(node) & near) for node in among})
        return [node for node, count in counts.most_common(self.leading) if count]


def share(facts: Iterable[set[str]], chunks: set[str]) -> float:
    """Of some planted sentences, each by the references that give it, those that stand in one of the `chunks`."""
    given = [bool(refs & chunks) for refs in facts]
    return sum(given) / len(given)


def shares(placed: Placed, questions: Iterable[Json], where: dict[str, set[str]]) -> dict[Key, list[list[float]]]:
    """By family and language, for each question that something was planted for: of each of `WAYS`, the share of it that
    the nodes hold, and that of the corpus."""
    among = placed.largest()
    whole = set[str]().union(*map(placed.chunks, among))
    rows = dict[Key, list[list[float]]]()
    for one in questions:
        facts = {fact: where[fact] for item in one.get("items", []) for fact in item["facts"]}
        if not facts:
            continue
        query, row = one["question"], list[float]()
        near, most = placed.nearest(query, among), among[: placed.leading]
        for nodes in (placed.ranked(query, 1), near, most, placed.ranked(query, 0)):
            chunks = set[str]().union(*map(placed.chunks, nodes))
            row += [share(facts.values(), chunks), len(chunks & whole) / len(whole)]
        nameless = one["family"] == "sweep" and one["by"] in UNNAMED
        rows.setdefault((NAMELESS if nameless else one["family"], one["language"]), []).append(row)
    return rows


def read(rows: dict[Key, list[list[float]]]) -> tuple[list[list[str]], bool]:
    """The table's lines, each family's and those of two groups in both languages, and whether S0 holds: of the sweeps
    without a name the better of the first two ways has half of what was planted, at the median."""

    def line(name: str, language: str, some: list[list[float]], of: Callable[[Iterable[float]], float]) -> list[str]:
        return [name, language, str(len(some)), *(f"{of(one):.2f}" for one in zip(*some, strict=True))]

    unnamed = [row for (family, _), some in rows.items() if family == NAMELESS for row in some]
    lines = [line(*key, some, median) for key, some in rows.items()]
    lines += [line(NAMELESS, "", unnamed, median), line("all, the mean", "", sum(rows.values(), []), fmean)]
    ranked, _, passages, *_ = (median(one) for one in zip(*unnamed, strict=True))
    return lines, max(ranked, passages) >= HALF


def main(of: str, corpus: str, out: str, leading: str = "5") -> int:
    where = {fact: set(refs) for fact, refs in json.loads((Path(out) / "where.json").read_text("utf-8")).items()}
    headers = {"Authorization": f"Bearer {os.environ['IG_API_TOKEN']}"}
    with httpx.Client(base_url=os.environ["IG_API_URL"], headers=headers, timeout=60) as client:
        rows = shares(Placed(client, corpus, int(leading)), told(of)["questions"], where)
    print("the median share of what was planted for a question\n")
    lines, holds = read(rows)
    table(["family", "", "questions", *(f"{way}{more}" for way in WAYS for more in ("", ", of the corpus"))], lines)
    print(f"S0 {'holds' if holds else 'does NOT hold'}: {HALF} is asked of the better of the first two ways")
    return 0 if holds else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
