"""`GET /map` (07 §6.1; plan WP9.4, decision 17; PL-81) on `navigationtest.corpus`: a level of the served layout with
its sizes, terms, titles, entity counts, documents and `BRIDGES`; a parent's children; a window and a limit; what the
request may not name; a corpus without a served run; the validator; the statements' plans."""

import math
import uuid
from typing import Any

from ig_navigation import served
from ingestiontest import READER, add
from navigationtest import SUMMARY, C, built, client, continued, corpus, edge, planned, pruned, ref, refs
from pgtest import connect, needs_database, rows
from psycopg.types.json import Jsonb

pytestmark = needs_database
LAYOUT = "SELECT node_ref, level, parent_ref, x, y, r FROM navigation.layout_nodes WHERE run_id = %s"
TERMS = """
INSERT INTO description.passports (corpus_id, node_ref, top_terms, top_entities, medoid_chunks, member_count,
    members_sketch, basis, passport_profile, updated_at, entity_profile)
VALUES ('c', %s, '[{"term": "b", "weight": 2.0}, {"term": "a", "weight": 1.0}]', '[]', %s, 1, '{}',
    '{"epoch": 1}', 'passport:x', now(), %s)
"""
Circles = list[tuple[str, int, str | None, float, float, float]]


def mapped(c: Any, **params: Any) -> dict[str, Any]:
    answer = c.get(f"{C}/map", params=params, headers=READER)
    assert answer.status_code == 200, answer.text
    return answer.json()  # type: ignore[no-any-return]


def profile(capped: bool = False, /, **names: list[str]) -> Jsonb:
    """An entity profile of a type a keyword, in their order, each with its leading names."""
    top = {of: [{"entity_id": 1, "form": n, "chunks": 1, "of_item": 1.0} for n in held] for of, held in names.items()}
    labels = [
        {"label": of, "entities": (n := len(t)), "chunks": 3 * n, "density": n / 4, "top": t} for of, t in top.items()
    ]
    return Jsonb({"entities": sum(map(len, top.values())), "capped": capped, "labels": labels})


def meeting(
    circles: Circles, level: int, window: tuple[float, ...] = (-1, -1, 1, 1), parent: str | None = None
) -> list[str]:
    """The circles of `level` (and of `parent`) that meet the window, largest first, then by reference: the map's
    nodes, computed naively."""
    x0, y0, x1, y1 = window
    kept = [
        (-r, node)
        for node, at, above, x, y, r in circles
        if at == level and parent in (None, above) and math.hypot(max(x0 - x, 0, x - x1), max(y0 - y, 0, y - y1)) <= r
    ]
    return [node for _, node in sorted(kept)]


def test_a_level_of_the_served_layout_gives_its_circles_sizes_terms_titles_and_bridges(url: str) -> None:
    m = corpus(url)
    t1, t2, m1, m2, m3 = (ref("community", getattr(m, name)) for name in ("t1", "t2", "m1", "m2", "m3"))
    k1, k2, k3, k5 = (ref("concept", getattr(m, name)) for name in ("k1", "k2", "k3", "k5"))
    with connect(url, "ingestion") as conn:
        others = [add(conn, name, [0])[0] for name in ("y", "x")]
        conn.execute("UPDATE ingestion.documents SET title = 'about ' || external_id")
    medoids = Jsonb([{"chunk_id": c, "cosine": 0.5} for c in (m.b0, m.a1, m.a0, m.b1, *others)])
    with connect(url) as admin:
        whole = "UPDATE description.passports SET entity_profile = %s WHERE node_ref = %s"
        admin.execute(whole, (profile(True, a=["p"]), k1))
        admin.execute(TERMS, (t1, medoids, profile(True, zone=["p", "q", "r", "s"], a=["t", "u"], bb=["v"], c=["w"])))
        admin.execute(TERMS, (t2, Jsonb([]), profile()))
    circles = [row for row in rows(url, LAYOUT, m.r1) if row[0] != ref("concept", m.gone)]
    with client(url) as c:
        top = mapped(c)  # the top level by default
        assert refs(top) == meeting(circles, 2) and set(refs(top)) == {t1, t2}
        nodes = {node["node_ref"]: node for node in top["nodes"]}
        assert nodes[t1] == {
            "node_ref": t1,
            "level": 2,
            **dict(zip("xyr", next(row[3:] for row in circles if row[0] == t1), strict=True)),
            "size": 6,  # its concepts' member counts
            "title": None,
            "lead": None,
            "top_terms": ["b", "a"],  # the passport's order
            "summary_state": "absent",
            "entity_counts": {  # every type; names for the three that lead, three each
                "zone": {"entities": 4, "density": 1.0, "top": ["p", "q", "r"]},
                "a": {"entities": 2, "density": 0.5, "top": ["t", "u"]},
                "bb": {"entities": 1, "density": 0.25, "top": ["v"]},
                "c": {"entities": 1, "density": 0.25, "top": []},
            },
            "entity_counts_partial": True,
            "documents": ["about b", "about a", "about y"],  # its representative chunks', in their order, each once
        }
        shown = ("entity_counts", "entity_counts_partial", "documents")
        assert [nodes[t2][k] for k in shown] == [{}, False, []]  # a profile of no entity
        assert top["edges"] == [edge("BRIDGES", t1, t2, 0.1)] and top["truncated"] is False
        assert top["basis"] == {"epoch": 3, "run_id": m.r1}

        middle = mapped(c, level=1)
        assert refs(middle) == meeting(circles, 1) and len(refs(middle)) == 3
        nodes = {node["node_ref"]: node for node in middle["nodes"]}
        assert [nodes[m1][k] for k in ("size", "title", "top_terms", "summary_state")] == [4, "A title", ["t"], "fresh"]
        assert nodes[m1]["lead"] is None  # a summary without sources: an earlier version's, which opens with no lead
        with connect(url) as admin:
            described = "UPDATE description.summaries SET text = %s, sources = '[]' WHERE node_ref = %s"
            admin.execute(described, ("What it is.\nIn two lines.\n\nWhat joins it [1].\n\nThe rest.", m1))
        leads = {node["node_ref"]: node["lead"] for node in mapped(c, level=1)["nodes"]}
        assert leads == {m1: "What it is.\nIn two lines.", m2: None, m3: None}
        assert [nodes[m3][k] for k in ("size", "title", "top_terms", "summary_state")] == [0, None, [], "absent"]
        for node in (m1, m3):  # a passport without an entity profile, and none
            assert [nodes[node][k] for k in shown] == [None, False, []]
        assert middle["edges"] == [edge("BRIDGES", m1, m2, 0.3), edge("BRIDGES", m2, m3, 0.2)]

        children = mapped(c, parent=t1)  # the level follows from the parent
        assert refs(children) == meeting(circles, 1, parent=t1) and set(refs(children)) == {m1, m2}
        assert children["edges"] == [edge("BRIDGES", m1, m2, 0.3)]  # m3 is not returned
        assert mapped(c, parent=t1, level=1) == children

        concepts = mapped(c, level=0)  # without `gone`, which the active growth run no longer holds
        assert refs(concepts) == meeting(circles, 0) and set(refs(concepts)) == {k1, k2, k3, k5}
        nodes = {node["node_ref"]: node for node in concepts["nodes"]}
        assert [nodes[k1][k] for k in ("level", "size", "top_terms", "summary_state")] == [0, 3, ["t"], "absent"]
        counted = {"a": {"entities": 1, "density": 0.25, "top": ["p"]}}  # a topic's types are counted whole, cut or not
        assert [nodes[k1][k] for k in shown[:2]] == [counted, False]
        assert concepts["edges"] == [edge("BRIDGES", k1, k2, 0.6), edge("BRIDGES", k2, k3, 0.3)]
        assert refs(mapped(c, parent=m2)) == [k3]
        assert mapped(c, level=3)["nodes"] == []

        with connect(url) as admin:  # equal circles go by reference
            admin.execute(
                "UPDATE navigation.layout_nodes SET r = (SELECT r FROM navigation.layout_nodes WHERE node_ref = %s)"
                " WHERE node_ref = %s",
                (k3, k2),
            )
        circles = [row for row in rows(url, LAYOUT, m.r1) if row[0] != ref("concept", m.gone)]
        assert refs(mapped(c, level=0)) == meeting(circles, 0)


def test_a_window_gives_the_circles_that_meet_it_largest_first_within_the_limit(url: str) -> None:
    m = corpus(url)
    circles = [row for row in rows(url, LAYOUT, m.r1) if row[0] != ref("concept", m.gone)]
    everything = meeting(circles, 0)
    [(x, y, r)] = [row[3:] for row in circles if row[0] == ref("concept", m.k1)]
    windows = [
        (x + r / 2, y - r / 100, x + 3 * r, y + r / 100),  # k1's circle reaches it, its centre does not
        (x + 1.01 * r, y - r / 100, x + 1.02 * r, y + r / 100),  # just past k1's circle
        (x, y, x, y),  # its centre alone
        (-1, 1e-200, 1, 1),  # a gap whose square underflows, beside every circle at y = 0
        (-1.7e308, -1, 1.7e308, 1),  # bounds whose distances overflow, brought within the layout's frame
    ]
    with client(url) as c:
        for window in windows:
            answer = mapped(c, level=0, bbox=",".join(map(repr, window)))
            assert refs(answer) == meeting(circles, 0, window) and answer["truncated"] is False, window
        assert ref("concept", m.k1) in meeting(circles, 0, windows[0])
        assert ref("concept", m.k1) not in meeting(circles, 0, windows[1])
        assert mapped(c, level=0, bbox="1.7e308,1.7e308,1.7e308,1.7e308")["nodes"] == []  # past every circle
        whole = {(e["source"], e["target"]) for e in mapped(c, level=0)["edges"]}

        cut = mapped(c, level=0, limit=2)
        assert refs(cut) == everything[:2] and cut["truncated"] is True
        assert all({e["source"], e["target"]} <= set(refs(cut)) for e in cut["edges"])  # the returned nodes only
        assert {(e["source"], e["target"]) for e in cut["edges"]} == {
            pair for pair in whole if set(pair) <= set(refs(cut))
        }
        exact = mapped(c, level=0, limit=len(everything))
        assert refs(exact) == everything and exact["truncated"] is False
    with client(url, max_nodes=2) as c:  # a larger limit is taken as the maximum
        assert refs(bounded := mapped(c, level=0, limit=10)) == everything[:2] and bounded["truncated"] is True
    with client(url, max_edges=1) as c:
        answer = mapped(c, level=0)
        assert refs(answer) == everything and answer["truncated"] is True
        assert answer["edges"] == [edge("BRIDGES", ref("concept", m.k1), ref("concept", m.k2), 0.6)]


def test_a_request_names_a_community_as_parent_a_level_that_agrees_with_it_and_a_window(url: str) -> None:
    m = corpus(url)
    t1, m1 = ref("community", m.t1), ref("community", m.m1)
    refused = [
        {"parent": t1, "level": 0},  # t1's children are of level 1
        {"parent": t1, "level": 2},
        {"parent": m1, "level": 1},
        {"parent": ref("concept", m.k1)},  # not a community
        {"parent": ref("chunk", m.a0)},
        {"parent": "community:0"},
        {"level": -1},
        {"bbox": "0,0,1"},
        {"bbox": "0,0,1,1,1"},
        {"bbox": "a,0,1,1"},
        {"bbox": "nan,0,1,1"},
        {"bbox": "0,0,inf,1"},
        {"bbox": "1,0,0,1"},  # x0 > x1
        {"bbox": "0,1,1,0"},
    ]
    with client(url) as c:
        for params in refused:
            answer = c.get(f"{C}/map", params=params, headers=READER)
            assert (answer.status_code, answer.json()["error"]["code"]) == (400, "invalid_request"), params
        for parent in (ref("community", 10**12), "community:" + "9" * 30):
            answer = c.get(f"{C}/map", params={"parent": parent}, headers=READER)
            assert (answer.status_code, answer.json()["error"]["code"]) == (404, "not_found"), parent
        tag = c.get(f"{C}/map", headers=READER).headers["ETag"]
        unchanged = READER | {"If-None-Match": tag}
        for params in ({"bbox": "1,0,0,1"}, {"parent": ref("concept", m.k1)}):  # refused before the validator
            assert c.get(f"{C}/map", params=params, headers=unchanged).status_code == 400
        assert c.get(f"{C}/map", headers=unchanged).status_code == 304


def test_without_a_served_run_the_map_is_empty(url: str) -> None:
    m = corpus(url, serve=False)
    empty = {"nodes": [], "edges": [], "truncated": False, "basis": {"epoch": 3, "run_id": None}}
    with client(url) as c:
        assert mapped(c) == empty and mapped(c, level=0) == empty
        assert c.get(f"{C}/map", params={"parent": ref("community", m.t1)}, headers=READER).status_code == 404
        assert built(url, m.packed, m.r1, 1)[0] == "succeeded"
        assert len(mapped(c)["nodes"]) == 2
        pruned(url, m.r1)  # a served run that analytics has pruned is none
        assert mapped(c) == empty


def test_the_same_request_answers_the_same_and_a_summary_or_a_new_layout_changes_the_validator(url: str) -> None:
    m = corpus(url)
    t1 = ref("community", m.t1)
    with client(url) as c:
        first, again = (c.get(f"{C}/map", headers=READER) for _ in range(2))
        assert first.json() == again.json() and first.headers["ETag"] == again.headers["ETag"]
        tag = first.headers["ETag"]
        assert c.get(f"{C}/map", headers=READER | {"If-None-Match": tag}).status_code == 304

        with connect(url) as admin:
            admin.execute(SUMMARY, (t1, m.summary))
        titled = c.get(f"{C}/map", headers=READER | {"If-None-Match": tag})
        assert titled.status_code == 200 and titled.headers["ETag"] != tag
        [node] = [node for node in titled.json()["nodes"] if node["node_ref"] == t1]
        assert (node["title"], node["summary_state"]) == ("A title", "fresh")

        r2 = continued(url, m.r1, 2)
        before = c.get(f"{C}/map", headers=READER)
        assert before.json() == titled.json()  # r2 is kept, not served: the map is r1's
        assert built(url, m.packed, r2, 2)[0] == "succeeded"
        after = c.get(f"{C}/map", headers=READER | {"If-None-Match": before.headers["ETag"]})
        assert after.status_code == 200 and after.json()["basis"]["run_id"] == r2
        assert refs(after.json()) == refs(before.json())  # the communities continued
        assert after.json()["edges"] == []  # r2's: `continued` copies no edges


def test_the_map_statements_read_the_layout_through_its_indexes(url: str) -> None:
    m = corpus(url)
    named = {"corpus": "c", "run": uuid.UUID(m.r1), "layout": m.packed, "parent": None, "limit": 10}
    named |= {"x0": -1.0, "y0": -1.0, "x1": 1.0, "y1": 1.0}
    communities, concepts = [m.m1, m.m2, m.m3], [m.k1, m.k2, m.k3]
    statements = [
        ("LEVEL", served.LEVEL, named | {"parent": ref("community", m.t1)}),
        ("MAP top", served.MAP, named | {"level": 2}),
        ("MAP children", served.MAP, named | {"level": 0, "parent": ref("community", m.m2)}),
        ("MAP_EDGES concepts", served.MAP_EDGES, named | {"level": 0, "ids": concepts}),
        ("MAP_EDGES communities", served.MAP_EDGES, named | {"level": 1, "ids": communities}),
    ]
    plans = dict(zip([name for name, *_ in statements], planned(url, statements), strict=True))
    for name in ("MAP top", "MAP children"):
        assert " layout_nodes_by_level " in plans[name]  # 0034's
        # a representative chunk's document is read by the chunk: its id is a condition of the scan, not of a join above
        assert "(chunk_id = ((m.chunk " in plans[name], plans[name]
