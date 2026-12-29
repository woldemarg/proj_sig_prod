"""A synthetic corpus loaded into a deployment, and what it has to show before any model is asked (the plan, A5.14):

    IG_API_URL=<the proxy> IG_API_TOKEN=<an administrator's> python ready.py load <corpus> <set>
    IG_ADMIN_DATABASE_URL=<administrator> python ready.py check <corpus> <set> <run>

`<set>` is a committed corpus of the design by its name, or the directory that `planted.py` wrote. `load` creates the
corpus under the design's entity types and the deployment's profiles, but for the analytics one, which takes the
design's values: at the shipped ones the domains of so small a map are two to five, by the order in which its chunks
were filed; and a corpus with `places` a finer first level, by which its five largest communities hold as much of it as
those of the lifelong corpus do. It registers each document with its day and kind, seals them and waits until their map
is served.
`check` prints counts, no name of the corpus's, and exits 1 where one of these does not hold:

- the corpus's current documents are those that were written, and none of an earlier draw;
- the served map has at least the design's number of domains;
- every planted sentence stands whole in one current chunk, or in two that overlap;
- of the names in those sentences, the design's share are linked to an entity of that name in that chunk, in either
  script; names whose cases have more lemmas than one are counted by themselves and decide nothing;
- an answer made of the truth is scored 1 on every question, and an empty one 0.

It then writes `where.json` into `<run>`, the run's folder: the references that give each planted sentence in this
deployment, which the scorer reads.
"""

import json
import os
import sys
import time
from collections import defaultdict
from importlib.resources import files
from pathlib import Path
from typing import Any

import httpx
import psycopg
from ig_ingestion import loader
from planted import DESIGN, placed, stored, told
from score import folded, score, share, stated, truthful

sys.path.append(str(Path(__file__).resolve().parents[1] / "compose"))  # as pytest's `pythonpath` has it
import waves  # noqa: E402

Json = dict[str, Any]
Rows = list[tuple[Any, ...]]

CURRENT = """
SELECT d.external_id, d.document_id, c.chunk_id, c.char_start, c.char_end FROM ingestion_api.chunks_v1 c
JOIN ingestion_api.documents_v1 d USING (corpus_id, document_id)
WHERE corpus_id = %(corpus)s AND c.batch_seq IS NOT NULL AND c.retired_batch_seq IS NULL
"""
LINKED = """
SELECT DISTINCT x.chunk_id, e.canonical_form FROM graph_api.chunk_entities_v1 x
JOIN entity_api.entities_v1 e USING (corpus_id, entity_id) WHERE corpus_id = %(corpus)s
"""
DOMAINS = """
SELECT count(*) FROM analytics_api.communities_v1 c JOIN analytics_api.runs_v1 r USING (corpus_id, run_id)
WHERE corpus_id = %(corpus)s AND r.current AND c.status = 'active' AND c.level = 2
"""


def mapped(api: httpx.Client, corpus: str, values: Json) -> None:
    """Binds the corpus to the shipped analytics profile with the design's `values` in it."""
    [shipped] = json.loads(files("ig_analytics").joinpath("live.json").read_text("utf-8"))
    profile = {"kind": "analytics", "name": "agent-gate", "config": shipped["config"] | values}
    registered = api.post("/v1/profiles", json=profile).raise_for_status().json()["profile_id"]
    record = api.get(f"/v1/corpora/{corpus}").raise_for_status().json()
    profiles = record["profiles"] | {"analytics": registered}
    api.put(f"/v1/corpora/{corpus}", json={"title": record["title"], "profiles": profiles}).raise_for_status()


def load(api: httpx.Client, corpus: str, of: str | Path) -> None:
    types = {"entities": [{"label": label} for label in DESIGN["entity_types"]]}
    created = api.put(f"/v1/corpora/{corpus}", json={"title": corpus, "entity_types": types})
    if created.status_code != 409:  # there from an earlier run, which this one goes on with
        created.raise_for_status()
    mapped(api, corpus, DESIGN["analytics"] | (DESIGN["places"]["analytics"] if "papers" in told(of) else {}))
    loader.load(api, corpus, corpus, loader.jsonl(placed(of)[0]))
    while not waves.served(api, corpus):
        time.sleep(waves.POLL)


def where(truth: Json, current: Rows) -> dict[str, set[str]]:
    """The references that give each planted sentence: the chunks that hold it whole, and with one its document. Of a
    topic whose documents the truth knows, every chunk of theirs and they."""
    chunks = defaultdict[str, Rows](list)
    for external_id, *chunk in current:
        chunks[external_id].append(tuple(chunk))
    found = dict[str, set[str]]()
    for key, at in truth["facts"].items():
        holding = [one for one in chunks[at["document"]] if one[2] <= at["start"] and at["end"] <= one[3]]
        found[key] = {f"chunk:{chunk}" for _, chunk, *_ in holding} | {f"document:{one[0]}" for one in holding}
    for key, papers in truth.get("papers", {}).items():
        of = [one for paper in papers for one in chunks[paper]]
        found[key] = {f"chunk:{one[1]}" for one in of} | {f"document:{one[0]}" for one in of}
    return found


def linked(truth: Json, documents: list[Json], where: dict[str, set[str]], links: Rows) -> dict[str, list[int]]:
    """Of the names that the planted sentences hold, how many are linked in their chunk, and how many there are: those
    in the Latin script, those in Cyrillic, and `apart` those of the latter whose cases have more lemmas than one."""
    names = [one for one in truth["names"].values() if one["label"] in DESIGN["entity_types"]]
    texts, forms = {one["external_id"]: one["text"] for one in documents}, defaultdict[str, list[str]](list)
    for chunk, form in links:
        forms[f"chunk:{chunk}"].append(folded(form))
    found: dict[str, list[int]] = {"latin": [0, 0], "cyrillic": [0, 0], "apart": [0, 0]}
    for key, at in truth["facts"].items():
        said = folded(texts[at["document"]][at["start"] : at["end"]])
        near = [form for ref in where[key] for form in forms.get(ref, [])]
        for name in (one for one in names if stated(one, said)):
            written = "latin" if folded(name["form"]) in said else "apart" if "apart" in name else "cyrillic"
            found[written][0] += any(stated(name, form) for form in near)
            found[written][1] += 1
    return found


def scored(truth: Json, where: dict[str, set[str]]) -> list[str]:
    """The questions on which the scorer does not tell an answer made of the truth from an empty one."""
    wrong = []
    for one in truth["questions"]:
        full, none = (
            score(one, truth["names"], where, answer)
            for answer in (truthful(one, truth["names"], where), {"text": "", "inclusions": []})
        )
        if one["family"] == "comparison":
            held = full["cited"] and full["told"] == (one["by"] in ("dated", "state")) and not none["cited"]
        else:
            held = share(full["recall"]) == 1 and share(none["recall"]) == 0
        if not held or full["support"][0] != full["support"][1]:
            wrong.append(one["id"])
    return wrong


def check(url: str, corpus: str, of: str | Path, run: Path) -> bool:
    documents, truth = stored(of)
    with psycopg.connect(url) as conn:
        current, links, [(domains,)] = (
            conn.execute(query, {"corpus": corpus}).fetchall() for query in (CURRENT, LINKED, DOMAINS)
        )
    given, least = where(truth, current), DESIGN["checks"]
    whole = sum(bool(given[fact]) for fact in truth["facts"])
    same = {one[0] for one in current} == {one["external_id"] for one in documents}
    names = {written: pair for written, pair in linked(truth, documents, given, links).items() if pair[1]}
    wrong = scored(truth, given)
    print(f"{len(documents)} documents, {'all' if same else 'NOT those'} of the corpus's; {domains} domains")
    print(f"{whole} of {len(truth['facts'])} planted sentences in a chunk")
    for written, (held, every) in names.items():
        print(f"{held} of {every} names linked, {held / every:.3f}: {written}")
    print(f"{len(truth['questions'])} questions, the scorer wrong on {wrong or 'none'}")
    formed = domains >= least["domains"] and all(
        held / every >= least["linked"] for written, (held, every) in names.items() if written != "apart"
    )
    kept = {key: sorted(refs) for key, refs in given.items()}
    run.mkdir(parents=True, exist_ok=True)
    (run / "where.json").write_text(json.dumps(kept, indent=1), encoding="utf-8")
    return same and formed and whole == len(truth["facts"]) and not wrong


def main(what: str, corpus: str, of: str, *run: str) -> int:
    if what == "check":
        [out] = run
        return 0 if check(os.environ["IG_ADMIN_DATABASE_URL"], corpus, of, Path(out)) else 1
    headers = {"Authorization": f"Bearer {os.environ['IG_API_TOKEN']}"}
    with httpx.Client(base_url=os.environ["IG_API_URL"], headers=headers, timeout=60) as api:
        load(api, corpus, of)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
