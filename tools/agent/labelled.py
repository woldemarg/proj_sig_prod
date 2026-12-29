"""The agent over a corpus whose documents carry labels: where its answers look (docs/plans/agent-map-and-cases.md,
A5H.3). No sentence was planted there, so nothing tells whether an answer is right.

    IG_ADMIN_DATABASE_URL=<administrator> python labelled.py begin <corpus> <set> <out>
    <the environment of agent_gate.py> python labelled.py run <set> <corpus> <model> <spend.csv> <out> <arm> \\
        [<question> …]
    python labelled.py read <set> <out>

`<set>` is the folder of the lifelong set, which git ignores, with the texts of the suite's questions beside its
manifest (`places.py`). `begin` writes there `truth.json`, the questions in the form that the gate's runner asks, each
with its rubrics, and the documents of each rubric; and into `<out>` `where.json`, the references that give each current
document of the corpus. An answer is measured by its marks: the documents of its question's rubrics that it cites, once
each; how many of the rubrics; and the share of its marks that lie in them.
"""

import json
import os
import sys
from collections import defaultdict
from pathlib import Path
from statistics import fmean
from typing import Any

import places
import psycopg
from agent_gate import Records, counted, kept, said, table, tables, used
from planted import told
from ready import CURRENT
from score import Where, looked, share

Json = dict[str, Any]


def begin(url: str, corpus: str, folder: Path, out: Path) -> None:
    rubrics = defaultdict[str, list[str]](list)
    for one in json.loads((folder / "manifest.json").read_text("utf-8"))["documents"]:
        rubrics[one["topic"]].append(one["id"])
    questions = [
        {"id": one["id"], "family": "place", "language": one["language"], "question": text, "rubrics": one["rubrics"]}
        for one, text in places.suite(folder)
    ]
    truth = {"names": {}, "facts": {}, "questions": questions, "papers": rubrics}
    (folder / "truth.json").write_text(json.dumps(truth, ensure_ascii=False, indent=1), "utf-8", newline="\n")
    where = defaultdict[str, list[str]](list)
    with psycopg.connect(url) as conn:
        for paper, document, chunk, *_ in conn.execute(CURRENT, {"corpus": corpus}):
            where[paper] += [f"chunk:{chunk}"] if where[paper] else [f"document:{document}", f"chunk:{chunk}"]
    out.mkdir(parents=True, exist_ok=True)
    (out / "where.json").write_text(json.dumps(where, indent=1), "utf-8", newline="\n")


def scored(folder: Path, out: Path) -> tuple[Records, dict[str, Records]]:
    """The questions, and the records of every arm that has any with where their answers look, in the gate's terms: no
    recall."""
    truth = told(folder)
    where: Where = {key: set(refs) for key, refs in json.loads((out / "where.json").read_text("utf-8")).items()}
    questions = {one["id"]: one for one in truth["questions"]}
    arms = {arm: records for arm, records in kept(out, questions).items() if records}
    for one in (one for records in arms.values() for one in records.values()):
        one["score"] = {"recall": None, "support": [0, 0]} | looked(one["asked"], truth["papers"], where, said(one))
    return questions, arms


def read(folder: Path, out: Path) -> None:
    questions, arms = scored(folder, out)
    tables({arm: [*records.values()] for arm, records in arms.items()})
    for arm, records in arms.items():
        rows = [
            [
                key,
                one["asked"]["language"],
                one["score"]["documents"],
                *("{}/{}".format(*one["score"][of]) for of in ("rubrics", "inside")),
            ]
            for key, one in records.items()
        ]
        inside = [share(one["score"]["inside"]) for one in records.values()]
        documents = fmean(one["score"]["documents"] for one in records.values())
        means = [f"{len(records)} of {len(questions)}, the mean", "", documents, "", f"{float(fmean(inside)):.2f}"]
        table([arm, "", "documents cited", "rubrics cited", "marks inside"], [*rows, means])
        table([arm, ""], [[key, value or "none"] for key, value in counted(records).items()])
        used(arm, [*records.values()])


def main(what: str, *more: str) -> None:
    if what == "read":
        read(*map(Path, more))
    else:
        corpus, folder, out = more
        begin(os.environ["IG_ADMIN_DATABASE_URL"], corpus, Path(folder), Path(out))


if __name__ == "__main__":
    main(*sys.argv[1:])
