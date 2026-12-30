"""What a change of the tools does to the agent's answers (docs/plans/narrow-subjects.md, N1.5): a pass of the agent
before it and one after, of one set and one model, held together question by question.

    python paired.py <set> <before> <after> <labelled before> <labelled after>

`<set>`, `<before>` and `<after>` are those of `agent_gate.py`, the later run with its baselines; the other two are runs
of `labelled.py`. No model is asked. Passes of two models, by the record of each run, are refused: what the models
differ by would be read as the change. It ends with 0 where every rule holds; what is not judged is printed beside them:

- **1 gain**: of the sweeps that name nothing, by a subject and by a question, the mean recall is above the earlier one
  by the exact paired test. Between `p` and twice as much the plan has both builds asked again.
- **2 other words**, not judged: of the sentences planted for the subjects how many some tool returned a passage of, and
  of how many the answer cites one, by whether they share a word with their question. A passage that the answer names to
  leave it out is cited too.
- **3 harmless**: profiles, lists and chains together fall by no more than `loss`, and each rule of the first gate that
  held before holds. What each of those read is printed below.
- **4 cost**: the tool calls and the USD a question are no more than `dearer` times the earlier ones.
- **5 real corpus**: the documents that an answer cites are not behind the earlier ones by the same test, and the share
  of its marks inside the subject falls by no more than `inside`.
"""

import json
import sys
from collections import Counter
from collections.abc import Callable, Iterable
from fractions import Fraction
from pathlib import Path
from statistics import mean

import labelled
from agent_gate import Json, Records, Refused, Rule, complete, number, recall, rules, scored, sentences, table, tools
from narrow import stems
from score import ahead, gained, share

Pair = tuple[Json, Json]  # a question's records, the earlier one first


def both(before: Records, after: Records, wanted: Callable[[Json], bool] = lambda asked: True) -> list[Pair]:
    """The records of the questions that are `wanted`, by what was asked."""
    return [(before[key], one) for key, one in after.items() if wanted(one["asked"])]


def gain(pairs: list[Pair]) -> tuple[bool, str]:
    recalls = [(recall(now), recall(was)) for was, now in pairs]
    more, p = gained(recalls)
    wins, apart, sign = ahead(recalls)
    now, was = (float(mean(side)) for side in zip(*recalls, strict=True))
    said = (
        f"{was:.3f} to {now:.3f}, {float(more):+.3f}, p {p:.4f}; ahead on {wins} of {apart} that differ, p {sign:.4f}"
    )
    return p < number("p"), said


def unnamed(pairs: list[Pair]) -> Rule:
    holds, said = gain(pairs)
    _, subjects = gain([pair for pair in pairs if pair[0]["asked"]["by"] == "subject"])
    return "1 gain", holds, f"{len(pairs)} sweeps {said}; by a subject {subjects}"


def harmless(pairs: list[Pair], judged: list[tuple[Rule, Rule]]) -> Rule:
    """`judged`, the rules of the first gate, each as it was read before and after."""
    change = mean(recall(now) - recall(was) for was, now in pairs)
    broken = [now[0] for was, now in judged if was[1] and not now[1]]
    holds = change >= -number("loss", "passes") and not broken
    return (
        "3 harmless",
        holds,
        f"{len(pairs)} questions {float(change):+.3f}; rules lost: {', '.join(broken) or 'none'}",
    )


def cost(pairs: list[Pair]) -> Rule:
    """Held by the sums, in which the tool calls are whole numbers: a mean would miss a tie by its last digit."""
    calls, usd = (
        [sum(map(of, side)) for side in zip(*pairs, strict=True)]
        for of in (lambda one: len(tools([one])), lambda one: one["usd"])
    )
    holds = all(now <= number("dearer", "narrow") * was for was, now in (calls, usd))
    said = "tool calls {:.1f} to {:.1f}, USD {:.4f} to {:.4f} a question"
    return "4 cost", holds, said.format(*(total / len(pairs) for total in (*calls, *usd)))


def real(pairs: list[Pair]) -> Rule:
    documents = [(Fraction(was["score"]["documents"]), Fraction(now["score"]["documents"])) for was, now in pairs]
    _, behind = gained(documents)
    was, now = (
        mean(share(one["score"]["inside"]) for one in side if one["score"]["inside"][1])
        for side in zip(*pairs, strict=True)
    )
    holds = behind >= number("p") and now >= was - number("inside", "narrow")
    said = "{} questions, documents cited {:.1f} to {:.1f}, behind by p {:.4f}; marks inside {:.2f} to {:.2f}"
    means = (float(mean(side)) for side in zip(*documents, strict=True))
    return "5 real corpus", holds, said.format(len(pairs), *means, behind, float(was), float(now))


def told(records: Iterable[Json], alike: set[str], where: dict[str, list[str]]) -> Counter[str]:
    """Of the sentences planted for the subjects, by whether they are `alike` with their question in a word: `all`,
    those that a tool `returned` a passage of, and those of which the answer `cited` one."""
    found = Counter[str]()
    for one in records:
        given = {ref["ref"] for step in tools([one]) for ref in step["refs"] if ref["read"]}
        for item, held in zip(one["asked"]["items"], one["score"]["held"], strict=True):
            [fact] = item["facts"]
            words = "share a word" if fact in alike else "share none"
            found[f"{words}, all"] += 1
            found[f"{words}, returned"] += bool(given & {ref for ref in where[fact] if ref.startswith("chunk:")})
            found[f"{words}, cited"] += held
    return found


WORDS, HOWS = ("share a word", "share none"), ("all", "returned", "cited")


def main(of: str, *outs: str) -> int:
    before, after, *lifelong = map(Path, outs)
    models = [str(json.loads((out / "run.json").read_text("utf-8"))["model"]) for out in (before, after, *lifelong)]
    if len({*models}) > 1:
        raise Refused(f"the passes are not of one model: {', '.join(models)}")
    (_, was), (questions, now) = scored(of, before), scored(of, after)
    gates = [*zip(rules(questions, was), rules(questions, now), strict=True)]  # refused where a question is missing
    spoken = sentences(of)
    sweeps = [one for one in questions.values() if one["family"] == "sweep" and one["by"] == "subject"]
    alike = {
        fact
        for one in sweeps
        for item in one["items"]
        for fact in item["facts"]
        if stems(spoken[fact]) & stems(one["question"])
    }
    rows = []
    for name, out, arms in ("before", before, was), ("after", after, now):
        where = json.loads((out / "where.json").read_text("utf-8"))
        found = told((arms["agent"][one["id"]] for one in sweeps), alike, where)
        rows.append([name, *(found[f"{words}, {how}"] for words in WORDS for how in HOWS)])
    table(["2 other words", *(f"{words}, {how}" for words in WORDS for how in HOWS)], rows)
    agents = was["agent"], now["agent"]
    judged = [
        unnamed(both(*agents, lambda one: one["family"] == "sweep" and one["by"] in ("subject", "question"))),
        harmless(both(*agents, lambda one: one["family"] in ("profile", "roster", "chain")), gates),
        cost(both(*agents)),
    ]
    cited = [labelled.scored(out) for out in lifelong]
    for asked, arms in cited:
        complete(asked, arms, ["off"])
    (_, earlier), (_, later) = cited
    judged.append(real(both(earlier["off"], later["off"])))
    table(["rule", "holds", "read"], [[name, "yes" if holds else "NO", said] for name, holds, said in judged])
    read = [[name, said, then] for (name, _, said), (_, _, then) in gates]
    table(["rule of the first gate", "before", "after"], read)
    return 0 if all(holds for _, holds, _ in judged) else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
