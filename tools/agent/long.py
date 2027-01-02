"""The agent's long research: whether one turn carries many questions, and a conversation keeps what it has told.

    <the environment of agent_gate.py> python long.py run <list> <corpus> <model> <spend.csv> <out> <arm> \\
        [<family or question> ...]
    python long.py read <list> <out>

`long.json` of `evals/suites/agent-cases`, and of `agent-cases-2` for the second version of the corpora, names the
committed corpus that each is asked over and its questions, by their ids there:

- **wide**, and **wide-test** over the other corpus: questions each of four to six of the corpus's own at once, a
  heading for each. The parts of a `wide` one are about named things for the most part, those of a `subject` one name
  none: what is told of a subject, and what the documents of a trade cover. **wide-2** and **wide-test-2** are those
  of the second version, with four by subject each;
- **talks**: two conversations, one in each language. 18 questions of the corpus (`talk`), each of another thing, then
  five about the conversation itself (`again`): the first thing asked about, the one after it, two values, the parts of
  a thing, one table of every list so far; and a `summary`. To choose `summary-1` is to ask the whole English one, and
  `summary-2` the Ukrainian;
- **follows**: ten conversations of three turns: a `list` of what is tied to a thing, one fact of another thing
  (`aside`), and then what a name has to do with the first, which stands in a document of that list and which the list
  had no need of (`beside`); **follows-test**, the same ten over the other corpus, whose ids they share. The second
  version's **continuations** name the lists whose papers hold a plain fact that no question asks, with the question
  that would, in the truth (`plain`); nothing asks them yet.

They are asked, priced and kept as the gate's questions are (`agent_gate.py`, which says what `<out>` and `<arm>` are
and what the environment holds), a conversation in one session and in its order. An answer is held against the truth of
each question it answers by `score.py`; no model judges. The recall of a question about the conversation is the share
of what the earlier answers stated, right or not whole, that it states again, and of a summary the things asked about
that it names, but for those of a question of one fact, whose name the truth does not hold. What a name has to do with
a thing no name states, so there an answer is held to its source: whether it cites the passage. `read` prints the gate's
tables, and a table of each question: what it states of each part, how much of what was planted the turn had read, and
how much of that it states, so that a passage that was not found is told from one that was lost on the way.
"""

import json
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from agent_gate import (
    BASELINES,
    Json,
    Records,
    Refused,
    Run,
    ask,
    counted,
    kept,
    marked,
    recorded,
    said,
    sentences,
    shown,
    table,
    tables,
    tools,
    ungrounded,
    used,
)
from planted import EVALS, told
from score import Where, bearing, folded, score, stated, units, whole

LONG: Json = {
    what: of
    for suite in ("agent-cases", "agent-cases-2")
    for what, of in json.loads((EVALS / "suites" / suite / "long.json").read_text("utf-8")).items()
}
PASSAGES = ("planted", "read", "stated of the read")


def truth(what: str) -> tuple[Records, Json]:
    """The questions of the corpus that `what` is asked over, by their ids, and its names; with them those that `what`
    makes itself."""
    of = told(LONG[what]["set"])
    own = {one["id"]: one for one in of["questions"]}
    return own | (beside(own, of["names"]) if what.startswith("follows") else {}), of["names"]


def beside(own: Records, names: Json) -> Records:
    """What the name beside each list has to do with the list's thing, by the ids of `follows`: the passage says it."""
    made: Records = {}
    for language, some in LONG["follows"]["of"].items():
        for listed, _, fact in some:
            name, key = names[own[listed]["bystanders"][0]], f"beside-{len(made) + 1}"
            text = LONG["follows"]["ask"][language].format(name=name["other"] if language == "uk" else name["form"])
            items = [{"state": [], "facts": [fact]}]
            made[key] = {"id": key, "family": "beside", "language": language, "question": text, "items": items}
    return made


def questions(what: str) -> Records:
    """The questions of `what` in their order, as `Run` asks them; `parts`, those of the corpus that each answers."""
    own, _ = truth(what)
    chain = talks if what == "talks" else follows
    return {one["id"]: one for one in (wide(LONG[what]["parts"], own) if "parts" in LONG[what] else chain(own))}


def wide(lists: Json, own: Records) -> Iterator[Json]:
    for family, by in lists.items():
        every = [(language, parts) for language, some in by.items() for parts in some]
        for number, (language, parts) in enumerate(every, 1):
            listed = [f"{n}. {own[part]['question']}" for n, part in enumerate(parts, 1)]
            text = "\n".join([LONG["lead"][language], "", *listed])
            yield {"id": f"{family}-{number}", "family": family, "language": language, "question": text, "parts": parts}


def follows(own: Records) -> Iterator[Json]:
    number = 0
    for language, some in LONG["follows"]["of"].items():
        for listed, aside, _ in some:
            number, after = number + 1, dict[str, str]()
            for family, part in (("list", listed), ("aside", aside), ("beside", f"beside-{number}")):
                one = {"id": f"{family}-{number}", "family": family, "language": language, "parts": [part]}
                yield one | after | {"question": own[part]["question"]}
                after = {"after": one["id"]}


def talks(own: Records) -> Iterator[Json]:
    numbers = Counter[str]()
    for language, asked in LONG["talks"]["asked"].items():
        every = [{"family": "talk", "parts": [part], "question": own[part]["question"]} for part in asked]
        every += [one | {"family": "again" if one["parts"] else "summary"} for one in LONG["talks"]["again"][language]]
        before: Json = {}
        for one in every:
            numbers[one["family"]] += 1
            one |= {"id": f"{one['family']}-{numbers[one['family']]}", "language": language}
            yield (before := one | ({"after": before["id"]} if before else {}))


def held(own: Records, names: Json, spoken: dict[str, str], where: Where, records: Records) -> None:
    """Gives each record of an arm its `score`, in the gate's terms, with `each`, what it states of each part, and
    `read`: the parts' planted items, those whose passage the turn read, and those of them that it states. The passage
    is one that gives the item by its names; an item told over several sentences is read where each of them was."""
    talk = defaultdict[str, dict[str, list[bool]]](dict)  # by the language, what was stated of each question
    for one in records.values():
        answer, asked = said(one), one["asked"]
        before = talk[asked["language"]]
        parts = [own[part] for part in asked["parts"]]
        if len(parts) > 1:  # a mark may stand for any of them, so a topic is stated by its words alone
            parts = [one | {"items": [item | {"papers": ""} for item in one["items"]]} for one in parts]
        scores = [score(one, names, where, answer) for one in parts]
        states = each = [of["held"] for of in scores]
        recalls = [of["recall"] for of in scores if of["recall"]]  # a comparison has none, as in the gate
        if asked["family"] in ("again", "summary"):
            each = [
                [again for again, was in zip(told, before.get(part, []), strict=False) if was]
                for part, told in zip(asked["parts"], states, strict=True)
            ] or [subjects(own, names, before, answer)]
            recalls = [[sum(part), len(part)] for part in each if part]
        else:
            before |= dict(zip(asked["parts"], each, strict=True))
        nameless = asked["family"] in ("subject", "beside")  # no name tells which of its sentences a mark is to bear
        support = [] if nameless else [of["support"] for of in scores]
        one["score"] = {
            "recall": [sum(some) for some in zip(*recalls, strict=True)] or None,
            "support": [sum(of[n] for of in support) for n in (0, 1)],
            "mixed": any(of.get("mixed") for of in scores),
            "each": each,
            "read": found([own[part] for part in asked["parts"]], names, spoken, where, one, states),
        }


def subjects(own: Records, names: Json, before: Iterable[str], answer: Json) -> list[bool]:
    """Of the things that the conversation asked about, whether the answer names each; a question of one fact names
    none in the truth, and is left out."""
    lines = units(folded(whole(answer)))
    about = [names[name] for part in before if (name := own[part].get("about"))]
    return [any(stated(name, line.text) for line in lines) for name in about]


def found(
    parts: list[Json], names: Json, spoken: dict[str, str], where: Where, record: Json, states: list[list[bool]]
) -> list[int]:
    passages = {ref["ref"] for step in tools([record]) for ref in step["refs"] if ref["read"]}

    def met(item: Json) -> bool:
        own = [bool(where[fact] & passages) for fact in bearing(item, spoken, names)]
        return any(own) if own else all(where[fact] & passages for fact in item["facts"])

    items = [
        (met(item), said)
        for part, every in zip(parts, states, strict=True)
        for item, said in zip(part["items"], every, strict=False)  # a comparison has sides, and no items
        if item["facts"]  # a topic stands in no passage
    ]
    return [len(items), sum(read for read, _ in items), sum(read and said for read, said in items)]


def scored(what: str, out: Path) -> tuple[Records, dict[str, Records]]:
    """The questions, and every arm's records with what `held` reads in them."""
    asked, (own, names), spoken = questions(what), truth(what), sentences(LONG[what]["set"])
    where = {key: set(refs) for key, refs in json.loads((out / "where.json").read_text("utf-8")).items()}
    arms = kept(out, asked)
    for records in arms.values():
        held(own, names, spoken, where, records)
    return asked, arms


def covered(records: Records) -> dict[str, dict[str, int]]:
    """Of a family's planted items: how many there were, how many the turns read, and how many of those they state."""
    sums = defaultdict[str, Counter[str]](Counter)
    for one in records.values():
        sums[one["asked"]["family"]].update(dict(zip(PASSAGES, one["score"]["read"], strict=True)))
    return {family: dict(of) for family, of in sums.items()}


def row(key: str, one: Json) -> list[Any]:
    planted, read, said = one["score"]["read"]
    return [
        key, " ".join(one["asked"]["parts"]) or "the conversation", one["turn"]["state"],
        ", ".join(f"{sum(part)}/{len(part)}" for part in one["score"]["each"]), f"{read}/{planted}", f"{said}/{read}",
        marked([one])["handoff"], len(one["calls"]), f"{one['usd']:.4f}",
    ]  # fmt: skip


def read(what: str, out: Path) -> None:
    """Prints the tables, and keeps their numbers in the run's record."""
    asked, arms = scored(what, out)
    passages = {arm: covered(records) for arm, records in arms.items() if records}
    recorded(out, arms, [], passages=passages)
    tables({arm: [*records.values()] for arm, records in arms.items()})
    rows = [[family, arm, *of.values()] for arm, by in passages.items() for family, of in by.items()]
    table(["family", "arm", *PASSAGES], rows)
    for arm, records in arms.items():
        heads = [arm, "asks", "state", "stated, by part", "read", "stated of the read", "handoff", "model calls", "USD"]
        table(heads, [row(key, one) for key, one in records.items()])
        whole = {
            "questions asked": f"{len(records)} of {len(asked)}",
            "answers that cite what was not read": ungrounded(asked, records),
        }
        table([arm, ""], [[key, value or "none"] for key, value in (whole | counted(records)).items()])
        if records:
            used(arm, [*records.values()])
    shown(asked, arms)


def main(verb: str, what: str, *more: str) -> int:
    if verb == "read":
        read(what, Path(*more))
        return 0
    corpus, model, spend, out, arm, *chosen = more
    if arm in BASELINES:
        raise Refused(f"{arm} is a baseline's name, and a baseline is asked one question at a time")
    of = LONG[what]["set"]
    ask(f"agent-{what}", of, Run(of, corpus, model, Path(spend), Path(out), arm, questions(what)), chosen)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
