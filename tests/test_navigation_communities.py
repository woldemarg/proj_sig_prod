"""The navigation API's reads of the served run (07 §6.1, §7.1, §7.4; plan WP9.3, decisions 15, 17 and 18; PL-80). On
the small graph of `navigationtest.written`, with runs planted as analytics writes them and laid out by a navigation
worker: every statement of the served run with its plan; a community's and a concept's details, with their parent,
position, passport and summary; a merged or split community's successors, and a community outside the served run read
as one row; children by pages; `PART_OF` and `BRIDGES`; what changes the validator; the map's state; the health report;
one snapshot per request."""

import json
import uuid
from typing import Any

import pytest
from agenttest import valid
from ig_navigation import api, expand, nodes, served
from ingestiontest import OPERATOR, READER
from navigationtest import (
    PASSPORT,
    C,
    built,
    chunk_node,
    client,
    continued,
    corpus,
    edge,
    planned,
    planted,
    pruned,
    ref,
    refs,
)
from pgtest import connect, needs_database, rows

pytestmark = needs_database
INDEXES = [  # migration 0033's
    "run_communities_by_community",
    "run_communities_by_parent",
    "community_members_by_community",
    "supergraph_edges_by_hi",
    "community_edges_by_hi",
    "lineage_by_from",
]
POSITION = "SELECT level, x, y, r FROM navigation.layout_nodes WHERE run_id = %s AND node_ref = %s"


def details(c: Any, node: str) -> dict[str, Any]:
    answer = c.get(f"{C}/nodes/{node}", headers=READER)
    assert answer.status_code == 200, answer.text
    return answer.json()  # type: ignore[no-any-return]


def test_every_statement_of_the_served_run_reads_its_contracts_through_their_indexes(url: str) -> None:
    m = corpus(url)
    run = uuid.UUID(m.r1)
    named = {"corpus": "c", "run": run, "layout": m.packed, "ref": ref("community", m.m1), "chunks": [m.a0]}
    named |= {"concepts": [m.k1], "entities": [m.ada], "communities": [m.m1, m.t1], "limit": 10, "offset": 0}
    named |= {"types": ["community", "concept"], "ids": [m.m1, m.k2], "relations": list(expand.RELATIONS)}
    named |= {"links": ["mention", "name"], "all": False, "fanout": 10, "hops": 2, "rows": expand.ROWS}
    statements = [(name, getattr(expand, name), named) for name in ("BASIS", "NODES", "WALK", "STATUS")]
    statements += [("DETAIL", served.DETAIL, named), ("HEALTH", served.HEALTH, named)]
    statements += [
        (f"CHILDREN {kind}", served.CHILDREN, named | {"type": kind, "id": number})
        for kind, number in (("community", m.t1), ("community", m.m1), ("concept", m.k1), ("entity", m.bo))
    ]
    plans = planned(url, statements)
    unused = [index for index in INDEXES if not any(f" {index} " in plan for plan in plans)]
    assert not unused, unused  # each index of migration 0033 serves a statement


def test_a_community_and_a_concept_answer_from_the_served_run_with_their_position_passport_and_summary(
    url: str,
) -> None:
    m = corpus(url)
    community, top, k1 = ref("community", m.m1), ref("community", m.t1), ref("concept", m.k1)
    with client(url) as c:
        answer = details(c, community)
        assert {k: answer[k] for k in ("type", "status", "label", "size", "redirect", "parent", "counts", "basis")} == {
            "type": "community",
            "status": "active",
            "label": "A title",
            "size": 4,  # its concepts' member counts, 3 and 1
            "redirect": None,
            "parent": top,
            "counts": {"level": 1, "concepts": 2, "memberships": 4, "run_id": m.r1},
            "basis": {"epoch": 3, "run_id": m.r1},
        }
        [(level, x, y, r)] = rows(url, POSITION, m.r1, community)
        assert answer["position"] == {"level": level, "x": x, "y": y, "r": r} and level == 1
        assert (
            answer["passport"]["top_terms"] == [{"term": "t", "weight": 1.0}] and "node_ref" not in answer["passport"]
        )
        summary = {k: answer["summary"][k] for k in ("state", "title", "text", "links", "summary_profile")}
        assert summary == {
            "state": "fresh",
            "title": "A title",
            "text": "A text.",
            "links": [],
            "summary_profile": m.summary,
        }
        assert [details(c, top)[k] for k in ("parent", "size", "summary")] == [None, 6, None]
        assert details(c, top)["position"]["level"] == 2
        concept = details(c, k1)
        assert (concept["parent"], concept["position"]["level"], concept["summary"]) == (community, 0, None)
        assert concept["passport"]["passport_profile"] == "passport:x"
        merged = details(c, ref("concept", m.k4))  # in no community: no parent, and the layout does not hold it
        assert [merged[k] for k in ("redirect", "parent", "position", "passport")] == [[k1], None, None, None]
        chunk = details(c, ref("chunk", m.a0))
        assert [chunk[k] for k in ("parent", "position", "passport", "summary")] == [None, None, None, None]


def test_a_topic_is_called_by_its_title_else_by_its_three_leading_terms(url: str) -> None:
    m = corpus(url)
    k1, k2, m1, m2, t1 = (
        ref(*of)
        for of in (("concept", m.k1), ("concept", m.k2), ("community", m.m1), ("community", m.m2), ("community", m.t1))
    )
    with connect(url) as admin:
        terms = json.dumps([{"term": term, "weight": 1.0} for term in ("d", "b", "c", "a")])
        admin.execute("UPDATE description.passports SET top_terms = %s", (terms,))  # of k1 and m1, which has a title
    with client(url) as c:

        def called(path: str, **params: Any) -> dict[str, Any]:
            answer = c.get(f"{C}/{path}", params=params, headers=READER)
            assert answer.status_code == 200, answer.text
            return {node["node_ref"]: node["label"] for node in answer.json().get("nodes") or answer.json()["items"]}

        assert called(f"nodes/{m1}/neighbors", relation="PART_OF") == {t1: None, k1: "d, b, c", k2: None}
        assert called(f"nodes/{m2}/neighbors", relation="BRIDGES")[m1] == "A title"
        assert called(f"nodes/{t1}/children") == {m1: "A title", m2: None}
        assert called(f"nodes/{m1}/children") == {k1: "d, b, c", k2: None}
        with connect(url) as admin:  # a passport of no term names nothing
            admin.execute("UPDATE description.passports SET top_terms = '[]'")
        assert details(c, k1)["label"] is None


def test_a_community_outside_the_served_run_answers_once_with_its_status_and_its_successors(url: str) -> None:
    m = corpus(url)
    r2 = continued(url, m.r1, 2)
    r3, new = planted(url, 3, {"u1": {"n1": [m.k1], "n2": [m.k2]}, "u2": {"n3": [m.k3, m.k5]}})
    events = [(1, "split", [m.m1], [new["n2"], new["n1"]]), (1, "merge", [m.m2, m.m3], [new["n3"]])]
    events += [(2, "death", [m.t1], []), (2, "death", [m.t2], [])]
    with connect(url) as admin:
        for ordinal, (level, event, before, after) in enumerate(events):
            admin.execute(
                "INSERT INTO analytics.lineage VALUES (%s, %s, %s, %s, %s, %s, NULL)",
                (r3, ordinal, level, event, before, after),
            )
        for community, status in (
            (m.m1, "split"),
            (m.m2, "merged"),
            (m.m3, "merged"),
            (m.t1, "retired"),
            (m.t2, "retired"),
        ):
            admin.execute("UPDATE analytics.communities SET status = %s WHERE community_id = %s", (status, community))
    assert built(url, m.packed, r3, 3)[0] == "succeeded"
    named = {"corpus": "c", "run": uuid.UUID(r3), "chunks": [], "concepts": [], "entities": []}
    with connect(url, "navigation_reader") as conn:  # two kept runs hold m1: one row, its newest run's
        [row] = conn.execute(expand.NODES, named | {"communities": [m.m1]}).fetchall()
    assert (row[0], row[2], row[7]["run_id"]) == ("community", "split", r2)
    keys = ("status", "redirect", "parent", "size")
    successors = sorted([new["n1"], new["n2"]])
    with client(url) as c:
        assert [details(c, ref("community", m.m1))[k] for k in keys] == [
            "split",
            [ref("community", n) for n in successors],
            None,
            4,
        ]
        assert [details(c, ref("community", m.m3))[k] for k in keys] == [
            "merged",
            [ref("community", new["n3"])],
            None,
            0,
        ]
        assert [details(c, ref("community", m.t1))[k] for k in keys] == ["retired", None, None, 6]  # a death: none
        assert details(c, ref("concept", m.k1))["parent"] == ref("community", new["n1"])  # in the served run
        empty = c.get(f"{C}/nodes/{ref('community', m.t1)}/children", headers=READER).json()
        assert (empty["items"], empty["next_cursor"]) == ([], None)  # no children outside the served run
        with connect(url) as admin:  # a newer run retired n1, and its layout is not served yet: the map's run holds it
            admin.execute("UPDATE analytics.communities SET status = 'retired' WHERE community_id = %s", (new["n1"],))
        assert [details(c, ref("community", new["n1"]))[k] for k in keys] == [
            "active",
            None,
            ref("community", new["u1"]),
            3,
        ]
        pruned(url, m.r1)
        pruned(url, r2)
        gone = details(c, ref("community", m.m1))  # from its identity row
        assert [gone[k] for k in keys] == ["split", [ref("community", n) for n in successors], None, None]
        assert gone["counts"] == {"level": 1, "concepts": None, "memberships": None, "run_id": None}


def test_a_node_s_children_come_heaviest_first_by_pages_within_the_bound(url: str) -> None:
    m = corpus(url)
    with client(url, max_nodes=2) as c:

        def children(node: str, **params: Any) -> tuple[list[str], str | None]:
            answer = c.get(f"{C}/nodes/{node}/children", params=params, headers=READER)
            assert answer.status_code == 200, answer.text
            assert answer.json()["basis"] == {"epoch": 3, "run_id": m.r1}
            return [item["node_ref"] for item in answer.json()["items"]], answer.json()["next_cursor"]

        t1, m1, k1, bo = ref("community", m.t1), ref("community", m.m1), ref("concept", m.k1), ref("entity", m.bo)
        assert children(t1) == ([m1, ref("community", m.m2)], None)  # by memberships, 4 and 2
        assert children(ref("community", m.m2)) == ([ref("concept", m.k3)], None)  # `gone` is no node
        assert children(m1) == ([k1, ref("concept", m.k2)], None)  # by member count, 3 and 1
        assert children(k1) == ([ref("chunk", m.a0), ref("chunk", m.a2)], "2")  # 0.9, then a tie by id
        assert children(k1, cursor="2") == ([ref("chunk", m.a1)], None)
        assert children(k1, limit=1) == ([ref("chunk", m.a0)], "1")
        assert children(k1, limit=5)[1] == "2"  # never past the bound
        assert children(bo) == ([ref("chunk", m.a2), ref("chunk", m.a0)], "2")  # a best score of 0.7 each
        assert children(bo, cursor="2") == ([ref("chunk", m.b0)], None)  # no score: last
        assert children(ref("chunk", m.a0)) == ([], None)
        page = c.get(f"{C}/nodes/{k1}/children", params={"cursor": "2"}, headers=READER).json()
        assert page["items"] == [chunk_node(m.a1)]
        for cursor in ("x", "-1", "1.0", str(2**31), "٣"):
            answer = c.get(f"{C}/nodes/{k1}/children", params={"cursor": cursor}, headers=READER)
            assert answer.status_code == 400, cursor
        assert c.get(f"{C}/nodes/community:999999/children", headers=READER).status_code == 404
        long = "1" * 5000  # more digits than `int` reads
        assert c.get(f"{C}/nodes/{k1}/children", params={"cursor": long}, headers=READER).status_code == 400
        assert c.get(f"{C}/nodes/concept:{long}/children", headers=READER).status_code == 404


def test_part_of_and_bridges_walk_the_served_run(url: str) -> None:
    m = corpus(url)
    k1, k2, k3 = (ref("concept", k) for k in (m.k1, m.k2, m.k3))
    m1, m2, m3, t1, t2 = (ref("community", n) for n in (m.m1, m.m2, m.m3, m.t1, m.t2))
    with client(url) as c:

        def near(node: str, relation: str) -> tuple[list[str], list[dict[str, Any]]]:
            answer = c.get(f"{C}/nodes/{node}/neighbors", params={"relation": relation}, headers=READER)
            assert answer.status_code == 200, answer.text
            return refs(answer.json()), answer.json()["edges"]

        assert near(k1, "PART_OF") == ([m1], [edge("PART_OF", k1, m1, None)])
        assert near(m1, "PART_OF") == (
            [t1, k1, k2],
            [edge("PART_OF", m1, t1, None), edge("PART_OF", k1, m1, None), edge("PART_OF", k2, m1, None)],
        )
        assert near(t1, "PART_OF")[0] == [m1, m2]
        assert near(m2, "PART_OF") == (  # not to `gone`, which the active growth run no longer holds
            [t1, k3],
            [edge("PART_OF", m2, t1, None), edge("PART_OF", k3, m2, None)],
        )
        assert near(k2, "BRIDGES") == ([k1, k3], [edge("BRIDGES", k1, k2, 0.6), edge("BRIDGES", k2, k3, 0.3)])
        assert near(m2, "BRIDGES") == ([m1, m3], [edge("BRIDGES", m1, m2, 0.3), edge("BRIDGES", m2, m3, 0.2)])
        assert near(t2, "BRIDGES") == ([t1], [edge("BRIDGES", t1, t2, 0.1)])
        answer = c.get(f"{C}/subgraph", params={"seeds": [m1], "relations": ["PART_OF"]}, headers=READER)
        assert refs(answer.json()) == [m1, t1, k1, k2]
        answer = c.get(f"{C}/subgraph", params={"seeds": [t2], "hops": 2}, headers=READER)  # every relation
        assert set(refs(answer.json())) == {t2, t1, m3, ref("concept", m.k5), m1, m2}


def test_a_neighbour_on_the_map_comes_with_the_map_s_card_of_it_its_passages_and_the_community_above(url: str) -> None:
    m = corpus(url)
    k1, k2, m1, m2, m3, t1 = (
        ref(*of)
        for of in (
            ("concept", m.k1), ("concept", m.k2), ("community", m.m1), ("community", m.m2), ("community", m.m3),
            ("community", m.t1),
        )
    )  # fmt: skip
    chunks = json.dumps([{"chunk_id": chunk, "cosine": 0.5} for chunk in (m.b1, m.a1, m.unsealed, m.a0, m.a2)])
    with connect(url) as admin:
        admin.execute("UPDATE description.passports SET medoid_chunks = %s", (chunks,))  # of k1 and m1
        [(paper, title)] = admin.execute(
            "SELECT document_id, title FROM ingestion.documents WHERE external_id = 'a'"
        ).fetchall()
    document = {"ref": f"document:{paper}", "title": title, "date": None, "kind": None}
    with client(url) as c:

        def near(node: str, relation: str) -> dict[str, Any]:
            answer = c.get(f"{C}/nodes/{node}/neighbors", params={"relation": relation}, headers=READER)
            assert answer.status_code == 200, answer.text
            valid("navigation", "Neighbors", answer.json())
            return {node["node_ref"]: node["card"] for node in answer.json()["nodes"]}

        def drawn(parent: str) -> dict[str, Any]:
            answer = c.get(f"{C}/map", params={"parent": parent}, headers=READER).json()
            own = {"node_ref", "level", "x", "y", "r", "size"}  # what the map says of a place, and not of the node
            return {n["node_ref"]: {key: n[key] for key in n.keys() - own} for n in answer["nodes"]}

        # the best two of the passport's chunks that are current: one is retired, one was never sealed
        passages = [{"ref": ref("chunk", chunk), "document": document} for chunk in (m.a1, m.a0)]
        nameless = {"title": None, "top_terms": [], "summary_state": "absent"}
        cards = near(m2, "BRIDGES")
        assert cards[m1] == drawn(t1)[m1] | {"passages": passages, "parent": {"ref": t1} | nameless}
        assert cards[m1]["title"] == "A title" and cards[m1]["top_terms"] == ["t"]
        t2 = ref("community", m.t2)
        assert cards[m3] == drawn(t2)[m3] | {"passages": [], "parent": {"ref": t2} | nameless}  # without a passport
        above = {"ref": m1, "title": "A title", "top_terms": ["t"], "summary_state": "fresh"}
        assert near(k2, "RELATED_TO")[k1] == drawn(m1)[k1] | {"passages": passages, "parent": above}
        mixed = near(m1, "PART_OF")  # both kinds in one answer, each read as what it is
        assert [*mixed] == [t1, k1, k2] and mixed[t1]["parent"] is None and mixed[k2]["parent"] == above


def test_a_topic_that_the_served_run_does_not_place_has_its_card_and_no_community_above(url: str) -> None:
    """One that grew since: its links are the growth's, and only a run that is not served has it in a community."""
    m = corpus(url)
    planted(url, 2, {"t": {"m": [m.k2]}})
    with connect(url) as admin:
        admin.execute("DELETE FROM analytics.community_members WHERE run_id = %s AND concept_id = %s", (m.r1, m.k2))
    with client(url) as c:
        path = f"{C}/nodes/{ref('concept', m.k1)}/neighbors"
        answer = c.get(path, params={"relation": "RELATED_TO"}, headers=READER).json()
    valid("navigation", "Neighbors", answer)
    [near] = answer["nodes"]
    assert near["node_ref"] == ref("concept", m.k2)
    assert near["card"]["summary_state"] == "absent" and near["card"]["parent"] is None


def test_a_neighbour_off_the_map_has_no_card_and_nothing_is_read_for_one(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    m = corpus(url)
    monkeypatch.setattr(nodes, "lookup", lambda kind: pytest.fail("a card was read"))
    with client(url) as c:
        for node, relation in ((ref("entity", m.ada), "MENTIONS"), (ref("chunk", m.a0), "MENTIONS")):
            answer = c.get(f"{C}/nodes/{node}/neighbors", params={"relation": relation}, headers=READER).json()
            valid("navigation", "Neighbors", answer)
            assert answer["nodes"] and {one["card"] for one in answer["nodes"]} == {None}


def test_a_subgraph_s_nodes_have_no_card(url: str) -> None:
    m = corpus(url)
    with client(url) as c:
        answer = c.get(f"{C}/subgraph", params={"seeds": [ref("community", m.m1)], "hops": 2}, headers=READER).json()
    valid("navigation", "Graph", answer)
    assert len(answer["nodes"]) > 2
    assert {key for node in answer["nodes"] for key in node} == {"node_ref", "type", "status", "label", "size"}


def test_what_the_answers_describe_changes_the_validator_and_nothing_else_does(url: str) -> None:
    m = corpus(url)
    path = f"{C}/nodes/{ref('community', m.m1)}"
    with client(url) as c:
        tag = c.get(path, headers=READER).headers["ETag"]
        assert tag.startswith('"c.3.3.')

        def changed(*statements: tuple[str, tuple[Any, ...]]) -> dict[str, Any] | None:
            """The answer if the statements changed the validator, else None."""
            nonlocal tag
            with connect(url) as admin:
                for statement in statements:
                    admin.execute(*statement)
            answer = c.get(path, headers=READER | {"If-None-Match": tag})
            if answer.status_code == 304:
                return None
            assert answer.status_code == 200 and answer.headers["ETag"] != tag, answer.text
            tag = answer.headers["ETag"]
            return answer.json()  # type: ignore[no-any-return]

        k1, m1 = ref("concept", m.k1), ref("community", m.m1)
        assert changed(("UPDATE description.passports SET top_terms = top_terms", ())) is None  # the same values
        assert changed(("UPDATE description.summaries SET requests = requests + 1", ())) is None  # a request counted
        with connect(url) as one, connect(url) as two:  # stamped first, committed last
            with one.transaction():
                one.execute("UPDATE description.passports SET top_terms = '[]' WHERE node_ref = %s", (k1,))
                with two.transaction():
                    two.execute("UPDATE description.passports SET top_entities = '[1]' WHERE node_ref = %s", (m1,))
                assert changed() is not None
            assert changed() is not None
        assert changed(("DELETE FROM description.passports WHERE node_ref = %s", (k1,))) is not None
        assert changed((PASSPORT, (k1,))) is not None
        with connect(url) as admin:
            [(other,)] = admin.execute("SELECT pipeline.register_profile('summary', 'other', '{}')").fetchall()
        rebound = changed(("UPDATE pipeline.corpus_profiles SET profile_id = %s WHERE kind = 'summary'", (other,)))
        assert rebound is not None and rebound["summary"]["state"] == "stale"  # a fresh summary of another profile
        assert changed(("UPDATE description.summaries SET state = 'failed'", ())) is not None
        r2 = continued(url, m.r1, 2)
        assert changed() is not None  # a new succeeded run
        assert built(url, m.packed, r2, 2)[0] == "succeeded"
        switched = changed()  # the served run
        assert switched is not None and switched["basis"]["run_id"] == switched["counts"]["run_id"] == r2
        assert changed() is None


def test_the_status_names_the_served_run_its_layout_and_the_map_s_state(url: str) -> None:
    m = corpus(url, serve=False)
    community = ref("community", m.m1)
    with client(url) as c:

        def status() -> dict[str, Any]:
            answer = c.get(f"{C}/status", headers=READER).json()
            return {k: answer[k] for k in ("run_id", "layout", "map_state")}

        assert status() == {"run_id": None, "layout": None, "map_state": "no_layout"}
        for path in ("", "/children", "/neighbors?relation=PART_OF"):  # without a served run, no community
            assert c.get(f"{C}/nodes/{community}{path}", headers=READER).status_code == 404, path
        assert details(c, ref("concept", m.k1))["parent"] is None
        assert built(url, m.packed, m.r1, 1)[0] == "succeeded"
        assert status() == {"run_id": m.r1, "layout": m.packed, "map_state": "served"}
        assert details(c, community)["status"] == "active"
        pruned(url, m.r1)  # analytics pruned the served run: no map until a layout of a kept run is served
        assert status() == {"run_id": m.r1, "layout": m.packed, "map_state": "pruned"}
        assert details(c, ref("chunk", m.a0))["basis"] == {"epoch": 3, "run_id": None}
        assert c.get(f"{C}/nodes/{community}", headers=READER).status_code == 404


def test_the_health_report_is_the_operator_s_of_the_served_run_or_of_a_kept_run_it_names(url: str) -> None:
    m = corpus(url, serve=False)
    report = f"{C}/health-report"
    with client(url) as c:
        assert c.get(report, headers=OPERATOR).status_code == 404  # no served run
        assert built(url, m.packed, m.r1, 1)[0] == "succeeded"
        assert c.get(report, headers=READER).status_code == 403
        answer = c.get(report, headers=OPERATOR)
        assert answer.status_code == 200 and "ETag" not in answer.headers
        assert answer.json() == {
            "run_id": m.r1,
            "markers": [
                {"layer": "latent", "marker": "n", "value": 5.0},
                {"layer": "structural", "marker": "clustering", "value": 0.49},
                {"layer": "supergraph", "marker": "modularity", "value": None},
            ],
        }
        r2 = continued(url, m.r1, 2)
        assert c.get(report, params={"run_id": r2}, headers=OPERATOR).status_code == 404  # a run without a report
        elsewhere = str(uuid.uuid4())
        with connect(url) as admin:
            admin.execute("INSERT INTO analytics.health_reports VALUES (%s, 'latent', 'n', 7)", (r2,))
            admin.execute(
                "INSERT INTO analytics.runs (run_id, job_id, corpus_id, analytics_profile, based_on_epoch, status)"
                " VALUES (%s, gen_random_uuid(), 'd', 'analytics:x', 1, 'succeeded')",
                (elsewhere,),
            )
            admin.execute("INSERT INTO analytics.health_reports VALUES (%s, 'latent', 'n', 1)", (elsewhere,))
        named = c.get(report, params={"run_id": r2}, headers=OPERATOR).json()
        assert named == {"run_id": r2, "markers": [{"layer": "latent", "marker": "n", "value": 7.0}]}
        for run in (elsewhere, str(uuid.uuid4())):  # another corpus's run, and none
            assert c.get(report, params={"run_id": run}, headers=OPERATOR).status_code == 404
        assert c.get(report, params={"run_id": "x"}, headers=OPERATOR).status_code == 400
        pruned(url, m.r1)
        assert c.get(report, headers=OPERATOR).status_code == 404  # the served run pruned


def test_a_node_s_details_name_one_run_while_the_map_switches_and_prunes_under_the_request(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    m = corpus(url)
    r2 = continued(url, m.r1, 2)
    assert built(url, m.packed, r2, 2)[0] == "succeeded"
    with connect(url) as admin:
        admin.execute("UPDATE navigation.served SET run_id = %s WHERE corpus_id = 'c'", (m.r1,))
    parsed = api.parsed

    def switched(node: str) -> Any:  # after the basis, before the node's statements
        with connect(url) as admin:
            admin.execute("UPDATE navigation.served SET run_id = %s WHERE corpus_id = 'c'", (r2,))
            admin.execute("DELETE FROM navigation.layouts WHERE run_id = %s", (m.r1,))
        pruned(url, m.r1)
        return parsed(node)

    monkeypatch.setattr(api, "parsed", switched)
    with client(url) as c:
        answer = details(c, ref("community", m.m1))
    assert answer["basis"]["run_id"] == answer["counts"]["run_id"] == m.r1
    assert answer["parent"] == ref("community", m.t1) and answer["position"]["level"] == 1
