"""The plan of a question over the map, kept by the loop: the places that hold the passages nearest to the question, and
what the turn did in each (docs/plans/agent-plan-and-answers.md, A5G.5: a prototype, behind `context.places`)."""

import json
import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable
from dataclasses import replace
from typing import Any, NamedTuple

from ig_common.scope import REFERENCES

from ig_agent.results import Result
from ig_agent.transcript import StepRef, ToolStep
from ig_agent.workspace import entry

EVERY = 4  # calls of the model between two tellings of the places
MOST = 100  # communities that a count of the passages read is asked for
GOES = (
    'Each is gone into by a scope: `search`, `facet` and `read` take {{"all": [{{"in": ["{ref}"]}}]}}, and `describe`'
    " tells what one holds and which documents lead it. What the question asks may lie outside them too."
)
BARE = "; no description of it is written yet, and `describe` writes one"
NODES = ("community:", "concept:")
AT = "# Where this question sits on the map\n\nThe places of the passages nearest to it:\n{rows}\n{goes}"
FOURTH = " For a subject without a name, `search` or `read` in one of the places above by a `scope`."
ANY = (
    " For a subject without a name, `find_nodes` with it at `level` 1, then `search` or `read` in one of those places"
    ' by a `scope`, {"all": [{"in": ["community:7"]}]}.'
)
OPEN = (
    "Of the places on the map where this question sits, you have not looked into {places}.\nWhere one may bear on the"
    " question, `search` or `read` in it by a `scope`; pass over the others."
)
HEAD = "## Where this question sits on the map"  # of the part of the plan that the loop keeps
KEPT = re.compile(rf"\n*^{HEAD}\n(?:(?!^## ).*\n?)*", re.MULTILINE)


class Place(NamedTuple):
    """A community of the map: how many of the passages nearest to the question it holds, and how many in all; and
    whether its title is its leading words, since nothing was written of it yet."""

    ref: str
    title: str
    near: int
    size: int
    bare: bool = False


def places(found: Result) -> list[Place]:
    """Those that a facet by community counted."""
    items: list[dict[str, Any]] = [] if found.error else json.loads(found.content)["items"]
    return [
        Place(one["ref"], one["title"], one["chunks"], one["size"], one["title"] == ", ".join(one["terms"][:3]))
        for one in items
    ]


def asked(refs: Collection[str], most: int) -> dict[str, Any]:
    """The call that counts them."""
    return {"by": "community", "level": 1, "scope": {"all": [{"in": [*refs]}]}, "order": "chunks", "limit": most}


def block(some: list[Place], mark: bool = False) -> str:
    """What an opening says of them; with a `mark` at each of which nothing was written yet."""
    if not some:
        return ""
    rows = [
        f"- {one.ref}, {one.title}: {one.near} of them, {one.size} passages in all{BARE * (mark and one.bare)}"
        for one in some
    ]
    return AT.format(rows="\n".join(rows), goes=GOES.format(ref=some[0].ref))


def into(result: Result) -> Result:
    """A listing of nodes, which ends with how one of them is gone into."""
    nodes = [one["ref"] for one in result.refs if one["ref"].startswith(NODES)]
    others = [one for one in result.refs if one["ref"].startswith(("chunk:", "entity:"))]
    if result.error or result.then or others or not nodes:
        return result
    return replace(result, then=GOES.format(ref=nodes[0]))


def named(given: Any) -> set[str]:
    """The nodes that a call's arguments name, wherever they stand."""
    return {*re.findall(r"(?:community|concept):\d+", json.dumps(given))}


def counts(count: Callable[[dict[str, Any]], Result], read: list[str]) -> dict[str, int] | None:
    """How many of the passages `read` lie in each community, or None where navigation does not `count` them."""
    found = Counter[str]()
    for at in range(0, len(read), REFERENCES):
        if (result := count(asked(read[at : at + REFERENCES], MOST))).error:
            return None
        found.update({one.ref: one.near for one in places(result)})
    return found


def marked(body: str, some: list[Place], read: dict[str, int], entered: Collection[str]) -> str:
    """The plan's text with what the turn did in each place; what else stands in it is as it was. What the opening gave
    of a place is no look into it."""

    def did(one: Place) -> str:
        if (count := read.get(one.ref, 0)) > one.near:
            return f"{count} of its {one.size} passages read"
        return "looked into, and nothing more read" if one.ref in entered else "not looked into"

    rows = "\n".join(f"- {one.ref}, {one.title}: {did(one)}" for one in some)
    return f"{KEPT.sub('', body).rstrip()}\n\n{HEAD}\n\n{rows}"


def left(some: Iterable[Place], read: dict[str, int], entered: Collection[str]) -> str:
    """The lines that repeat what is open, or nothing where nothing is."""
    names = [f"{one.ref} ({one.title})" for one in some if read.get(one.ref, 0) <= one.near and one.ref not in entered]
    return OPEN.format(places="; ".join(names)) if names else ""


def record(
    question: str, refs: Iterable[StepRef], cited: Collection[str], steps: Iterable[ToolStep], found: str = ""
) -> str:
    """What a turn leaves in the plan for the next question, by its steps alone: what it read and its answer does not
    cite, by document, and the calls that found nothing; with `found`, what was written down of all that it read."""
    unused = dict[str, dict[str, None]]()
    for one in refs:
        if one.read and one.ref.startswith("chunk:") and one.ref not in cited:
            unused.setdefault(one.title or "", {})[one.ref] = None
    barren = [step for step in steps if step.tool != "notes" and not step.error and not step.refs]
    parts = [f'## Found\n\nFor "{" ".join(question.split())}":', found]
    if unused:
        parts.append(
            "Read, and not in the answer:\n\n"
            + "\n".join(f"- {title}: {', '.join(f'[{ref}]' for ref in some)}" for title, some in unused.items())
        )
    if barren:
        parts.append("## Looked, and found nothing\n\n" + "\n".join(dict.fromkeys(map(entry, barren))))
    return "\n\n".join(filter(None, parts))
