"""A corpus's passports against counts made from the contract views alone: rules 2, 3, 9 and 10 of the A1 gate
(`docs/reports/node-descriptions.md`), read again on any quiet corpus; it writes nothing.

    IG_ADMIN_DATABASE_URL=<administrator> python passports.py <corpus>

Prints counts, no name of the corpus's; exits 1 when a rule does not hold. The gate's other rules compare with a state
saved before the campaign, so they are not read here.
"""

import json
import os
import sys
from collections import Counter, defaultdict
from typing import Any

import psycopg

# The chunks a concept holds at the newest epoch, and each entity they mention with how many of them do.
HELD = """
WITH newest AS (
    SELECT through_batch_seq AS batch FROM graph_api.epochs_v1 WHERE corpus_id = %(corpus)s
    ORDER BY epoch DESC LIMIT 1
), held AS (
    SELECT m.concept_id, m.chunk_id FROM newest, graph_api.chunk_concepts_v1 m
    JOIN ingestion_api.chunks_v1 c USING (corpus_id, chunk_id)
    WHERE m.corpus_id = %(corpus)s AND m.assigned_batch_seq <= batch
        AND (c.retired_batch_seq IS NULL OR c.retired_batch_seq > batch)
)
"""
SIZES = HELD + "SELECT concept_id, count(*) FROM held GROUP BY 1"
MENTIONED = f"""{HELD}
SELECT h.concept_id, x.entity_id, e.label, e.canonical_form, count(*) FROM held h
JOIN graph_api.chunk_entities_v1 x ON x.corpus_id = %(corpus)s AND x.chunk_id = h.chunk_id AND x.link_type = 'mention'
JOIN entity_api.entities_v1 e USING (entity_id) GROUP BY 1, 2, 3, 4
"""
DEGREES = """
SELECT x.entity_id, count(*) FROM graph_api.chunk_entities_v1 x
JOIN ingestion_api.chunks_v1 c USING (corpus_id, chunk_id)
WHERE x.corpus_id = %(corpus)s AND x.link_type = 'mention' AND c.retired_batch_seq IS NULL GROUP BY 1
"""
CONCEPTS = "SELECT concept_id FROM graph_api.concepts_v1 WHERE corpus_id = %(corpus)s AND status = 'active'"
COMMUNITIES = """
SELECT c.community_id, c.parent_id FROM analytics_api.communities_v1 c
JOIN analytics_api.runs_v1 r USING (corpus_id, run_id)
WHERE c.corpus_id = %(corpus)s AND r.current AND c.status = 'active'
"""
MEMBERS = """
SELECT m.community_id, m.concept_id FROM analytics_api.community_members_v1 m
JOIN analytics_api.runs_v1 r USING (corpus_id, run_id) WHERE m.corpus_id = %(corpus)s AND r.current
"""
PASSPORTS = """
SELECT p.node_ref, p.passport_profile = b.profile_id, p.entity_profile FROM description_api.passports_v1 p
JOIN pipeline_api.corpus_profiles_v1 b ON b.corpus_id = p.corpus_id AND b.kind = 'passport'
WHERE p.corpus_id = %(corpus)s
"""
LIMITS = """
SELECT p.config->'entities' FROM pipeline_api.profiles_v1 p JOIN pipeline_api.corpus_profiles_v1 b USING (profile_id)
WHERE b.corpus_id = %(corpus)s AND b.kind = 'passport'
"""


def read(url: str, corpus: str) -> dict[str, int]:
    """The nodes read, and of each rule how many break it."""
    named = {"corpus": corpus}
    with psycopg.connect(url) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        [(limits,)] = conn.execute(LIMITS, named).fetchall()
        sizes: dict[int, int] = dict(conn.execute(SIZES, named).fetchall())
        degrees: dict[int, int] = dict(conn.execute(DEGREES, named).fetchall())
        mentioned: dict[int, list[Any]] = defaultdict(list)
        for concept, *entity in conn.execute(MENTIONED, named):
            mentioned[concept].append(entity)
        concepts = [concept for (concept,) in conn.execute(CONCEPTS, named)]
        parents: dict[int, int | None] = dict(conn.execute(COMMUNITIES, named).fetchall())
        members: dict[int, set[int]] = defaultdict(set)
        for community, concept in conn.execute(MEMBERS, named):  # the view lists it under its level-1 community alone
            members[community].add(concept)
        passports = {node: (bound, profile) for node, bound, profile in conn.execute(PASSPORTS, named)}
    for community, parent in parents.items():
        if parent is not None:
            members[parent] |= members[community]

    def profile_of(concept: int) -> dict[str, Any]:
        """The concept's entity profile (06 §5), counted here."""
        held, kinds = mentioned[concept], defaultdict(list)
        for entity, label, form, chunks in held:
            of_item = chunks / max(chunks, degrees.get(entity, 0))
            kinds[label].append({"entity_id": entity, "form": form, "chunks": chunks, "of_item": of_item})
        labels = []
        for label, own in sorted(kinds.items(), key=lambda kind: (-len(kind[1]), kind[0])):
            total = sum(e["chunks"] for e in own)
            top = sorted(own, key=lambda e: (-e["chunks"] * e["of_item"], e["entity_id"]))[: limits["per_label"]]
            labels.append({"label": label, "entities": len(own), "chunks": total})
            labels[-1] |= {"density": total / sizes[concept], "top": top}
        return {"entities": len(held), "capped": len(held) > limits["kept_per_node"], "labels": labels}

    def types_of(community: int) -> dict[str, int]:
        """The distinct entities by type of the community's member concepts."""
        return Counter(dict((e, label) for c in members[community] for e, label, *_ in mentioned[c]).values())

    live = {f"concept:{c}" for c in concepts} | {f"community:{c}" for c in parents}
    none = (False, None)
    profiles = {node: passports.get(node, none)[1] or {"labels": []} for node in live}
    capped = {c for c in parents if profiles[f"community:{c}"].get("capped")}
    return {
        "concepts": len(concepts),
        "communities": len(parents),
        "without_a_passport_of_the_bound_profile": sum(not passports.get(node, none)[0] for node in live),
        "of_no_live_node": len(passports.keys() - live),
        "concepts_differing": sum(profiles[f"concept:{c}"] != profile_of(c) for c in concepts),
        "communities_differing": sum(
            {t["label"]: t["entities"] for t in profiles[f"community:{c}"]["labels"]} != types_of(c)
            for c in parents.keys() - capped
        ),
        "communities_capped": len(capped),
        "most_entities_of_a_concept": max(map(len, mentioned.values()), default=0),
    }


def main() -> int:
    if len(sys.argv) != 2 or not (url := os.environ.get("IG_ADMIN_DATABASE_URL")):
        print(__doc__, file=sys.stderr)
        return 2
    found = read(url, sys.argv[1])
    print(json.dumps(found, indent=1))
    rules = (
        "without_a_passport_of_the_bound_profile",
        "of_no_live_node",
        "concepts_differing",
        "communities_differing",
    )
    return int(any(found[rule] for rule in rules))


if __name__ == "__main__":
    sys.exit(main())
