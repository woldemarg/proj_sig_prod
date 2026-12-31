"""The gate of the scope's operations (`tools/compose/scope_gate.py`) on the fixture's corpus: it finds nothing wrong
with the API, and each planted fault of an answer under the count that is of it."""

import json
import random
from collections import Counter
from typing import Any

import httpx
import pytest
import scope_gate
import scopes
from fastapi.testclient import TestClient
from ingestiontest import READER
from navigationtest import client
from pgtest import connect, needs_database
from scopetest import holding

pytestmark = needs_database


class Altered(httpx.BaseTransport):
    """The API behind `api`, each answer of `path` changed by `fault`."""

    def __init__(self, api: TestClient, path: str, fault: Any) -> None:
        self.api, self.path, self.fault = api, path, fault

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        answer = self.api.request(request.method, str(request.url), content=request.read(), headers=request.headers)
        found = answer.json()
        if request.url.path.endswith(self.path) and answer.status_code == 200:
            self.fault(found)
        return httpx.Response(answer.status_code, json=found)


def test_it_finds_nothing_wrong_with_the_api_and_counts_each_planted_fault(url: str) -> None:
    m = holding(url)
    with connect(url) as admin, client(url, 200, 200) as api:
        api.headers.update(READER)
        admin.execute(  # a chunk longer than the least budget, which cuts it
            "UPDATE ingestion.chunks SET text = text || repeat(' gamma', 60) WHERE chunk_id = %s", (m.a0,)
        )
        admin.execute(  # each text at a place of its own, as the fixture's replaced texts are not
            "UPDATE ingestion.chunks SET char_start = ordinal * 1000, char_end = ordinal * 1000 + length(text)"
        )
        admin.execute(
            "INSERT INTO entity.forms (corpus_id, form_words, entity_id, origin, projectable, resolution_profile)"
            " SELECT corpus_id, lower(canonical_form), entity_id, 'canonical', true, 'x' FROM entity.entities"
        )

        def read(
            block: str, path: str = "", fault: Any = lambda _: None, scopes: int = 30
        ) -> tuple[dict[str, Any], scope_gate.Api]:
            http = httpx.Client(base_url="http://api", transport=Altered(api, path, fault), headers=READER)
            gate = scope_gate.Gate(scope_gate.Api(http, "c"), admin, "c", scopes)
            return scope_gate.BLOCKS[block](gate), gate.api

        for block in ("facets", "documents", "names", "inside", "reading", "search", "reported", "timed"):
            found, asked = read(block)
            assert not any(found["wrong"].values()), (block, found)
            assert not asked.failed and not asked.broken and asked.seconds, (block, asked.told())
            assert block != "facets" or found["pages"] > 7 * found["scopes"]  # some lists by two pages
            assert block != "names" or found["form"]["exact beside"] == 0
            json.dumps(found | asked.told())
            assert block != "reported" or found["words"]["items"]
            assert block != "reading" or found["with neighbours"]
            assert not scope_gate.failing(block, found, asked)
        assert asked.told()["seconds"]["/status/documents"]["to 100"][0] == 5

        def of_first(**change: Any) -> Any:
            def fault(answer: dict[str, Any]) -> None:
                for item in answer.get("items", answer.get("results", answer.get("extracts")))[:1]:
                    item |= {key: change[key] for key in change.keys() & item.keys()}

            return fault

        found, asked = read("burst", scopes=4)  # this API has no gateway: `bridge` and `hybrid` fell back
        assert +found["wrong"] == {"another mode": found["searches"]} and found["results"] and not asked.failed

        def blanked(answer: dict[str, Any]) -> None:
            for extract in answer["extracts"]:
                if len(extract["chunks"]) == 1 and extract["next"]:
                    extract["text"] = ""

        def nothing_given(answer: dict[str, Any]) -> None:
            answer["left"]["chunks"] += sum(len(extract["chunks"]) for extract in answer["extracts"])
            answer.update(extracts=[], chars=0)

        def another_exact(answer: dict[str, Any]) -> None:
            answer["items"] += [item | {"ref": "entity:999", "match": "exact"} for item in answer["items"][:1]]

        assert read("names", "entities:search", another_exact, 4)[0]["form"]["exact beside"]

        def reversed_chunks(answer: dict[str, Any]) -> None:
            for extract in answer["extracts"]:
                extract["chunks"].reverse()

        def shortened(answer: dict[str, Any]) -> None:
            for extract in answer["extracts"]:
                extract["text"] = extract["text"][:-1]

        def spaced(answer: dict[str, Any]) -> None:  # past the budget, the same but for spaces, and `chars` as it was
            for extract in answer["extracts"]:
                extract["text"] += " " * 30_000

        def up_to_the_first(answer: dict[str, Any]) -> None:  # with `around`, of an extract its first neighbour alone
            for extract in answer["extracts"]:
                answer["left"]["chunks"] += len(extract["chunks"]) - 1
                del extract["chunks"][1:]

        for block, path, fault, under in (
            ("facets", ":facet", of_first(chunks=99), "items"),
            ("facets", ":facet", of_first(of_item=1.5), "items"),
            ("facets", ":facet", lambda answer: answer["items"].extend(answer["items"][-1:]), "items"),
            ("facets", ":facet", lambda answer: answer.update(total=answer["total"] + 1), "items"),
            ("facets", ":facet", lambda answer: answer["scope_size"].update(documents=99), "scope size"),
            ("facets", ":facet", lambda answer: answer["scope_size"].update(undated=99), "scope size"),
            ("documents", ":facet", of_first(chunks=99), "documents"),
            ("documents", "/documents", lambda answer: answer.update(total=99), "documents"),
            ("names", "entities:search", of_first(match="words"), "form"),
            ("names", "entities:search", lambda answer: answer["items"].clear(), "own name"),
            ("inside", "entities:search", of_first(chunks=99), "chunks"),
            ("inside", "entities:search", lambda answer: answer["items"].clear(), "own name"),
            ("reading", ":read", of_first(text="other"), "text"),
            ("reading", ":read", shortened, "text"),
            ("reading", ":read", blanked, "text"),
            ("reading", ":read", nothing_given, "chunks of a scope"),
            ("reading", ":read", of_first(chunks=[]), "chunks of a document"),
            ("reading", ":read", reversed_chunks, "chunks of a scope"),
            ("reading", ":read", reversed_chunks, "chunks of a document"),
            ("reading", ":read", up_to_the_first, "no chosen chunk"),
            ("reading", ":read", lambda answer: answer.update(chars=10**6), "over the budget"),
            ("reading", ":read", spaced, "over the budget"),
            ("reading", ":read", lambda answer: answer["left"].update(chunks=99), "chunks of a scope"),
            ("reading", ":read", lambda answer: answer["left"].update(documents=99), "chunks of a scope"),
            ("search", "/search", of_first(score=99.0), "results"),
            ("search", "/search", of_first(in_scope=False), "outside"),
            ("burst", "/search", of_first(in_scope=False), "in_scope"),
            ("burst", "/search", of_first(chunk_id=0), "outside"),
        ):
            found, asked = read(block, path, fault, 30 if fault in (blanked, up_to_the_first) else 4)
            assert found["wrong"][under] and scope_gate.failing(block, found, asked), (block, under, found)
        found, asked = read("facets", ":facet", lambda answer: answer.pop("basis"), 1)
        assert set(asked.broken) == asked.seconds.keys() - {"/status"}
        assert not any(found["wrong"].values()) and scope_gate.failing("reported", found, asked)


def test_a_refused_request_is_kept_with_its_code() -> None:
    refused = httpx.MockTransport(lambda _: httpx.Response(503, json={"error": {"code": "dependency_unavailable"}}))
    asked = scope_gate.Api(httpx.Client(base_url="http://api", transport=refused), "c")
    assert asked.ask("/chunks:facet", {"scope": {}}, "facet by x") is None
    assert asked.told()["failed"] == {"facet by x: dependency_unavailable": 1}
    right: dict[str, Any] = {"wrong": Counter()}
    assert scope_gate.failing("facets", right, asked) and not scope_gate.failing("timed", right, asked)


def test_a_scope_drawn_around_a_chunk_refers_to_what_the_chunk_belongs_to_or_mentions(url: str) -> None:
    m, rng = holding(url), random.Random(1)
    with connect(url) as admin:
        corpus = scopes.Corpus(admin, "c", m.r1)
        near = min(chunk for (kind, _), chunks in corpus.linked.items() if kind == "mention" for chunk in chunks)
        drawn = [scopes.drawn(corpus, ["none"], rng, 1, near)["all"][0] for _ in range(300)]
        of = [one for one in drawn if "in" in one or "mentions" in one and one.get("link") != "name"]
        assert len(of) > 50 and all(near in corpus.scope({"all": [one]})[0] for one in of)


def test_two_releases_are_compared_but_for_the_document_that_the_newer_names(url: str) -> None:
    holding(url)
    with connect(url) as admin, client(url, 200, 200) as api:
        api.headers.update(READER)
        gate = scope_gate.Gate(scope_gate.Api(api, "c"), admin, "c", 5)

        def compared(before: Any, after: Any) -> dict[str, Any]:
            gate.releases = release(before), release(after)
            return scope_gate.same(gate)

        def older(answer: dict[str, Any]) -> None:
            for result in answer["results"]:
                del result["document"]

        def untold(answer: dict[str, Any]) -> None:  # a release before the topics of a passage
            for result in answer["results"]:
                del result["topics"]

        def release(fault: Any) -> httpx.Client:
            return httpx.Client(base_url="http://api", transport=Altered(api, "/search", fault), headers=READER)

        alike = compared(lambda answer: None, lambda answer: None)["wrong"]  # both name it
        assert alike["no document"] == alike["lexical"] == 0
        found = compared(older, lambda answer: None)
        assert found["results"] and found["wrong"]["no document"] == found["wrong"]["lexical"] == 0
        assert found["wrong"]["another mode"] == 10  # this API has no gateway: `hybrid` and `bridge` fell back
        assert not gate.api.broken
        assert compared(older, lambda answer: answer["results"].pop())["wrong"]["lexical"] == 5
        assert compared(untold, lambda answer: None)["wrong"]["lexical"] == 0
        assert compared(older, older)["wrong"]["no document"] and gate.api.broken  # the contract asks for it


def test_the_marks_of_a_copy_are_dates_and_kinds_and_values_that_are_neither(url: str) -> None:
    holding(url)
    with connect(url) as admin:
        admin.execute(
            "INSERT INTO ingestion.documents (corpus_id, external_id, title, current_version)"
            " SELECT 'c', 'n' || g, 't', 1 FROM generate_series(1, 400) g"
        )
        [(own,)] = admin.execute(
            "SELECT count(*) FROM ingestion.documents WHERE corpus_id = 'c' AND metadata ?| ARRAY['date', 'kind']"
        ).fetchall()
        with pytest.raises(SystemExit, match=f"^{own} documents"):  # a corpus with keys of its own keeps them
            scope_gate.mark(admin, "c")
        admin.execute("UPDATE ingestion.documents SET metadata = metadata - 'date' - 'kind' WHERE corpus_id = 'c'")
        marked = scope_gate.mark(admin, "c")
        rows = admin.execute("SELECT metadata FROM ingestion.documents WHERE external_id LIKE 'n%'").fetchall()
    assert marked >= 400
    days = Counter(scopes.day(metadata) is not None if "date" in metadata else None for (metadata,) in rows)
    kinds = Counter(scopes.kind(metadata) is not None if "kind" in metadata else None for (metadata,) in rows)
    assert 150 < days[True] < 250 and 40 < days[False] < 120 and 190 < kinds[True] < 290 and 10 < kinds[False] < 70
