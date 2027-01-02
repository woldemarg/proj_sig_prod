"""The agent over a corpus whose documents carry labels: where its answers look (docs/plans/agent-map-and-cases.md,
A5H.3; docs/plans/graph-navigation.md, N4.1). No sentence was planted there, so nothing tells whether an answer is
right.

    IG_ADMIN_DATABASE_URL=<administrator> python labelled.py begin <corpus> <set> <out> [<suite>]
    <the environment of agent_gate.py> python labelled.py run <corpus> <model> <spend.csv> <out> <arm> [<question> …]
    python labelled.py read <out>

`<set>` is the folder of the lifelong set, which git ignores, with the texts of the suite's questions beside its
manifest (`places.py`). `<suite>` is the one that is asked, `lifelong-places` if left out. `begin` writes nothing into
the set, since ingestion reads it and no service reads an answer. Into `<out>` it writes the set's `documents.jsonl`;
`truth.json`, the questions in the form that the gate's runner asks, each with its rubrics, and the documents of each
rubric; `where.json`, the references that give each current document of the corpus; and `map.json`, the level of each
community of the served map and where each passage and document lies on it: a passage in the community and the domain of
its heaviest topic, a document where the most of its passages do. An answer is measured by its marks: the documents of
its question's rubrics that it cites, once each; how many of the rubrics; and the share of its marks that lie in them.
`read` keeps those in the run's record too.

**`lifelong-research`** has two kinds of questions, which look for parts of the map. What the parts are `begin` takes
from the served one, by the numbers of `design.json`'s `research`:

- an **overview** asks what the large parts of the corpus are, and those are the domains with a `part` of its passages
  at the least; or what those of one area are, which its rubrics name: the communities with such a part of the domain
  in which the most of the rubrics' passages lie;
- a **multi-branch** question asks of several rubrics at once, and its parts are the communities in which the `home`
  share of a rubric's documents lie. The communities that hold the most of each rubric must be `communities` at the
  least, or nothing is written.

An answer **confirms** a part where it cites a passage or a document that lies there, and for a multi-branch question
one of its rubrics. A part that it names by a reference alone confirms nothing, since a turn opens with the map: those
are counted apart. Beside them stands how the model went over the map (`moves`).
"""

import json
import os
import shutil
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable
from itertools import chain
from pathlib import Path
from statistics import fmean
from typing import Any

import places
import psycopg
from agent_gate import Records, Run, ask, counted, kept, number, recorded, said, table, tables, used
from planted import EVALS, told
from ready import CURRENT, where
from score import Where, looked, share
from telemetry import NODES, OVERVIEW, TEXTS, cited, gave, named, new, ordered, own, through

Json = dict[str, Any]
Lies = dict[str, list[str]]  # of a passage or a document, the community and the domain that it lies in
LOOKED = ("documents", "rubrics", "inside")  # what an answer is measured by
MOVES = ("entered", "down", "up", "sideways", "into passages")
SERVED = """
SELECT 'community:' || o.community_id, o.level FROM analytics_api.communities_v1 o
JOIN analytics_api.runs_v1 r USING (corpus_id, run_id) WHERE corpus_id = %(corpus)s AND r.current
"""
LYING = """
SELECT DISTINCT ON (k.chunk_id) 'chunk:' || k.chunk_id, 'community:' || m.community_id, 'community:' || o.parent_id
FROM graph_api.chunk_concepts_v1 k JOIN analytics_api.runs_v1 r ON r.corpus_id = k.corpus_id AND r.current
JOIN analytics_api.community_members_v1 m ON m.run_id = r.run_id AND m.concept_id = k.concept_id
JOIN analytics_api.communities_v1 o ON o.run_id = m.run_id AND o.community_id = m.community_id
WHERE k.corpus_id = %(corpus)s ORDER BY k.chunk_id, k.weight DESC, k.concept_id
"""


def most(some: Iterable[str]) -> str:
    """The one that comes most often, of several the first by its name."""
    count = Counter(some)
    return min(count, key=lambda one: (-count[one], one))


def placed(lying: Lies, gives: dict[str, list[str]]) -> Lies:
    """Where each passage lies, and each document, by what gives it: in the community that holds the most of its
    passages."""
    found = dict(lying)
    for refs in gives.values():
        lies = {lying[ref][0]: lying[ref][1] for ref in refs if ref in lying}
        home = most(lying[ref][0] for ref in refs if ref in lying) if lies else ""
        found |= {ref: [home, lies[home]] for ref in refs if home and ref.startswith("document:")}
    return found


def parts(asked: Json, lies: Lies, gives: dict[str, list[str]], rubrics: dict[str, list[str]]) -> list[str]:
    """The parts of the map that a research question looks for (above)."""
    of = {
        code: {ref for paper in rubrics[code] for ref in gives.get(paper, ()) if ref in lies}
        for code in asked["rubrics"]
    }
    if gone := [code for code, refs in of.items() if not refs]:
        raise SystemExit(f"{asked['id']}: nothing of {', '.join(gone)} lies on the map")
    if asked["kind"] == OVERVIEW:
        laid = [on for ref, on in lies.items() if ref.startswith("chunk:")]
        area = [lies[ref][1] for ref in chain(*of.values()) if ref.startswith("chunk:")]
        of_it = most(area) if area else None
        under = Counter((home for home, domain in laid if domain == of_it) if area else (on[1] for on in laid))
        found = {node for node, count in under.items() if count >= number("part", "research") * under.total()}
    else:
        homes = [Counter(lies[ref][0] for ref in refs if ref.startswith("document:")) for refs in of.values()]
        if (apart := len({most(home) for home in homes})) < number("communities", "research"):
            raise SystemExit(f"{asked['id']}: its rubrics lie in {apart} communities")
        least = number("home", "research")
        found = {node for home in homes for node, count in home.items() if count >= least * home.total()}
    if not found or None in found:  # of a map of one level no passage has a domain
        raise SystemExit(f"{asked['id']}: the map has no part that it asks of")
    return sorted(found)


def begin(url: str, corpus: str, folder: Path, out: Path, suite: Path | None = None) -> None:
    rubrics = defaultdict[str, list[str]](list)
    for one in json.loads((folder / "manifest.json").read_text("utf-8"))["documents"]:
        rubrics[one["topic"]].append(one["id"])
    with psycopg.connect(url) as conn:
        served, levels, lying = ([*conn.execute(one, {"corpus": corpus})] for one in (CURRENT, SERVED, LYING))
    found = where({"facts": {}, "papers": {paper: [paper] for paper, *_ in served}}, served)
    gives = {paper: sorted(refs) for paper, refs in found.items()}
    current = {*chain(*gives.values())}
    lies = placed({ref: on for ref, *on in lying if ref in current}, gives)
    questions = [
        {"id": one["id"], "family": one.get("kind", "place"), "language": one["language"], "question": text}
        | {"rubrics": one["rubrics"]}
        | ({"parts": parts(one, lies, gives, rubrics)} if "kind" in one else {})
        for one, text in places.suite(folder, suite)
    ]
    truth = {"names": {}, "facts": {}, "questions": questions, "papers": rubrics}
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy(folder / "documents.jsonl", out)
    for name, of in {"truth": truth, "where": gives, "map": {"levels": dict(levels), "lies": lies}}.items():
        (out / f"{name}.json").write_text(json.dumps(of, ensure_ascii=False, indent=1), "utf-8", newline="\n")


def moves(record: Json, levels: dict[str, int]) -> Counter[str]:
    """How a turn's model went over the map. A node that a call of its names for the first time was entered where the
    last call that had given it named no node, as the map that opens a turn does not and a list by a subject; else the
    model went to it from the node that this call named: down, up or sideways by their levels. And the calls that gave
    the text of a passage which the turn had not, by a node or by the name of a passage or a document that a call over
    the graph had given first."""
    rows = [row for row in ordered(record) if not row["error"]]
    came, found, been = new(rows), Counter[str](), set[str]()
    for row in own(rows):
        nodes = {name for name in named(row) if name.startswith(NODES)}
        texts = {name for name in named(row) if name.startswith(TEXTS)}
        if came[row["seq"]] and through(row, rows, texts) == "graph":
            found["into passages"] += 1
        for node in nodes - been:
            by = [named(one) for one in rows if one["call"] < row["call"] and node in gave(one)][-1:]
            beside = [levels.get(one, 0) for one in chain(*by) if one.startswith(NODES)]  # a topic is of level 0
            level = levels.get(node, 0)
            if not beside:
                found["entered"] += 1
            else:
                found["sideways" if level in beside else "down" if level < min(beside) else "up"] += 1
        been |= nodes
    return found


def confirmed(asked: Json, answer: set[str], lies: Lies, inside: set[str]) -> tuple[set[str], set[str]]:
    """Of the parts that a research question looks for, those that the references of an answer confirm, and those that
    it names alone."""
    marks = answer if asked["family"] == OVERVIEW else answer & inside
    holds = {node for ref in marks for node in lies.get(ref, ())} & {*asked["parts"]}  # no node lies anywhere
    return holds, (answer & {*asked["parts"]}) - holds


def scored(out: Path) -> tuple[Records, dict[str, Records]]:
    """The questions, and the records of every arm that has any with where their answers look, in the gate's terms: no
    recall."""
    truth = told(out)
    gives: Where = {key: set(refs) for key, refs in json.loads((out / "where.json").read_text("utf-8")).items()}
    questions = {one["id"]: one for one in truth["questions"]}
    arms = {arm: records for arm, records in kept(out, questions).items() if records}
    lay = json.loads(path.read_text("utf-8")) if (path := out / "map.json").exists() else {}  # an older run has none
    for one in (one for records in arms.values() for one in records.values()):
        asked = one["asked"]
        one["score"] = {"recall": None, "support": [0, 0]} | looked(asked, truth["papers"], gives, said(one))
        one["moves"] = moves(one, lay["levels"]) if lay else None
        if "parts" in asked:
            inside = {
                ref for code in asked["rubrics"] for paper in truth["papers"][code] for ref in gives.get(paper, ())
            }
            holds, alone = confirmed(asked, cited(one), lay["lies"], inside)
            one["score"] |= {"parts": [len(holds), len(asked["parts"])], "alone": len(alone)}
    return questions, arms


def read(out: Path) -> None:
    """Prints what every arm's answers cite and the tools they took, and keeps it in the run's record. An answer that
    marks no passage and no document, but nodes of the map alone, has no share of marks and is no part of its mean."""
    (questions, arms), told_of = scored(out), dict[str, dict[str, Json]]()
    tables({arm: [*records.values()] for arm, records in arms.items()})
    for arm, records in arms.items():
        each = told_of[arm] = {key: {of: one["score"][of] for of in LOOKED} for key, one in records.items()}
        rows = [
            [key, questions[key]["language"], of["documents"], *("{}/{}".format(*of[by]) for by in LOOKED[1:])]
            for key, of in each.items()
        ]
        documents = fmean(of["documents"] for of in each.values())
        shares = [share(of["inside"]) for of in each.values() if of["inside"][1]]
        inside = f"{float(fmean(shares)):.2f} over {len(shares)}" if shares else ""
        means = [f"{len(each)} of {len(questions)}, the mean", "", f"{documents:.1f}", "", inside]
        table([arm, "", "documents cited", "rubrics cited", "marks inside"], [*rows, means])
        if wide := [
            [key, *of["parts"], of["alone"]] for key, one in records.items() if "parts" in (of := one["score"])
        ]:
            told_of[arm] = {key: each[key] | {"parts": [*of], "alone": alone} for key, *of, alone in wide}
            table([arm, "parts confirmed", "of", "named alone"], wide)
        if went := [
            [key, *(one["moves"][way] for way in MOVES)] for key, one in records.items() if one["moves"] is not None
        ]:
            table([f"{arm}, over the map", *MOVES], went)
        table([arm, ""], [[key, value or "none"] for key, value in counted(records).items()])
        used(arm, [*records.values()])
    recorded(out, arms, [], labelled=told_of)


def main(what: str, *more: str) -> None:
    if what == "read":
        read(Path(*more))
    elif what == "begin":
        corpus, folder, out, *suite = more
        of = [EVALS / "suites" / name / "questions.json" for name in suite]
        begin(os.environ["IG_ADMIN_DATABASE_URL"], corpus, Path(folder), Path(out), *of)
    else:
        corpus, model, spend, at, arm, *chosen = more
        ask("agent-labelled", at, Run(at, corpus, model, Path(spend), Path(at), arm), chosen)


if __name__ == "__main__":
    main(*sys.argv[1:])
