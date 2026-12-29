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
overview has no planted passage, and is no part of it. Prints shares, no name of the corpus's.
"""

import json
import os
import sys
import uuid
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from statistics import median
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
            refs, more = set[str](), dict[str, str]()
            while more is not None:
                page = self.asked("facet", by="chunk", scope={"all": [{"in": [node]}]}, limit=100, **more)
                refs |= {one["ref"] for one in page["items"]}
                more = {"cursor": page["next_cursor"]} if page.get("next_cursor") else None  # type: ignore[assignment]
            self.held[node] = refs
        return self.held[node]

    def ranked(self, query: str, level: int) -> list[str]:
        return [one["ref"] for one in self.asked("find_nodes", query=query, level=level, limit=self.leading)["nodes"]]

    def largest(self) -> list[str]:
        domains = [one["ref"] for one in self.asked("map")["nodes"]]
        under = [one for domain in domains for one in self.asked("map", parent=domain)["nodes"]]
        return [one["ref"] for one in sorted(under, key=lambda one: -len(self.chunks(one["ref"])))]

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


def main(of: str, corpus: str, out: str, leading: str = "5") -> int:
    where = {fact: set(refs) for fact, refs in json.loads((Path(out) / "where.json").read_text("utf-8")).items()}
    headers = {"Authorization": f"Bearer {os.environ['IG_API_TOKEN']}"}
    with httpx.Client(base_url=os.environ["IG_API_URL"], headers=headers, timeout=60) as client:
        rows = shares(Placed(client, corpus, int(leading)), told(of)["questions"], where)
    print("the median share of what was planted for a question\n")
    table(
        ["family", "", "questions", *(f"{way}{more}" for way in WAYS for more in ("", ", of the corpus"))],
        [[*key, len(some), *(f"{median(one):.2f}" for one in zip(*some, strict=True))] for key, some in rows.items()],
    )
    unnamed = [row for (family, _), some in rows.items() if family == NAMELESS for row in some]
    ranked, _, nearest, *_ = (median(one) for one in zip(*unnamed, strict=True))
    print(f"of the {len(unnamed)} sweeps of no name, at the median: ranked {ranked:.2f}, passages {nearest:.2f}")
    return 0 if max(ranked, nearest) >= HALF else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
