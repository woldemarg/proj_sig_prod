"""What a turn does with the cards of the map's nodes, and two builds of the agent held together by their passes
(docs/plans/graph-exploration.md, N3.6). No model is asked and nothing is written.

    python arms.py screened <described> <run> ... [--recorded <run> ...]
    python arms.py paired <run> ...

A `<run>` is the folder of a run of `agent_gate.py` or of `labelled.py`, and each arm in it a pass of one model. The
passes of one reading are of one profile of the agent: others are refused. The cards are those of the branch of N3.5,
which is not merged, and those that `find_nodes` gives since N4.2: both name a node's best passages.

**`screened`** reads whether a turn that is shown the cards takes a way that a list of nodes without them could not
give. A turn takes a way where a call of its model names a reference that the way gave and is given by it the text of
a passage that its turn had not: over the corpus with labels one of a document that it had no passage of, of a
planted question one that holds a planted sentence of what is asked. The text of a passage is what a reading gives of
it, or the part that a search's listing shows. A call names what the service read in it (`named`). A way gives a
reference to the calls after the one that it came by, and the calls of one reply are none after another. The ways, and
what each gives:

- *a cold node*, one that the model had described and that had no text before the pass (`<described>`, a JSON list
  of the nodes that had one): the node, and the passages and documents that its description was the first to name;
- *a card's entity*: an entity that a call was the first to give, by a name which a list of nodes had shown before
  and the question does not hold. A record keeps references, and a name of a card is none: `names.json` in the run's
  folder has, for an arm and a question, the names that a call of `find_nodes` showed, by its `seq`. Without that
  file no turn takes this way;
- *a card's passage*: a passage, or the document of one, that a list of nodes was the first to name (by `find_nodes`:
  one that a neighbour's card named first is counted under no way);
- *a linked node*: a node that the description of another was the first to name, and the passages and documents
  that its own description was. A record does not tell a description's links from the other nodes that it names: the
  sources of a community's, the node above, the one that it became.

*A listed node*, one that a list of nodes was the first to name or the community beside it, with the passages and
documents of its description where it had a text, is the way that recorded turns took before the cards: it is
printed, and counted for nothing. On a model and a kind of questions the reading **holds** where the turns that took
a counted way are at least `turns` of `design.json`'s `arms`, and more than in each pass after `--recorded` of that
model over the same questions; it holds **in part** where there is such a turn; else it shows **nothing**. The number
is set for a screening of six questions: of a longer pass the counts are to be read, and not this word. A model has
the best reading of its kinds of questions. It ends with 0 unless every model shows nothing.

**`paired`** reads the passes of two builds, the arms named `before` and `now` with what follows a hyphen (`now-2`).
A question has the mean of the passes of a build that asked it, and is read where both builds asked it.

- **Q quality**: on a model the documents of the questions' rubrics that an answer cites, or the recall of the
  sweeps that name nothing, are ahead by the exact paired test at `p`, and no other model is behind. A model is
  **behind** where either is as far below, or the share of its marks that lie in the subject (over planted
  questions, of those judged the ones that hold) falls by more than `inside`.
- **E economy**: on a model the median of the model's calls of a turn over the corpus with labels falls by `saved`
  at least, the tokens of those turns do not rise, and no model is behind.
- **H harmless**: on every model the questions of one fact lose no more than `loss` of recall, and their calls of
  the model are no more than `dearer` times the earlier ones.

It ends with 0 where the cards go for merging: H holds and no model is behind. Q and E are the milestone's measures
and are printed whatever that says. After them, and deciding nothing, come what the answers to research questions
confirm of the map, and how each model worked with its tools in both builds (`telemetry.py`).
"""

import argparse
import json
from collections import Counter, defaultdict
from collections.abc import Callable
from fractions import Fraction
from functools import partial
from math import inf
from pathlib import Path
from statistics import median
from typing import Any

import steps
import telemetry
from agent_gate import Json, Refused, number, recall, seconds, table, tools
from places import nameless
from score import gained, share
from steps import Pass
from telemetry import LAID, NODES, ONE_FACT, RESEARCH, TEXTS, named

WAYS = COLD, ENTITY, PASSAGE, LINKED = ("a cold node", "a card's entity", "a card's passage", "a linked node")
OLD = "a listed node"  # the way that recorded turns took before the cards: counted for nothing
READS = ("holds", "in part", "nothing")  # a screening's, the best first
BUILDS = ("before", "now")
KINDS = {False: "labelled", True: "planted"}  # of questions, by whether they are planted, as `steps` calls them
MERGED = "the cards go for merging"  # the last of the rules: what the reading of two builds comes to
Arms = dict[str, list[Pass]]  # the passes of one model over one kind of questions, by their build
Measure = Callable[[Json], Any]  # of a turn's record: a number, or None where it has none
Pair = tuple[Fraction, Fraction]  # a question's measure in the later build and in the earlier one


def fresh(row: Json, before: list[Json], sentences: set[str] | None) -> bool:
    """Whether a call gave the text of a passage that the calls `before` it had not: one of a document that they gave
    no passage of or, where `sentences` are the passages that hold what a planted question asks for, one of those."""
    had = {name for one in before for ref in one["refs"] if ref["read"] for name in (ref["ref"], ref["document"])}
    texts = [ref for ref in row["refs"] if ref["read"] and ref["ref"].startswith("chunk:")]
    if sentences is None:
        return any(ref["document"] not in had for ref in texts)
    return any(ref["ref"] in sentences and ref["ref"] not in had for ref in texts)


def hooked(
    rows: list[Json], described: set[str], shown: dict[str, list[str]], question: str
) -> dict[str, dict[str, int]]:
    """Of each way, the references that it gave in a turn, each with the call of the model that it came by."""
    first = dict[str, tuple[Json, Json]]()  # of a reference, the call that named it first and how
    for row in rows:
        for ref in row["refs"]:
            for name in filter(None, (ref["ref"], ref["document"])):
                first.setdefault(name, (row, ref))
    lists = [row for row in rows if row["tool"] == "find_nodes"]
    found = defaultdict[str, dict[str, int]](dict)
    for name, (row, ref) in first.items():
        by, at, said = row["tool"], row["call"], (ref["title"] or "").casefold()
        if by == "find_nodes" and name.startswith((*NODES, *TEXTS)):
            found[OLD if name.startswith(NODES) else PASSAGE][name] = at
        elif by == "describe" and name.startswith(NODES) and name != row["input"]["node_ref"]:
            found[LINKED][name] = at
        elif name.startswith("entity:") and said and said not in question.casefold():
            names = {one.casefold() for some in lists if some["call"] < at for one in shown.get(str(some["seq"]), ())}
            if said in names:
                found[ENTITY][name] = at
    for row in (row for row in rows if row["tool"] == "describe"):
        node = row["input"]["node_ref"]
        told = {node} | {name for name, (by, _) in first.items() if by is row and name.startswith(TEXTS)}
        takes = {COLD: node not in described, LINKED: node in found[LINKED]}
        takes |= {OLD: node in described and node in found[OLD]}
        for way, name in ((way, name) for way, holds in takes.items() if holds for name in told):
            found[way].setdefault(name, row["call"])
    return found


def ways(record: Json, described: set[str]) -> set[str]:
    """The ways that a turn took, `OLD` among them: `described` are the nodes that had a text before its pass."""
    rows = sorted((row for row in tools([record]) if not row["error"]), key=lambda row: row["seq"])
    hooks = hooked(rows, described, record["shown"], record["asked"]["question"])
    found = set[str]()
    for row in rows:
        if row["call"] and fresh(row, [one for one in rows if one["call"] < row["call"]], record["sentences"]):
            found |= {way for way, refs in hooks.items() if any(refs.get(ref, inf) < row["call"] for ref in named(row))}
    return found


def taken(one: Pass, described: set[str], only: set[str] | None = None) -> Counter[str]:
    """A pass's turns by the way that they took, those `counted` that took one of `WAYS`; of the questions `only`."""
    found = Counter[str]()
    for record in one.records:
        if only is None or record["asked"]["id"] in only:
            took = ways(record, described)
            found.update(took | {"turns"} | ({"counted"} if took & {*WAYS} else set()))
    return found


def reading(counted: int, before: int) -> str:
    """What a screening reads on a model's turns over one kind of questions, `before` being the recorded count: the
    number of turns that it asks for is of a screening's six."""
    return READS[0 if counted >= number("turns", "arms") and counted > before else 1 if counted else 2]


def one_profile(every: list[Pass]) -> None:
    if len(windows := sorted({one.window for one in every})) > 1:
        raise Refused(f"the passes are not of one profile: {', '.join(windows)}")


def screened(described: set[str], now: list[Pass], recorded: list[Pass]) -> dict[str, str]:
    """Prints each pass's turns by their way, under it the recorded passes of its model over its questions, and gives
    each model's reading."""
    one_profile([*now, *recorded])
    rows, reads = list[list[Any]](), defaultdict[str, list[str]](list)

    def line(one: Pass, count: Counter[str], read: str) -> list[Any]:
        ways_ = (count[way] for way in (*WAYS, OLD, "counted"))
        return [one.name, one.model, KINDS[one.planted], count["turns"], *ways_, read]

    for one in now:
        asked = {record["asked"]["id"] for record in one.records}
        beside = [other for other in recorded if (other.model, other.planted) == (one.model, one.planted)]
        earlier = [(other, taken(other, described, asked)) for other in beside]
        own = taken(one, described)
        read = reading(own["counted"], max((count["counted"] for _, count in earlier), default=0))
        reads[one.model].append(read)
        rows += [line(one, own, read), *(line(other, count, "") for other, count in earlier)]
    table(["pass", "model", "questions", "turns", *WAYS, OLD, "turns counted", "read"], rows)
    return {model: min(some, key=READS.index) for model, some in reads.items()}


def passes(out: Path) -> list[Pass]:
    """The passes of a run, each turn with the passages that hold a planted sentence of what it was asked, where its
    question is planted, and with the names that its lists of nodes showed, where the run's folder has them."""
    where = json.loads((out / "where.json").read_text("utf-8"))
    names = json.loads(path.read_text("utf-8")) if (path := out / "names.json").exists() else {}
    found = steps.passes(out)
    for one in found:
        for record in one.records:
            facts = [fact for item in record["asked"].get("items") or () for fact in item["facts"]]
            holding = {ref for fact in facts for ref in where[fact] if ref.startswith("chunk:")}
            record["sentences"] = holding if one.planted else None
            record["shown"] = names.get(one.name.rpartition("/")[2], {}).get(record["asked"]["id"], {})
    return found


def build(one: Pass) -> str:
    return one.name.rpartition("/")[2].partition("-")[0]


def builds(every: list[Pass]) -> dict[tuple[str, bool], Arms]:
    """The passes by their model and whether their questions are planted, then by their build."""
    one_profile(every)
    found = defaultdict[tuple[str, bool], Arms](lambda: {name: [] for name in BUILDS})
    for one in every:
        if build(one) not in BUILDS:
            raise Refused(f"{one.name} is neither of {' and '.join(BUILDS)}")
        found[one.model, one.planted][build(one)].append(one)
    return found


def sides(arms: Arms, of: Measure, wanted: Callable[[Json], bool] = lambda asked: True) -> list[Pair]:
    """Of each question that is `wanted` and that both builds asked, the later build's measure and the earlier one's,
    each the mean of the passes that have it."""
    means = []
    for name in reversed(BUILDS):
        each = defaultdict[str, list[Fraction]](list)
        for record in (record for one in arms[name] for record in one.records if wanted(record["asked"])):
            if (value := of(record)) is not None:
                each[record["asked"]["id"]].append(Fraction(value))
        means.append({key: sum(some, Fraction(0)) / len(some) for key, some in each.items()})
    now, was = means
    return [(now[key], was[key]) for key in was if key in now]


def mean(pairs: list[Pair]) -> tuple[float, ...]:
    """The means of the two sides, the earlier build's first."""
    return tuple(float(sum(side, Fraction(0)) / len(side)) for side in reversed([*zip(*pairs, strict=True)]))


def calls(record: Json) -> int:
    return int(record["turn"]["usage"]["calls"])


def tokens(record: Json) -> int:
    return int(record["turn"]["usage"]["prompt_tokens"] + record["turn"]["usage"]["completion_tokens"])


def labelled(asked: Json) -> bool:
    """Whether the rules read a question over the corpus with labels: a research question is a signal, and none."""
    return bool(asked["family"] not in RESEARCH)


def quality(arms: Arms, planted: bool) -> tuple[bool, bool, str]:
    """Whether the later build is ahead on a model's questions of one kind, whether it is behind, and what was read."""
    wanted, marks = (nameless, "support") if planted else (labelled, "inside")
    pairs = sides(arms, recall if planted else documents, wanted)
    if not pairs:
        return False, False, "none of them was asked"
    (_, ahead), (_, loss) = gained(pairs), gained([(was, now) for now, was in pairs])
    lying = sides(arms, lambda one: share(one["score"][marks]) if one["score"][marks][1] else None, wanted)
    inside = mean(lying) if lying else (0.0, 0.0)
    fell = bool(lying) and sum(now - was for now, was in lying) / len(lying) < -number("inside", "narrow")
    said = "{} questions {:.2f} to {:.2f}, ahead p {:.4f}, behind p {:.4f}; marks inside {:.2f} to {:.2f}"
    return ahead < number("p"), loss < number("p") or fell, said.format(len(pairs), *mean(pairs), ahead, loss, *inside)


def economy(arms: Arms) -> tuple[bool, str]:
    """Whether a model's turns over the corpus with labels took fewer calls of the model, by their median, and no
    more tokens."""
    made, took = sides(arms, calls, labelled), sides(arms, tokens, labelled)
    now, was = (median(side) for side in zip(*made, strict=True))
    more, less = (sum(side) for side in zip(*took, strict=True))
    holds = now <= (1 - number("saved", "arms")) * was and more <= less
    said = "the median of the model's calls {:.1f} to {:.1f}, tokens a turn {:.1f} to {:.1f} thousand"
    return holds, said.format(float(was), float(now), *(float(side) / len(took) / 1000 for side in (less, more)))


def harmless(arms: Arms) -> tuple[bool | None, str]:
    """Whether a model's questions of one fact are no worse for the later build; None where none was asked."""
    told, made = (sides(arms, of, lambda asked: asked["family"] in ONE_FACT) for of in (recall, calls))
    if not told:
        return None, "no question of one fact was asked"
    change = sum(now - was for now, was in told) / len(told)
    more, less = (sum(side) for side in zip(*made, strict=True))
    holds = change >= -number("loss", "passes") and more <= number("dearer", "arms") * less
    said = "{} questions, recall {:.3f} to {:.3f}, the model's calls {:.1f} to {:.1f}"
    return holds, said.format(len(told), *mean(told), *mean(made))


def spent(one: Pass) -> list[Any]:
    """What a pass's turns took, a turn: the calls of the model, the tokens, the USD, the seconds, and the model's
    own calls of the tools over the map."""
    own, each = [row["tool"] for row in tools(one.records) if row["call"]], max(len(one.records), 1)
    took = [
        (calls, "{:.1f}"), (lambda record: tokens(record) / 1000, "{:.1f}"), (lambda record: record["usd"], "{:.4f}"),
        (lambda record: seconds(record["turn"]), "{:.0f}"),
    ]  # fmt: skip
    return [
        one.name, one.model, KINDS[one.planted], build(one), len(one.records),
        *(form.format(sum(map(of, one.records)) / each) for of, form in took),
        *(f"{own.count(name) / each:.1f}" for name in LAID),
    ]  # fmt: skip


def verdicts(found: dict[tuple[str, bool], Arms]) -> tuple[list[list[Any]], dict[str, tuple[bool, str]]]:
    """Each rule as it is read on a model and a kind of questions, and the rules as they stand over the models, the
    last of them whether the cards go for merging."""
    ahead, behind, saved, unharmed = set[str](), set[str](), set[str](), dict[str, bool | None]()
    rows = list[list[Any]]()
    for (model, planted), arms in sorted(found.items()):
        better, worse, said = quality(arms, planted)
        ahead, behind = ahead | ({model} if better else set()), behind | ({model} if worse else set())
        rows.append([model, KINDS[planted], "Q", better, said])
        if planted:
            unharmed[model], said = harmless(arms)
            rows.append([model, KINDS[planted], "H", unharmed[model], said])
        elif sides(arms, calls, labelled):
            fewer, said = economy(arms)
            saved |= {model} if fewer else set()
            rows.append([model, KINDS[planted], "E", fewer, said])
    models = {model for model, _ in found}
    harmed = sorted(model for model in models if not unharmed.get(model))
    go = not harmed and not behind
    told = {
        "Q, quality": (
            any(not behind - {model} for model in ahead),
            f"ahead on {those(ahead)}; behind: {those(behind)}",
        ),
        "E, economy": (bool(saved) and not behind, f"fewer calls on {those(saved)}; behind: {those(behind)}"),
        "H, one fact unharmed": (not harmed, f"harmed, or not read, on {those(harmed)}"),
        MERGED: (go, "H holds and no model is behind" if go else "H fails or a model is behind"),
    }
    return rows, told


def parts(record: Json) -> Fraction | None:
    return share(record["score"]["parts"]) if "parts" in record["score"] else None


def documents(record: Json) -> int:
    return int(record["score"]["documents"])


def is_of(kind: str, asked: Json) -> bool:
    return bool(asked["family"] == kind)


def breadth(found: dict[tuple[str, bool], Arms]) -> list[list[Any]]:
    """Of each model and kind of research questions, the questions that both builds asked, and by build the share of
    the parts of the map (`labelled.py`) that an answer confirms and the documents of the subject that it cites."""
    rows = list[list[Any]]()
    for (model, planted), arms in sorted(found.items()):
        for kind in () if planted else RESEARCH:  # the made-up corpora have a family of overviews too
            pairs = [sides(arms, of, partial(is_of, kind)) for of in (parts, documents)]
            if pairs[0]:
                rows.append([model, kind, len(pairs[0]), *("{:.2f} to {:.2f}".format(*mean(one)) for one in pairs)])
    return rows


def those(models: set[str] | list[str]) -> str:
    return ", ".join(sorted(models)) or "none"


def paired(every: list[Pass]) -> bool:
    """Prints what the passes took and each rule as it is read, and says whether the cards go for merging."""
    found = builds(every)
    heads = "pass|model|questions|build|turns|the model's calls|tokens, thousands|USD|seconds"
    table([*heads.split("|"), *LAID], [spent(one) for one in every])
    rows, told = verdicts(found)
    yes = {True: "yes", False: "NO", None: "not read"}
    table(["model", "questions", "rule", "holds", "read"], [[*row[:3], yes[row[3]], row[4]] for row in rows])
    table(["rule", "holds", "read"], [[name, yes[holds], said] for name, (holds, said) in told.items()])
    if wide := breadth(found):
        print("the parts of the map that the answers to research questions confirm, which decides nothing\n")
        table(["model", "questions", "asked", "parts", "documents"], wide)
    telemetry.printed(
        {
            f"{model} {KINDS[planted]} {name}": [record for one in arms[name] for record in one.records]
            for (model, planted), arms in sorted(found.items())
            for name in BUILDS
        }
    )
    return told[MERGED][0]


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n\n")[0])
    readings = parser.add_subparsers(dest="reading", required=True)
    first = readings.add_parser("screened")
    first.add_argument("described", type=Path)
    first.add_argument("runs", nargs="+", type=Path)
    first.add_argument("--recorded", nargs="+", type=Path, default=[])
    readings.add_parser("paired").add_argument("runs", nargs="+", type=Path)
    asked = parser.parse_args(arguments)
    every = [one for out in asked.runs for one in passes(out)]
    if asked.reading == "paired":
        return 0 if paired(every) else 1
    described = {*json.loads(asked.described.read_text("utf-8"))}
    reads = screened(described, every, [one for out in asked.recorded for one in passes(out)])
    table(["model", "read"], [[model, read] for model, read in sorted(reads.items())])
    return 0 if {*reads.values()} - {READS[-1]} else 1


if __name__ == "__main__":
    raise SystemExit(main())
