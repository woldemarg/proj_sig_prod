"""`POST /chunks:read` (07 §7.8; docs/agent/01-toolset-ssd.md §5.6; plan A3.4): a document joined and read on to its
end, the neighbours, the shared budget, what is chosen by references and scopes, refusals, plans and time."""

import itertools
import logging
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from ig_ingestion.splitter import split
from ig_navigation import reading, scope
from ingestiontest import READER, add
from navigationtest import C, client, corpus, planned
from pgtest import connect, needs_database, rows
from psycopg.rows import dict_row
from scopetest import grown, holding, lain, topical

URL = f"{C}/chunks:read"
GAP = "\n[…]\n"
LINES = [f"Line {n} says é{n} and ends." for n in range(1, 41)]
WHOLE = "\n".join(LINES)


def placed(url: str, document: str, chunks: list[tuple[str, int]]) -> list[int]:
    """Document `document` of the corpus sealed with `chunks`, each a text with its place in the section's."""
    with connect(url, "ingestion") as conn:
        ids = add(conn, document, [0] * len(chunks), texts=[text for text, _ in chunks])
        for chunk, (text, start) in zip(ids, chunks, strict=True):
            conn.execute(
                "UPDATE ingestion.chunks SET batch_seq = 1, char_start = %s, char_end = %s WHERE chunk_id = %s",
                (start, start + len(text), chunk),
            )
    return ids


def long(url: str) -> SimpleNamespace:
    """`holding` and a document of overlapping chunks, `ids` in their order in it."""
    m = holding(url)
    m.pieces = split(WHOLE, 120, 40, ["\n\n", "\n", " ", ""])
    m.ids = placed(url, "long", m.pieces)
    with connect(url) as admin:
        [(m.long,)] = admin.execute("SELECT document_id FROM ingestion.documents WHERE external_id = 'long'").fetchall()
    assert len(m.ids) > 10
    return m


def read(c: TestClient, **body: Any) -> dict[str, Any]:
    answer = c.post(URL, headers=READER, json=body)
    assert answer.status_code == 200, answer.text
    found: dict[str, Any] = answer.json()
    assert found["chars"] == sum(len(extract["text"]) for extract in found["extracts"]) <= body.get("max_chars", 10**9)
    for extract in found["extracts"]:
        assert len(extract["starts"]) == len(extract["chunks"]) and extract["starts"][0] == 0
        assert extract["starts"] == sorted(extract["starts"]) and extract["starts"][-1] <= len(extract["text"])
    unfinished = found["left"]["chunks"] > 0 or any(not extract["complete"] for extract in found["extracts"])
    assert found["truncated"] == unfinished
    return found


def refs(*chunks: int) -> list[str]:
    return [f"chunk:{chunk}" for chunk in chunks]


# One document.


@needs_database
def test_a_document_is_joined_once_and_read_on_to_its_end(url: str) -> None:  # criteria 4 and 10
    m = long(url)
    document = [f"document:{m.long}"]
    with client(url) as c:
        [whole] = read(c, refs=document)["extracts"]
        assert (whole["text"], whole["chunks"]) == (WHOLE, refs(*m.ids))
        assert (whole["complete"], whole["next"]) == (True, None)
        assert whole["starts"] == [0, *(start + len(text) for text, start in m.pieces[:-1])]  # after the one before it
        assert whole["document"] == {"ref": document[0], "title": "t", "date": None, "kind": None}
        for most in (120, 250, 700):
            given, at, texts, ended = [], {}, [], 0
            for _ in range(len(m.ids) + 1):
                answer = read(c, refs=document, max_chars=most, **at)
                [part] = answer["extracts"]
                given += part["chunks"]
                texts.append(part["text"])
                assert answer["left"] == {"documents": 0, "chunks": len(m.ids) - len(given)}
                assert part["text"] in WHOLE and part["complete"] == (part["next"] is None)
                first = m.pieces[m.ids.index(int(part["chunks"][0].partition(":")[2]))]
                assert part["text"].startswith(first[0]) and first[1] <= ended + 1  # its first chunk whole: the
                ended = first[1] + len(part["text"])  # overlap with the answer before is given again
                if part["next"] is None:
                    break
                at = {"from": part["next"]}
            assert given == refs(*m.ids) and len(texts) > 1  # each chunk once, in the document's order
            assert all(line in "".join(texts) for line in LINES)


@needs_database
def test_an_extract_holds_as_many_whole_chunks_as_fit_and_only_the_first_is_cut(url: str) -> None:
    m = long(url)
    first, second = (m.pieces[n][0] for n in (0, 1))
    both = m.pieces[1][1] + len(second)  # the two joined, the overlap once
    with client(url) as c:
        for most, held in ((both, 2), (both - 1, 1), (len(first), 1)):
            answer = read(c, refs=[f"document:{m.long}"], max_chars=most)
            [part] = answer["extracts"]
            assert (part["text"], part["next"]) == (WHOLE[: both if held == 2 else len(first)], refs(m.ids[held])[0])
            assert not part["complete"] and answer["truncated"]
        [part] = read(c, refs=[f"document:{m.long}"], max_chars=len(first) - 1)["extracts"]
        assert (part["text"], part["chunks"], part["complete"]) == (first[:-1], refs(m.ids[0]), False)
        assert part["next"] == refs(m.ids[1])[0]  # the cut chunk is reached
        answer = read(c, refs=refs(m.ids[-1]), max_chars=5)
        [part] = answer["extracts"]
    assert (part["text"], part["complete"], part["next"]) == (m.pieces[-1][0][:5], False, None)
    assert answer["truncated"] and answer["left"] == {"documents": 0, "chunks": 0}


# What is chosen.


@needs_database
def test_neighbours_that_touch_are_one_run_and_a_gap_between_two_is_marked(url: str) -> None:
    m = long(url)

    def joined(*runs: range) -> str:
        return GAP.join(WHOLE[m.pieces[run[0]][1] : m.pieces[run[-1]][1] + len(m.pieces[run[-1]][0])] for run in runs)

    with client(url) as c:

        def one(chosen: tuple[int, ...], around: int) -> dict[str, Any]:
            [extract] = read(c, refs=refs(*(m.ids[n] for n in chosen)), around=around)["extracts"]
            extract["chunks"] = [m.ids.index(int(ref.partition(":")[2])) for ref in extract["chunks"]]
            return dict(extract)

        assert one((3,), 0)["text"] == m.pieces[3][0]
        near = one((3, 5), 2)
        assert (near["chunks"], near["text"]) == (list(range(1, 8)), joined(range(1, 8)))  # two apart: one run
        apart = one((7, 1), 1)  # in the document's order, whatever the references'
        assert (apart["chunks"], apart["text"]) == ([0, 1, 2, 6, 7, 8], joined(range(3), range(6, 9)))
        assert one((0,), 3)["chunks"] == [0, 1, 2, 3]  # the document has none before
        assert apart["text"].count(GAP) == 1 and apart["text"].index(GAP) == apart["starts"][3]

        last, document = len(m.ids) - 1, [f"document:{m.long}"]
        inside = {"all": [{"in": refs(m.ids[2], m.ids[4], m.ids[last])}]}
        given, at = [], {}
        for _ in range(8):  # the neighbours are in the list that is read on
            [part] = read(c, refs=document, scope=inside, around=1, max_chars=130, **at)["extracts"]
            given += part["chunks"]
            if part["next"] is None:
                break
            at = {"from": part["next"]}
        assert given == refs(*(m.ids[n] for n in (1, 2, 3, 4, 5, last - 1, last)))

        ends = read(c, refs=refs(m.a2, m.ids[last]), around=1)["extracts"]  # no neighbour is another document's
        assert [part["chunks"] for part in ends] == [refs(m.a1, m.a2), refs(*m.ids[-2:])]


@needs_database
def test_a_document_is_read_inside_the_scope_and_a_chunk_that_is_named_as_it_is(url: str) -> None:
    m = long(url)
    inside = {"all": [{"in": refs(m.ids[2], m.a0)}]}
    with client(url) as c:
        both = read(c, refs=[f"document:{m.long}", *refs(m.b0)], scope=inside)
        assert [part["chunks"] for part in both["extracts"]] == [refs(m.ids[2]), refs(m.b0)]
        assert both["scope_size"] == {"chunks": 2, "documents": 2} and both["resolved"] == []
        none = read(c, refs=[f"document:{m.doc_b}"], scope=inside)
        assert (none["extracts"], none["left"], none["truncated"]) == ([], {"documents": 0, "chunks": 0}, False)
        bare = read(c, refs=refs(m.b0))
        assert "scope_size" not in bare and "resolved" not in bare

        [part] = read(c, refs=[f"document:{m.long}"], scope=inside, **{"from": refs(m.ids[1])[0]})["extracts"]
        assert part["chunks"] == refs(m.ids[2])  # from a chunk out of the scope on: the next one inside
        assert read(c, refs=[f"document:{m.long}"], scope=inside, **{"from": refs(m.ids[3])[0]})["extracts"] == []


@needs_database
def test_a_scope_s_documents_come_by_their_share_and_references_in_their_order(url: str) -> None:
    m = long(url)
    with client(url) as c:
        parts = read(c, scope={"all": [{"in": [f"concept:{m.k1}"]}]})
        assert [part["document"]["ref"] for part in parts["extracts"]] == [f"document:{m.doc_a}", f"document:{m.doc_b}"]
        assert parts["extracts"][0]["chunks"] == refs(m.a0, m.a1, m.a2)
        assert parts["extracts"][0]["document"]["date"] == "2024-01-15"
        named = read(c, refs=[*refs(m.b0, m.a1), f"document:{m.doc_a}", *refs(m.a1)])["extracts"]
        assert [part["chunks"] for part in named] == [refs(m.b0), refs(m.a0, m.a1, m.a2)]  # one extract a document
        first = read(c, refs=refs(m.a1, m.b0, m.a2))["extracts"]  # a document at the first of its references
        assert [part["chunks"] for part in first] == [refs(m.a1, m.a2), refs(m.b0)]
        few = read(c, scope={"all": [{"in": refs(m.ids[0], m.a1, m.a2)}]})["extracts"]  # however long the document
        assert [part["chunks"] for part in few] == [refs(m.a1, m.a2), refs(m.ids[0])]
        even = read(c, scope={"all": [{"in": refs(m.b0, m.a1, m.ids[0])}]})["extracts"]  # a chunk of each
        assert [part["document"]["ref"] for part in even] == sorted(part["document"]["ref"] for part in even)
        merged = read(c, scope={"all": [{"in": [f"concept:{m.k4}"]}]})
        assert merged["resolved"] == [{"from": f"concept:{m.k4}", "to": [f"concept:{m.k1}"]}]
        assert merged["extracts"] == parts["extracts"]


@needs_database
def test_an_extract_comes_with_the_topics_that_hold_the_most_of_its_chunks(url: str) -> None:
    """By the sums of its chunks' weights, three at the most, each with its community in the served run
    (docs/plans/graph-exploration.md, N3.5)."""
    m = topical(url)
    with client(url) as c:
        documents = [f"document:{key}" for key in (m.doc_a, m.doc_b, m.doc_lone)]
        whole, other, lone = read(c, refs=documents)["extracts"]
        assert whole["chunks"] == refs(m.a0, m.a1, m.a2)
        assert whole["topics"] == lain((m.k1, m.m1), (m.k8, None), (m.k2, m.m1))  # 1.9, 1.6, 1.25; and k10 0.95
        assert (other["topics"], lone["topics"]) == (m.lies[m.b0], [])
        [one] = read(c, refs=refs(m.a1))["extracts"]
        assert (one["chunks"], one["topics"]) == (refs(m.a1), m.lies[m.a1])
        [cut] = read(c, refs=documents[:1], max_chars=len(whole["text"]) - 1)["extracts"]  # of what it holds alone
        assert (cut["chunks"], cut["topics"]) == (refs(m.a0, m.a1), lain((m.k1, m.m1), (m.k2, m.m1), (m.k10, m.m3)))
        assert read(c, refs=documents, scope={"all": [{"text": ["absent"]}]})["extracts"] == []


# The budget.


@needs_database
def test_an_extract_reaches_the_first_chunk_that_was_asked_for(url: str) -> None:
    """One chunk in each of thirty documents, at the size a splitter gives them and the default budget: an equal part
    holds no chunk whole, and its neighbours come before it."""
    corpus(url)
    ids = [placed(url, f"d{n}", [("x" * 960, 832 * at) for at in range(15)]) for n in range(30)]
    chosen = refs(*(chunks[7] for chunks in ids))
    with client(url) as c:
        for around, extracts in ((0, 20), (1, 11), (3, 5)):  # as many as the budget holds up to the chosen chunk
            for asked in ({"scope": {"all": [{"in": chosen}]}}, {"refs": chosen}):
                parts = read(c, around=around, **asked)["extracts"]
                assert [len(set(part["chunks"]) & set(chosen)) for part in parts] == [1] * extracts
        document = {"refs": [read(c, refs=chosen[:1])["extracts"][0]["document"]["ref"]], "around": 1}
        document["scope"] = {"all": [{"in": refs(ids[0][3], ids[0][7])}]}
        [part] = read(c, max_chars=1000, **document)["extracts"]  # too little for both: the neighbour, and on
        assert (part["chunks"], part["next"]) == (refs(ids[0][2]), refs(ids[0][3])[0])
        several = read(c, refs=chosen[:4], around=3, max_chars=3000)["extracts"]  # all of it towards the first's
        assert [part["chunks"] for part in several] == [refs(*ids[0][4:7])]
        [part] = read(c, max_chars=1000, **document, **{"from": refs(ids[0][8])[0]})["extracts"]
        assert (part["chunks"], part["complete"]) == (refs(ids[0][8]), True)  # what is left is a neighbour alone


@needs_database
def test_what_a_document_leaves_passes_on_and_a_small_budget_gives_some_a_passage(url: str) -> None:
    corpus(url)
    for name, sizes in (("one", [10]), ("two", [40, 40, 40]), ("three", [40, 40, 40]), ("four", [70])):
        starts = itertools.accumulate([0, *(size + 1 for size in sizes)])
        placed(url, name, [("x" * size, start) for size, start in zip(sizes, starts, strict=False)])
    with connect(url) as admin:
        document = dict(admin.execute("SELECT external_id, document_id FROM ingestion.documents").fetchall())
    asked = [f"document:{document[name]}" for name in ("one", "two", "three", "four")]
    with client(url) as c:

        def lengths(most: int, asked: list[str] = asked, chunks: int = 8) -> list[list[int]]:
            answer = read(c, refs=asked, max_chars=most)
            held = [len(part["chunks"]) for part in answer["extracts"]]
            assert answer["left"] == {"documents": len(asked) - len(held), "chunks": chunks - sum(held)}
            return [held, [len(part["text"]) for part in answer["extracts"]]]

        assert lengths(1000) == [[1, 3, 3, 1], [10, 122, 122, 70]]
        assert lengths(340) == [[1, 2, 3, 1], [10, 81, 122, 70]]  # parts of 85, 110, 124 and what is left, 127
        assert lengths(330) == [[1, 2, 2, 1], [10, 81, 81, 70]]  # parts of 82, 106, 119 and what is left, 158
        assert lengths(150) == [[1, 1, 1], [10, 40, 40]]  # parts of 37 to 50, and 60 left for a chunk of 70
        assert lengths(50) == [[1, 1], [10, 40]]
        assert lengths(9) == [[1], [9]]
        first, second, _, last = asked  # what does not fit ends the answer, though what comes after it would
        assert lengths(60, [second, last, first], 5) == [[1], [40]]

        ids = placed(url, "many", [("x", 2 * n) for n in range(120)])  # more chunks than are read at once
        [(many,)] = rows(url, "SELECT document_id FROM ingestion.documents WHERE external_id = 'many'")
        [part] = read(c, refs=[f"document:{many}"])["extracts"]
        assert (part["chunks"], part["text"], part["complete"]) == (refs(*ids), "\n".join("x" * 120), True)


@needs_database
def test_an_answer_holds_at_most_the_configured_text_and_documents(url: str) -> None:
    m = long(url)
    with client(url, max_nodes=3, max_chars=150) as c:
        for asks in ({}, {"max_chars": 150}, {"max_chars": 10**6}):
            answer = c.post(URL, headers=READER, json={"refs": [f"document:{m.long}"]} | asks).json()
            assert 0 < answer["chars"] <= 150
        every = read(c, scope={"all": [{"in": [f"concept:{m.k2}"]}]})
        assert (len(every["extracts"]), every["left"]) == (3, {"documents": 4, "chunks": 4})


# What a request may ask, and what is said of it.


@needs_database
def test_a_request_beyond_the_rules_is_refused(url: str) -> None:
    m = long(url)
    document, inside = f"document:{m.long}", {"all": [{"text": ["line"]}]}
    first = refs(m.ids[0])[0]
    refused: list[tuple[dict[str, Any], int]] = [
        ({}, 400),
        ({"refs": []}, 400),
        ({"refs": [f"concept:{m.k1}"]}, 400),
        ({"refs": ["document:x"]}, 400),
        ({"refs": [document], "around": 4}, 400),
        ({"refs": [document], "max_chars": 0}, 400),
        ({"refs": [document], "form": first}, 400),
        ({"scope": inside, "from": first}, 400),
        ({"refs": [first], "from": first}, 400),
        ({"refs": [document, f"document:{m.doc_a}"], "from": first}, 400),
        ({"refs": [document], "from": refs(m.a0)[0]}, 404),  # a chunk of another document
        ({"refs": [f"document:{m.doc_b}"], "from": refs(m.b1)[0]}, 404),  # a retired one
        ({"refs": [document], "from": "chunk:99999999999999999999"}, 404),
        ({"refs": refs(m.b1)}, 404),
        ({"refs": [document[:-4] + "0000"]}, 404),
        ({"refs": [document], "scope": {"all": [{"in": ["concept:999"]}]}}, 404),
    ]
    codes = {400: "invalid_request", 404: "not_found"}
    with client(url) as c:
        for body, status in refused:
            answer = c.post(URL, headers=READER, json=body)
            assert (answer.status_code, answer.json()["error"]["code"]) == (status, codes[status]), body


@needs_database
def test_the_log_has_no_text_and_no_reference(url: str, caplog: pytest.LogCaptureFixture) -> None:
    m = long(url)
    with caplog.at_level(logging.INFO, logger="ig_common.http"), client(url) as c:
        read(c, refs=[f"document:{m.long}"], scope={"all": [{"text": ["line"]}]}, max_chars=130)
    [line] = [record.operation for record in caplog.records if hasattr(record, "operation")]
    size = {"chunks": len(m.ids), "documents": 1}
    assert line.pop("seconds") >= 0
    assert line == {"name": "readChunks", "scope": ["text 1"], "size": size, "truncated": True, "status": 200}


# How it reads.


@needs_database
def test_a_reading_goes_by_index_and_a_whole_corpus_is_chosen_in_time(url: str) -> None:
    m = holding(url)
    inside = scope.Scope.model_validate({"all": [{"in": [f"community:{m.t1}"]}]})
    asks = [{"scope": inside}, {"refs": [f"document:{m.doc_a}", *refs(m.b0)]}, {"scope": inside, "refs": refs(m.a0)}]
    statements = []
    with connect(url, "navigation_reader") as conn:
        conn.row_factory = dict_row  # type: ignore[assignment]
        found = scope.compiled(conn, "c", m.r1, inside)  # type: ignore[arg-type]
    for ask in asks:
        body = reading.ReadRequest.model_validate(ask | {"around": 1})
        statements.append((str(ask), *reading.statement("c", found if "scope" in ask else None, body, 0, 5)))
    planned(url, statements)
    with connect(url) as admin:
        grown(admin, 6000)
    with client(url, timeout=3.0) as c:  # 30,000 chunks on tables without statistics
        answer = read(c, scope={}, around=1, max_chars=2000)
    assert len(answer["extracts"]) > 10 and answer["left"]["chunks"] > 29000
    assert "common text" in answer["extracts"][0]["text"]
