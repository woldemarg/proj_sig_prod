"""The agent's long research: whether one turn carries many questions, and a conversation keeps what it has told.

    <the environment of agent_gate.py> python long.py run <wide|talks> <corpus> <model> <spend.csv> <out> <arm> \\
        [<family or question> ...]
    python long.py read <wide|talks> <out>

`evals/suites/agent-cases/long.json` names the committed corpus that each is asked over and its questions, by their ids
there:

- **wide**: four questions, two in each language, each of five or six of the corpus's own at once, a heading for each;
- **talks**: two conversations, one in each language. 18 questions of the corpus (`talk`), each of another thing, then
  five about the conversation itself (`again`): the first thing asked about, the one after it, two values, the parts of
  a thing, one table of every list so far; and a `summary`. To choose `summary-1` is to ask the whole English one, and
  `summary-2` the Ukrainian.

They are asked, priced and kept as the gate's questions are (`agent_gate.py`, which says what `<out>` and `<arm>` are
and what the environment holds), a conversation in one session and in its order. An answer is held against the truth of
each question it answers by `score.py`; no model judges. The recall of a question about the conversation is the share
of what the earlier answers stated, right or not whole, that it states again, and of a summary the things asked about
that it names, but for those of a question of one fact, whose name the truth does not hold. `read` prints the gate's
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
    table,
    tables,
    tools,
    ungrounded,
    used,
)
from planted import EVALS, told
from score import Where, folded, score, stated, units, whole

LONG: Json = json.loads((EVALS / "suites" / "agent-cases" / "long.json").read_text("utf-8"))
PASSAGES = ("planted", "read", "stated of the read")


def truth(what: str) -> tuple[Records, Json]:
    """The questions of the corpus that `what` is asked over, by their ids, and its names."""
    of = told(LONG[what]["set"])
    return {one["id"]: one for one in of["questions"]}, of["names"]


def questions(what: str) -> Records:
    """The questions of `what` in their order, as `Run` asks them; `parts`, those of the corpus that each answers."""
    own, _ = truth(what)
    return {one["id"]: one for one in (wide(own) if what == "wide" else talks(own))}


def wide(own: Records) -> Iterator[Json]:
    every = [(language, parts) for language, some in LONG["wide"]["parts"].items() for parts in some]
    for number, (language, parts) in enumerate(every, 1):
        listed = [f"{n}. {own[part]['question']}" for n, part in enumerate(parts, 1)]
        text = "\n".join([LONG["wide"]["lead"][language], "", *listed])
        yield {"id": f"wide-{number}", "family": "wide", "language": language, "question": text, "parts": parts}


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


def held(own: Records, names: Json, where: Where, records: Records) -> None:
    """Gives each record of an arm its `score`, in the gate's terms, with `each`, what it states of each part, and
    `read`: the parts' planted items, those whose passage the turn read, and those of them that it states."""
    talk = defaultdict[str, dict[str, list[bool]]](dict)  # by the language, what was stated of each question
    for one in records.values():
        answer, asked = one["turn"]["answer"] or {"text": "", "inclusions": []}, one["asked"]
        before = talk[asked["language"]]
        scores = [score(own[part], names, where, answer) for part in asked["parts"]]
        states = each = [of["held"] for of in scores]
        recalls = [of["recall"] for of in scores if of["recall"]]  # a comparison has none, as in the gate
        if asked["family"] in ("again", "summary"):
            each = [
                [again for again, was in zip(said, before.get(part, []), strict=False) if was]
                for part, said in zip(asked["parts"], states, strict=True)
            ] or [subjects(own, names, before, answer)]
            recalls = [[sum(part), len(part)] for part in each if part]
        else:
            before |= dict(zip(asked["parts"], each, strict=True))
        one["score"] = {
            "recall": [sum(some) for some in zip(*recalls, strict=True)] or None,
            "support": [sum(of["support"][n] for of in scores) for n in (0, 1)],
            "mixed": any(of.get("mixed") for of in scores),
            "each": each,
            "read": found(asked["parts"], own, where, one, states),
        }


def subjects(own: Records, names: Json, before: Iterable[str], answer: Json) -> list[bool]:
    """Of the things that the conversation asked about, whether the answer names each; a question of one fact names
    none in the truth, and is left out."""
    lines = units(folded(whole(answer)))
    about = [names[name] for part in before if (name := own[part].get("about"))]
    return [any(stated(name, line.text) for line in lines) for name in about]


def found(parts: list[str], own: Records, where: Where, record: Json, states: list[list[bool]]) -> list[int]:
    passages = {ref["ref"] for step in tools([record]) for ref in step["refs"] if ref["read"]}
    items = [
        (any(where[fact] & passages for fact in item["facts"]), said)
        for part, every in zip(parts, states, strict=True)
        for item, said in zip(own[part]["items"], every, strict=False)  # a comparison has sides, and no items
    ]
    return [len(items), sum(read for read, _ in items), sum(read and said for read, said in items)]


def scored(what: str, out: Path) -> tuple[Records, dict[str, Records]]:
    """The questions, and every arm's records with what `held` reads in them."""
    asked, (own, names) = questions(what), truth(what)
    where = {key: set(refs) for key, refs in json.loads((out / "where.json").read_text("utf-8")).items()}
    arms = kept(out, asked)
    for records in arms.values():
        held(own, names, where, records)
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
