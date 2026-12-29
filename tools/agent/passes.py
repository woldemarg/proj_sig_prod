"""The gate of the agent's follow-up (docs/plans/agent-followup.md, package 4): the questions of a corpus with cases
asked several times of two builds of the agent, and its rules read from the answers that were stored.

    python passes.py <set> <after> [<before>]

`<set>` is the corpus as `agent_gate.py` takes it. `<after>` and `<before>` are the run's folders that it wrote with the
later and the earlier build, each with the `where.json` of its own deployment: each arm named
`agent-<n>` is one pass of the agent, and the baselines stand in `<after>`. Without `<before>` the rules that hold two
builds together are not read, and without the baselines as well only the first two are.

**Several passes are one result**: what is so or not of a question by the majority of the passes, its recall by the
median one, support by the counts of all, added up, a list's precision by the mean, where a pass that lists nothing
counts as 0. Grounding is held to in every pass. Whether two things of one name are mixed up is told of each pass, and
decides nothing.

**What the passes of one build differ by** is printed too: the mean recall of some families and of each, between the
least and the greatest pass, and the USD, by the ratio of the two. A bound that two builds are held to lies outside it:
so rule 6 calls a loss only what is wider than that and falls on more questions than were won. Rules 3 and 4, of the
follow-up, were set before any of it was measured: they are printed, and decide nothing.

**What an answer calls current** no rule of words can say: "neither is current" is right, and "it was changed to" is
not. So of the differences that have no newest value each answer is read by a person: `<after>/verdicts.json` says of
`<arm>/<question>` whether it calls a value current or replaced. No rule is read before each has its verdict.
"""

import json
import re
import sys
from collections import Counter
from collections.abc import Iterable
from fractions import Fraction
from pathlib import Path
from statistics import fmean, mean
from typing import Any

from agent_gate import (
    BASELINES,
    LISTED,
    Json,
    Records,
    Refused,
    Rule,
    complete,
    counted,
    number,
    paired,
    recall,
    recorded,
    rule_1,
    rule_2,
    rule_3,
    rule_4,
    rule_5,
    scored,
    sentences,
    table,
    tables,
    tools,
    ungrounded,
    used,
)
from planted import DESIGN, told
from score import ahead, bearing, share

LANGUAGES, NUMBERS = ("en", "uk"), DESIGN["passes"]
NAMED, WIDE = ("profile", "roster", "chain"), ("sweep", "overview")  # families that ask of a named thing, or of none
Passes = dict[str, Records]  # by the arm


def together(passes: Passes) -> Records:
    """Each question's record of all the passes: what `score` read in them, as one."""
    found = dict[str, Json]()
    for question, record in next(iter(passes.values())).items():
        scores = [records[question]["score"] for records in passes.values()]
        one: Json = {"recall": None}
        if scores[0]["recall"]:
            one["recall"] = sorted((score["recall"] for score in scores), key=share)[len(scores) // 2]
        one["support"] = [sum(counts) for counts in zip(*(score["support"] for score in scores), strict=True)]
        if "rows" in scores[0]:
            one["rows"] = [*mean(share(score["rows"]) for score in scores).as_integer_ratio()]
        for key in {"cited", "told", "led"} & scores[0].keys():
            one[key] = 2 * sum(score[key] for score in scores) > len(scores)
        found[question] = {"asked": record["asked"], "score": one}
    return found


def apart(passes: Passes) -> dict[str, Json]:
    """What the passes of one build differ by."""
    first = next(iter(passes.values()))
    each = dict.fromkeys(one["asked"]["family"] for one in first.values() if one["score"]["recall"])
    found = dict[str, Json]()
    for families in (NAMED, WIDE, *((one,) for one in each)):
        means = [
            fmean(float(recall(one)) for one in records.values() if one["asked"]["family"] in families)
            for records in passes.values()
        ]
        found[f"recall: {', '.join(families)}"] = {
            "passes": [round(one, 4) for one in means],
            "apart": round(max(means) - min(means), 4),
        }
    for name, families in ("USD", ()), ("USD: sweep, profile, roster, chain, overview", (*NAMED, *WIDE)):
        sums = [
            sum(one["usd"] for one in records.values() if not families or one["asked"]["family"] in families)
            for records in passes.values()
        ]
        found[name] = {"passes": [round(one, 4) for one in sums], "apart": round(max(sums) / min(sums), 2)}
    return found


# The rules.


def newest_first(records: Records) -> Rule:
    asked = [one for one in records.values() if one["asked"].get("by") == "dated"]
    led = [one["asked"] for one in asked if one["score"]["led"]]
    uk = sum(one["language"] == "uk" for one in led)
    holds = len(led) >= NUMBERS["led"] and uk >= NUMBERS["led_uk"]
    missed = [one["asked"]["id"] for one in asked if not one["score"]["led"]]
    return (
        "1 newest first",
        holds,
        f"{len(led)} of {len(asked)}, {uk} in Ukrainian; not {', '.join(missed) or 'one missed'}",
    )


def no_false_update(passes: Passes, verdicts: dict[str, bool]) -> Rule:
    said, unread = Counter[str](), list[str]()
    for arm, records in passes.items():
        for key, one in records.items():
            if one["asked"].get("by") not in ("undated", "variant"):
                continue
            at = f"{arm}/{key}"
            if at not in verdicts:
                unread.append(at)
            said[key] += verdicts.get(at, False)
    if unread:
        raise Refused(f"{len(unread)} answers are to be read for `verdicts.json`: {', '.join(unread)}")
    wrong = [key for key, count in said.items() if 2 * count > len(passes)]
    read = f"{len(wrong)} of {len(said)} call a value current or replaced: {', '.join(wrong) or 'none'}"
    return "2 no false update", len(wrong) <= NUMBERS["claimed"], f"{read}; in single passes {said.total()}"


def lost(records: Iterable[Json], spoken: dict[str, str], where: dict[str, list[str]], names: Json) -> Counter[str]:
    """What became of the planted items: `stated`; or of the passages that state one with its names, `read` by the
    agent, else `previewed` in a listing, else `never` shown."""
    found = Counter[str]()
    for one in records:
        given = {
            how: {ref["ref"] for step in tools([one]) if step["tool"] in by for ref in step["refs"] if ref["read"]}
            for how, by in (("read", ("read",)), ("previewed", ("search", "facet")))
        }
        for item, held in zip(one["asked"]["items"], one["score"]["held"], strict=True):
            own = {ref for fact in bearing(item, spoken, names) for ref in where[fact] if ref.startswith("chunk:")}
            found["stated" if held else next((how for how, refs in given.items() if own & refs), "never")] += 1
    return found


def previews(before: dict[str, Counter[str]], after: dict[str, Counter[str]]) -> Rule:
    fell = {of: (before[of]["previewed"], after[of]["previewed"]) for of in LANGUAGES}
    holds = all(now <= (1 - number("fall", "passes")) * was for was, now in fell.values())
    return "3 previews", holds, "missed after a preview " + ", ".join(f"{of} {a} to {b}" for of, (a, b) in fell.items())


def no_loss(before: Records, after: Records) -> Rule:
    def change(languages: Iterable[str]) -> Fraction:
        keys = [
            key
            for key, one in after.items()
            if one["asked"]["family"] in ("sweep", "profile") and one["asked"]["language"] in languages
        ]
        return mean(recall(after[key]) - recall(before[key]) for key in keys)

    every, each = change(LANGUAGES), {of: change([of]) for of in LANGUAGES}
    least, least_each = -number("loss", "passes"), -number("loss_each", "passes")
    holds = every >= least and all(one >= least_each for one in each.values())
    said = ", ".join(f"{of} {float(one):+.3f}" for of, one in each.items())
    return "4 no loss", holds, f"recall of sweep and profile {float(every):+.3f}; {said}"


def no_fall(families: tuple[str, ...], was: Records, now: Records, within: float) -> Rule:
    """A loss is wider than what passes of one build are apart, `within`, and falls on more questions than are won. Of
    builds of one pass each nothing tells how far apart they are, and any loss is one."""
    pairs = [(recall(one), recall(was[key])) for key, one in now.items() if one["asked"]["family"] in families]
    won, differ, _ = ahead(pairs)
    change = round(fmean(float(mine - theirs) for mine, theirs in pairs), 4)
    holds = 2 * won >= differ or change >= -within
    said = f"{change:+.4f}, passes of one build are up to {within} apart; ahead on {won} of {differ} that differ"
    return f"no loss: {', '.join(families)}", holds, said


def both_dates(records: Records) -> Rule:
    """Of every dated difference, where the first gate's rule counts those that are given with both their sources."""
    without = [key for key, one in records.items() if one["asked"].get("by") == "dated" and not one["score"]["told"]]
    return "5.6 dates", len(without) <= NUMBERS["dateless"], f"without both dates: {', '.join(without) or 'none'}"


def first_gate(questions: Records, passes: Passes, arms: dict[str, Records]) -> list[Rule]:
    """The rules of the first gate on the later build, its margins as they were."""
    agent = together(passes)
    held = {**{arm: arms[arm] for arm in BASELINES}, "agent": agent}
    wrong = [f"{arm}/{key}" for arm, records in passes.items() for key in ungrounded(questions, records)]
    read = [
        rule_1(paired(questions, held, LISTED)),
        rule_2(paired(questions, held, ["focused"])),
        rule_3(wrong),
        rule_4([one for one in agent.values() if one["asked"]["family"] == "roster"]),
        rule_5(
            [(one["asked"], one) for one in agent.values() if one["asked"]["family"] == "comparison"],
            NUMBERS["comparison"],
        ),
    ]
    return [*((f"5.{name}", holds, said) for name, holds, said in read), both_dates(agent)]


def loaded(of: str | Path, out: Path) -> tuple[Records, dict[str, Records], Passes]:
    """The questions, every arm, and the passes of the agent among them, each whole."""
    questions, arms = scored(of, out)
    passes = {arm: records for arm, records in arms.items() if re.fullmatch(r"agent-\d+", arm)}
    if len(passes) % 2 == 0:
        raise Refused(f"{len(passes)} passes have no majority")
    complete(questions, arms, passes)
    return questions, arms, passes


def main(corpus: str, after: str, before: str = "") -> int:
    verdicts, truth, spoken = Path(after, "verdicts.json"), told(corpus), sentences(corpus)
    outs = {"after": Path(after)} | ({"before": Path(before)} if before else {})
    builds = {build: loaded(corpus, out) for build, out in outs.items()}
    if len(counts := {len(passes) for _, _, passes in builds.values()}) > 1:
        raise Refused(f"the builds have {' and '.join(map(str, sorted(counts)))} passes: sums are held against sums")

    went = dict[str, dict[str, Counter[str]]]()
    differ = {build: apart(passes) for build, (_, _, passes) in builds.items()}
    for build, (_, _, passes) in builds.items():
        every = [one for records in passes.values() for one in records.values()]
        used(build, every)
        where = json.loads((outs[build] / "where.json").read_text("utf-8"))
        went[build] = {
            of: lost(
                (one for one in every if one["asked"]["family"] in LISTED and one["asked"]["language"] == of),
                spoken, where, truth["names"],
            )
            for of in LANGUAGES
        }  # fmt: skip
        for arm, records in passes.items():
            table([f"{build}, {arm}", ""], [[key, value or "none"] for key, value in counted(records).items()])
        recorded(outs[build], builds[build][1], [], apart=differ[build])
    questions, arms, passes = builds["after"]
    shown: dict[str, list[Json]] = {arm: [*arms[arm].values()] for arm in BASELINES if arm in arms}
    for build, (_, _, of) in builds.items():
        shown[build] = [one for records in of.values() for one in records.values()]
    tables(shown)
    hows = ("stated", "previewed", "read", "never")
    table(
        ["planted items", *hows],
        [[f"{b}, {of}", *(c[how] for how in hows)] for b, by in went.items() for of, c in by.items()],
    )

    differs: list[list[Any]] = [
        [build, name, *one["passes"], one["apart"]] for build, of in differ.items() for name, one in of.items()
    ]
    table(["build", "of one build", *(f"pass {n}" for n, _ in enumerate(passes, 1)), "apart"], differs)

    read = json.loads(verdicts.read_text("utf-8")) if verdicts.exists() else {}
    judged, printed = [newest_first(together(passes)), no_false_update(passes, read)], list[Rule]()
    if before:
        was, now = together(builds["before"][2]), together(passes)
        printed = [previews(went["before"], went["after"]), no_loss(was, now)]
        for n, families in enumerate((NAMED, WIDE), 1):
            within = max(of[f"recall: {', '.join(families)}"]["apart"] for of in differ.values())
            name, holds, said = no_fall(families, was, now, within)
            judged.append((f"6.{n} {name}", holds, said))
    if before or any(arm in arms for arm in BASELINES):
        complete(questions, arms, BASELINES)
        judged += first_gate(questions, passes, arms)
    told_of = [*judged, *((f"{name}, printed only", holds, said) for name, holds, said in printed)]
    recorded(outs["after"], arms, told_of, apart=differ["after"])
    table(["rule", "holds", "read"], [[name, "yes" if holds else "NO", said] for name, holds, said in told_of])
    return 0 if all(holds for _, holds, _ in judged) else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
