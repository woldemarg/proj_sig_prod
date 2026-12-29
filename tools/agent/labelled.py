"""The agent over a corpus whose documents carry labels: where its answers look (docs/plans/agent-map-and-cases.md,
A5H.3). No sentence was planted there, so nothing tells whether an answer is right.

    IG_ADMIN_DATABASE_URL=<administrator> python labelled.py begin <corpus> <set> <out>
    <the environment of agent_gate.py> python labelled.py run <corpus> <model> <spend.csv> <out> <arm> [<question> …]
    python labelled.py read <out>

`<set>` is the folder of the lifelong set, which git ignores, with the texts of the suite's questions beside its
manifest (`places.py`). `begin` writes nothing there, since ingestion reads it and no service reads an answer. Into
`<out>` it writes the set's `documents.jsonl`; `truth.json`, the questions in the form that the gate's runner asks, each
with its rubrics, and the documents of each rubric; and `where.json`, the references that give each current document of
the corpus. An answer is measured by its marks: the documents of its question's rubrics that it cites, once each; how
many of the rubrics; and the share of its marks that lie in them. `read` keeps those in the run's record too.
"""

import json
import os
import shutil
import sys
from collections import defaultdict
from pathlib import Path
from statistics import fmean
from typing import Any

import places
import psycopg
from agent_gate import Records, Run, ask, counted, kept, recorded, said, table, tables, used
from planted import told
from ready import CURRENT, where
from score import Where, looked, share

Json = dict[str, Any]
LOOKED = ("documents", "rubrics", "inside")  # what an answer is measured by


def begin(url: str, corpus: str, folder: Path, out: Path) -> None:
    rubrics = defaultdict[str, list[str]](list)
    for one in json.loads((folder / "manifest.json").read_text("utf-8"))["documents"]:
        rubrics[one["topic"]].append(one["id"])
    questions = [
        {"id": one["id"], "family": "place", "language": one["language"], "question": text, "rubrics": one["rubrics"]}
        for one, text in places.suite(folder)
    ]
    with psycopg.connect(url) as conn:
        served = [*conn.execute(CURRENT, {"corpus": corpus})]
    found = where({"facts": {}, "papers": {paper: [paper] for paper, *_ in served}}, served)
    truth = {"names": {}, "facts": {}, "questions": questions, "papers": rubrics}
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy(folder / "documents.jsonl", out)
    for name, of in {"truth": truth, "where": {paper: sorted(refs) for paper, refs in found.items()}}.items():
        (out / f"{name}.json").write_text(json.dumps(of, ensure_ascii=False, indent=1), "utf-8", newline="\n")


def scored(out: Path) -> tuple[Records, dict[str, Records]]:
    """The questions, and the records of every arm that has any with where their answers look, in the gate's terms: no
    recall."""
    truth = told(out)
    gives: Where = {key: set(refs) for key, refs in json.loads((out / "where.json").read_text("utf-8")).items()}
    questions = {one["id"]: one for one in truth["questions"]}
    arms = {arm: records for arm, records in kept(out, questions).items() if records}
    for one in (one for records in arms.values() for one in records.values()):
        one["score"] = {"recall": None, "support": [0, 0]} | looked(one["asked"], truth["papers"], gives, said(one))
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
        table([arm, ""], [[key, value or "none"] for key, value in counted(records).items()])
        used(arm, [*records.values()])
    recorded(out, arms, [], labelled=told_of)


def main(what: str, *more: str) -> None:
    if what == "read":
        read(Path(*more))
    elif what == "begin":
        corpus, folder, out = more
        begin(os.environ["IG_ADMIN_DATABASE_URL"], corpus, Path(folder), Path(out))
    else:
        corpus, model, spend, at, arm, *chosen = more
        ask("agent-labelled", at, Run(at, corpus, model, Path(spend), Path(at), arm), chosen)


if __name__ == "__main__":
    main(*sys.argv[1:])
