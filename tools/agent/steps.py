"""The steps of recorded turns, counted (docs/plans/graph-exploration.md, N3.3): what a turn's calls of the model
were, how the nodes that `find_nodes` listed were entered, which steps gave their context nothing (`idle.py`), what
ending a look after so many of them running would have saved and lost, and what two passes of one build differ by.
No model is asked and nothing is written.

    python steps.py <run> ... [--checked <run> ...] [--beside <run> ...] [--counted <run> ...]
        [--twice <run> <run>]

A `<run>` is the folder of a run of `agent_gate.py` or of `labelled.py`; its `run.json` names the suite and the set,
and each turn its model and its profile. The number of empty steps after which a look ends is chosen on the first
runs alone, the smallest that holds there, and is taken if it holds on those after `--checked` too; those after
`--beside` are printed and decide nothing; those after `--counted` are not read for what stopping would cost, as a set
that a later reading asks; `--twice` names two passes of one build. It ends with 0 where a number is taken. A number
holds on some runs by the rule of `design.json`'s `steps`:

- on the corpus whose documents carry labels a model's calls fall by at least `saved`, and each model loses no more
  than `lost` of the documents of its questions' rubrics that its answers cite;
- on the planted questions the recall falls by no more than `recall`.

What is saved is counted as the loop would end such a look: as a budget's end does, in `ending` calls, the notes of
what the context read and the answer. What is lost is what an answer is credited with and no tool had given by then.
"""

import argparse
import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from fractions import Fraction
from itertools import groupby
from math import inf
from pathlib import Path
from statistics import fmean, median
from typing import Any, NamedTuple

import labelled
from agent_gate import BASELINES, Json, said, scored, seconds, table, tools, usd, within
from idle import Called, after, empty, stored
from ig_agent.workspace import READ
from planted import DESIGN, told
from score import folded, refs, whole

NUMBERS: Json = DESIGN["steps"]
TERMS = re.compile(r"[^,]+(, [^,]+){2}")  # what a node without a title is called: its three leading terms
ROLES = ("step", "step after a send-back", "reply not kept", "answer", "check of a draft", "second writing",
         "findings", "repair")  # fmt: skip
CLASSES = ("refused", "listed before", "read before", "of several kinds")


class Pass(NamedTuple):
    """An arm's turns of one run, each with its question, its score, and by each thing that its answer is credited
    with the references that give it."""

    name: str
    model: str
    window: str
    planted: bool
    records: list[Json]


class Step(NamedTuple):
    """A step of a look: the number of its call, the place of its last row, its calls, whether it was empty, how many
    were so running, and whether the loop itself left the context after it."""

    call: int
    last: int
    calls: list[Called]
    empty: bool | None
    running: int
    left: bool


class Ended(NamedTuple):
    """What ending a turn's look comes to (`stopped`)."""

    saved: int
    late: int
    recall: Fraction


class Cost(NamedTuple):
    """A row of table D: of a model's turns over one kind of questions, those that would end, the calls of the model
    and those saved with their share, what the answers are credited with and what of it would be lost with its share,
    and the mean recall lost."""

    model: str
    questions: str
    turns: int
    ended: int
    calls: int
    saved: int
    saved_share: Fraction
    credited: int
    lost: int
    lost_share: Fraction
    recall: Fraction


def cited(record: Json) -> set[str]:
    """The references that a turn's answer cites."""
    return {*refs(folded(whole(said(record))))}


def credited(record: Json, papers: dict[str, list[str]], where: dict[str, set[str]]) -> list[set[str]]:
    """Of the documents of its question's rubrics that an answer cites, or of the planted items that it states, the
    references that give each."""
    asked = record["asked"]
    if "rubrics" in asked:
        marks = cited(record)
        gives = [where.get(paper, set()) for code in asked["rubrics"] for paper in papers[code]]
        return [one for one in gives if one & marks]
    held = zip(asked["items"], record["score"]["held"], strict=False)  # of two sides the items are the truth's own
    return [set[str]().union(*(where[fact] for fact in item["facts"])) for item, stated in held if stated]


def passes(out: Path) -> list[Pass]:
    """The agent's arms of a run. A run over planted questions is scored against the set that its `run.json` names,
    which is one of the committed ones."""
    suite = json.loads((out / "run.json").read_text("utf-8"))
    where = {key: {*some} for key, some in json.loads((out / "where.json").read_text("utf-8")).items()}
    planted = suite["suite"] != "agent-labelled"
    _, arms = scored(suite["dataset"]["name"], out) if planted else labelled.scored(out)
    papers = {} if planted else told(out)["papers"]
    found = []
    for arm, records in arms.items():
        if arm in BASELINES or not records:
            continue
        for one in records.values():
            one["credited"] = credited(one, papers, where)
        turn = next(iter(records.values()))["turn"]
        window = turn["agent_profile"].partition(":")[2].partition("@")[0]
        found.append(Pass(f"{out.name}/{arm}", turn["usage"]["model"], window, planted, [*records.values()]))
    return found


def rows(turn: Json) -> list[Json]:
    return sorted(turn["steps"], key=lambda row: row["seq"])


def noted(row: Json) -> bool:
    """Whether a row is a note of what a context read, at the paths that the loop writes them to as it leaves one. The
    model may write to such a path too: a row is the loop's by where it stands as well (`departed`, `roles`)."""
    return row["kind"] == "tool" and row["tool"] == "notes" and str(row["input"].get("path", "")).startswith(READ)


def departed(later: list[Json]) -> bool:
    """Whether the loop left a context after a step: the first mark after it that is no notice and no change of the
    basis is that of a hand-off or of a budget's end, and all that stands before that mark is of the mark's own call,
    the request that the loop makes as it leaves: its words, and the notes of what the context read."""
    for at, row in enumerate(later):
        if row["kind"] == "mark" and row["code"] not in ("notice", "basis"):
            before = [one for one in later[:at] if one["kind"] != "mark"]
            mine = all(one["call"] == row["call"] and (one["kind"] != "tool" or noted(one)) for one in before)
            return row["code"] in ("handoff", "budget") and mine
    return False


def looked(turn: Json) -> list[Step]:
    """The steps of a turn's look that the model made, as its contexts held them: one opens with what the loop read
    for it, and one that a hand-off opens holds nothing."""
    every = rows(turn)
    held = [stored(row) for row in every if row["kind"] == "tool" and not row["call"] and row["tool"] == "read"]
    found, running = list[Step](), 0
    for at, row in enumerate(every):
        if row["kind"] == "mark" and row["code"] == "handoff":
            held, running = [], 0
        if row["kind"] != "tool" or not row["call"] or (found and found[-1].call == row["call"]):
            continue
        group = [one for one in every[at:] if one["kind"] == "tool" and one["call"] == row["call"]]
        calls = [stored(one) for one in group]
        gave = empty(calls, held)
        running = after(running, gave)
        found.append(Step(row["call"], group[-1]["seq"], calls, gave, running, departed(every[at + len(group) :])))
        held += calls
    return found


def roles(turn: Json) -> list[str]:
    """What each call of the model was, in their order, as the turn's rows tell it (docs/agent/04 §7.2): one walk
    over the calls, each seen with the calls of tools and the marks that carry its number. A mark is written after
    the call whose number it has. A call with calls of tools is a step, after a draft was sent back one that says so;
    the notes that the loop writes as it leaves a context, at a hand-off or after a look's end, are its findings. A
    mark of a repair or of a draft says what the next call is, and one cut is asked for once more. Of the calls
    without a row, one whose reply was not kept has a mark that says so; at a hand-off it is the findings that wrote
    no note, and so is one after a look's end that is not the last and has no mark of what the next is; elsewhere the
    second of two that follow each other is the check of the first, which is the draft.
    ponytail: a request that the provider refused outright leaves its mark on the call before it, which the rows
    cannot tell from a reply of that call that was not kept."""
    marks, made = defaultdict[int, list[tuple[str, str | None]]](list), defaultdict[int, list[Json]](list)
    for row in rows(turn):
        if row["kind"] == "mark" and row["details"].get("reason") != "broken":  # the same call, asked for again
            marks[row["call"]].append((row["code"], row["details"].get("reason")))
        elif row["kind"] == "tool" and row["call"]:
            made[row["call"]].append(row)
    was, due, sent, over = list[str](), "", False, False  # `over`: the look ended, by its budget or a reply of nothing
    for call in range(1, turn["usage"]["calls"] + 1):
        codes, reasons = {code for code, _ in marks[call]}, {reason for code, reason in marks[call] if code == "again"}
        asks = "repair" if "repair" in codes else "second writing" if "draft" in reasons else ""
        unkept = bool(reasons - {"draft", "unfinished"})
        if due:
            role = due
        elif made[call]:
            leaving = all(map(noted, made[call])) and (over or bool(codes & {"handoff", "budget"}))
            role = "findings" if leaving else "step after a send-back" if sent else "step"
        elif "unfinished" in reasons:
            role = "check of a draft"
        elif unkept:
            role = "reply not kept"
        elif "handoff" in codes or (over and not asks and call < turn["usage"]["calls"]):
            role = "findings"
        else:
            role = "check of a draft" if was and was[-1] == "answer" else "answer"
        was.append(role)
        due = asks or (due if unkept else "")  # one that was cut is asked for once more
        sent = sent or "unfinished" in reasons
        over = over or "budget" in codes or "nothing" in reasons
    return was


def spent(one: Pass) -> tuple[list[list[Any]], int]:
    """Table A: a pass's calls of the model by what they were, and their share of the prompts and of the USD in the
    turns whose record has each call's own usage, with the number of those turns. A turn whose exchanges were not
    kept aside has the mean call for each (`agent_gate.alike`), which tells nothing of what a call took."""
    calls, prompts, cost, own = Counter[str](), Counter[str](), defaultdict[str, float](float), 0
    for record in one.records:
        was, each = roles(record["turn"]), record["calls"]
        calls.update(was)
        if len(each) == len(was) and (len(each) < 2 or any(call != each[0] for call in each)):
            own += 1
            for role, call in zip(was, each, strict=True):
                prompts[role] += call["prompt_tokens"]
                cost[role] += usd(one.model, [call])
    every, asked = sum(calls.values()), len(one.records)
    return [
        [role, calls[role], f"{calls[role] / every:.0%}", f"{calls[role] / asked:.1f}",
         *(f"{some[role] / max(sum(some.values()), 1e-9):.0%}" if own else "" for some in (prompts, cost))]
        for role in ROLES if calls[role]
    ], own  # fmt: skip


def listings(own: list[Json], beside: bool) -> dict[str, Json]:
    """The nodes that the calls of `find_nodes` among a turn's `own` listed, each by the row that named it first and
    with what it is called there; or the communities that those rows named `beside` the nodes. A listing names a node
    by its title or its terms and a community beside it by its reference alone: so it is in a record of this
    repository's build. On the branch of N3.5 the community has a name too, and this reading does not tell them
    apart."""
    first = dict[str, Json]()
    for row in own:
        for ref in row["refs"] if row["tool"] == "find_nodes" else []:
            if bool(ref["title"]) != beside and ref["ref"].startswith(("concept:", "community:")):
                first.setdefault(ref["ref"], row | {"title": ref["title"]})
    return first


def entered(one: Pass, beside: bool = False) -> list[Any]:
    """Table B: of the nodes that `find_nodes` listed in a pass's turns, each once a turn, or of the communities that
    it named `beside` them: how many are called by their terms, having no title; how many a later call of the model
    described, laid a scope in or asked the nodes of; how many neither; and the calls of the model from the listing to
    the first passage that a call in such a scope gave. The calls of one reply were written before any of them was
    answered: none of them is later than another."""
    listed = by_terms = described = scoped = dropped = 0
    waits = list[int]()
    for record in one.records:
        own = [row for row in tools([record]) if row["call"] and not row["error"]]
        for node, row in listings(own, beside).items():
            later = [other for other in own if other["call"] > row["call"]]
            told = any(other["tool"] == "describe" and other["input"].get("node_ref") == node for other in later)
            into = [other for other in later if node in within(other) or other["input"].get("parent") == node]
            read = [other for other in into if any(ref["ref"].startswith("chunk:") for ref in other["refs"])]
            listed, by_terms = listed + 1, by_terms + bool(row["title"] and TERMS.fullmatch(row["title"]))
            described, scoped, dropped = described + told, scoped + bool(into), dropped + (not told and not into)
            waits += [read[0]["call"] - row["call"]] if read else []
    wait = f"{median(waits):.0f} over {len(waits)}" if waits else ""
    return [listed, by_terms, described, scoped, dropped, wait]


def kind(step: Step) -> str:
    """Why an empty step was so, where each of its calls was for one reason."""
    looks = [call for call in step.calls if call.tool != "notes"]
    whys = {"refused" if call.failed else "listed before" if call.tool == "search" else "read before" for call in looks}
    return whys.pop() if len(whys) == 1 else CLASSES[-1]


def emptied(one: Pass) -> tuple[list[Any], Counter[str]]:
    """Table C: a pass's steps and the empty ones by why they were so; the turns with two, three and four of them
    running; the refusals that follow one of the same tool and code in the step before; and, which decides nothing,
    the passages that a turn read and its answer does not cite. Beside it the empty steps by the question's family."""
    steps = empties = again = read = uncited = 0
    whys, runs, families = Counter[str](), Counter[int](), Counter[str]()
    for record in one.records:
        looks = [step for step in looked(record["turn"]) if step.empty is not None]
        steps, empties = steps + len(looks), empties + sum(bool(step.empty) for step in looks)
        whys.update(kind(step) for step in looks if step.empty)
        families[record["asked"]["family"]] += sum(bool(step.empty) for step in looks)
        longest = max((step.running for step in looks), default=0)
        runs.update(k for k in NUMBERS["ks"] if longest >= k)
        made = groupby((row for row in tools([record]) if row["call"]), key=lambda row: row["call"])
        refusals = [{(row["tool"], row["error"]["code"]) for row in some if row["error"]} for _, some in made]
        again += sum(len(now & before) for before, now in zip(refusals, refusals[1:], strict=False))
        texts = {ref["ref"] for row in tools([record]) if row["tool"] == "read" for ref in row["refs"] if ref["read"]}
        read, uncited = read + len(texts), uncited + len(texts - cited(record))
    return [
        steps, empties, f"{empties / max(steps, 1):.0%}", *(whys[why] for why in CLASSES),
        *(runs[k] for k in NUMBERS["ks"]), again, f"{uncited}/{read}",
    ], families  # fmt: skip


def stopped(record: Json, k: int) -> Ended | None:
    """What ending a turn's look after `k` empty steps running comes to: the calls of the model saved, less those of
    such an ending; of what its answer is credited with, how many things no tool had given by then; and the share of
    the planted items that those are. None for a turn that no such step ends: one after which the loop itself left
    the context is none, since a hand-off begins the count anew and a budget's end stands."""
    turn = record["turn"]
    at = next((step for step in looked(turn) if step.running >= k and not step.left), None)
    if at is None:
        return None
    ever, had = (
        {ref["ref"] for row in tools([record]) if row["seq"] <= last for ref in row["refs"]} for last in (inf, at.last)
    )
    late = sum(bool(one & ever) and not one & had for one in record["credited"])  # what no tool gave is not its loss
    items = len(record["asked"].get("items") or ())
    saved = turn["usage"]["calls"] - at.call - NUMBERS["ending"]
    return Ended(saved, late, Fraction(late, items) if items else Fraction(0))


def cost(some: list[Pass], k: int) -> list[Cost]:
    """Table D for one `k`: by model and by whether the questions are planted, the turns and those that would end,
    the calls of the model and those saved, what the answers are credited with and what of it would be lost, and the
    mean recall lost."""
    found = []
    by = sorted({(one.model, one.planted) for one in some})
    for model, planted in by:
        records = [record for one in some if (one.model, one.planted) == (model, planted) for record in one.records]
        ended = [(record, came) for record in records if (came := stopped(record, k))]
        calls = sum(record["turn"]["usage"]["calls"] for record in records)
        saved, late = sum(came.saved for _, came in ended), sum(came.late for _, came in ended)
        credit = sum(len(record["credited"]) for record in records)
        judged = [record for record in records if record["asked"].get("items")]
        recall = sum((came.recall for _, came in ended), Fraction(0)) / max(len(judged), 1)
        shares = Fraction(saved, max(calls, 1)), Fraction(late, max(credit, 1))
        sort = "planted" if planted else "labelled"
        found.append(
            Cost(model, sort, len(records), len(ended), calls, saved, shares[0], credit, late, shares[1], recall)
        )
    return found


def holds(found: list[Cost]) -> bool:
    """Whether a `k` holds on the rows of its table D, where there are any of the corpus with labels."""
    saved, lost, recall = (Fraction(str(NUMBERS[name])) for name in ("saved", "lost", "recall"))
    labelled_, planted = ([row for row in found if row.questions == sort] for sort in ("labelled", "planted"))
    return (
        any(row.saved_share >= saved for row in labelled_)
        and all(row.lost_share <= lost for row in labelled_)
        and all(row.recall <= recall for row in planted)
    )


def taken(chosen: list[Pass], checked: list[Pass]) -> tuple[int | None, dict[int, list[bool]]]:
    """The `k` that is taken, and for each `k` whether it holds where it is chosen and where it is checked: the
    smallest that holds where it is chosen, and none where that one does not hold where it is checked, so that the
    runs it is checked on choose nothing."""
    held = {k: [holds(cost(chosen, k)), holds(cost(checked, k))] for k in NUMBERS["ks"]}
    first = next((k for k, (there, _) in held.items() if there), None)
    return (first if first is not None and held[first][1] else None), held


def apart(first: Pass, second: Pass) -> list[Any]:
    """Table E: what two passes of one build differ by a question, as the mean of the differences and the largest: the
    calls of the model, the tokens of the prompts, and the recall."""
    other = {record["asked"]["id"]: record for record in second.records}
    pairs = [(record, other[record["asked"]["id"]]) for record in first.records if record["asked"]["id"] in other]

    def spread(of: Iterator[float]) -> str:
        each = [*of]
        return f"{fmean(each):.2f}, at most {max(each):.2f}" if each else ""

    recalls = [(a["score"]["recall"], b["score"]["recall"]) for a, b in pairs if a["score"]["recall"]]
    return [
        f"{first.name}, {second.name}", len(pairs),
        spread(abs(a["turn"]["usage"]["calls"] - b["turn"]["usage"]["calls"]) for a, b in pairs),
        spread(abs(a["turn"]["usage"]["prompt_tokens"] - b["turn"]["usage"]["prompt_tokens"]) / 1000 for a, b in pairs),
        spread(abs(float(Fraction(*a) - Fraction(*b))) for a, b in recalls),
    ]  # fmt: skip


def turns(one: Pass) -> list[Any]:
    """What a pass's turns took, as the reports of the passes say it: the calls of the model and of the tools a turn,
    those that the loop makes as a context opens among them; the turns that called `find_nodes`; and the share of
    their seconds that the tools took."""
    made = [tools([record]) for record in one.records]
    took = sum(row["duration_ms"] for some in made for row in some) / 1000
    return [
        one.name, one.model, one.window, len(one.records),
        f"{fmean(record['turn']['usage']['calls'] for record in one.records):.1f}", f"{fmean(map(len, made)):.1f}",
        sum(any(row["tool"] == "find_nodes" for row in some) for some in made),
        f"{took / sum(seconds(record['turn']) for record in one.records):.0%}",
    ]  # fmt: skip


def shown(heads: str, found: Sequence[Sequence[Any]]) -> None:
    cells = [[f"{float(one):.3f}" if isinstance(one, Fraction) else one for one in row] for row in found]
    table(heads.split("|"), cells)


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n\n")[0])
    parser.add_argument("chosen", nargs="+", type=Path)
    parser.add_argument("--checked", nargs="+", type=Path, default=[])
    parser.add_argument("--beside", nargs="+", type=Path, default=[])
    parser.add_argument("--counted", nargs="+", type=Path, default=[])
    parser.add_argument("--twice", nargs=2, type=Path, action="append", default=[])
    asked = parser.parse_args(arguments)
    groups = {"chosen on": asked.chosen, "checked on": asked.checked, "beside": asked.beside, "": asked.counted}
    read = {name: [one for out in some for one in passes(out)] for name, some in groups.items()}
    every = [one for some in read.values() for one in some]
    heads = "pass|model|profile|turns|model calls a turn|tool calls a turn|turns with find_nodes|the tools' seconds"
    shown(heads, [turns(one) for one in every])
    for one in every:
        roles_, own = spent(one)
        print(f"A. {one.name}: the calls of the model by what they were; of {len(one.records)} turns, {own} with")
        print("each call's own tokens, which the shares of the prompts and of the USD are of\n")
        shown("what|calls|of all|a turn|of the prompts|of the USD", roles_)
    heads = "pass|listed|called by terms|described|a scope in it|neither|calls to its first passage"
    shown(f"B. {heads}", [[one.name, *entered(one)] for one in every])
    heads = heads.replace("|called by terms", "")  # a community beside a listed node has no name there
    beside = [[one.name, listed, *more] for one in every for listed, _, *more in [entered(one, beside=True)]]
    shown(f"B, the communities beside them. {heads}", beside)
    counted = [(one, *emptied(one)) for one in every]
    runs = "|".join(f"turns with {k} running" for k in NUMBERS["ks"])
    heads = f"pass|steps|empty|of all|{'|'.join(CLASSES)}|{runs}|refused again|read and not cited"
    shown(f"C. {heads}", [[one.name, *row] for one, row, _ in counted])
    by_family = [[one.name, family, count] for one, _, families in counted for family, count in families.items()]
    shown("C, the empty steps by family. pass|family|empty", by_family)
    heads = "model|questions|turns|ended|calls|saved|of all|credited|lost|of all|recall lost"
    for k in NUMBERS["ks"]:
        for name, some in read.items():
            if name and some:
                shown(f"D, {k} empty steps running, {name}. {heads}", cost(some, k))
    twice = [apart(*(passes(out)[0] for out in two)) for two in asked.twice]
    shown("E. passes|questions|model calls|prompt tokens, thousands|recall", twice)
    k, held = taken(read["chosen on"], read["checked on"])
    shown("empty steps running|holds where chosen|holds where checked", [[one, *both] for one, both in held.items()])
    print(f"taken: {k}" if k else "taken: none")
    return 0 if k else 1


if __name__ == "__main__":
    raise SystemExit(main())
