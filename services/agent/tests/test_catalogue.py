"""The agent's tools (docs/agent/01-toolset-ssd.md §5, §6.1, §8; plan A5.3) without a corpus: their definitions, what a
reading of a scope says at its end, and what a bad call is told. What a result holds is `test_catalogue_results`."""

import json
import subprocess
import sys
import uuid
from collections.abc import Callable, Iterable, Iterator
from itertools import product
from typing import Any

import httpx
import pytest
from cataloguetest import BASIS, DOCUMENT, READER, SCOPE, asked, found, hits, refusal, texts, valid
from ig_agent import catalogue, held, navigation
from ig_agent.results import Result
from jsonschema import Draft202012Validator


@pytest.fixture(autouse=True)
def no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(navigation, "PAUSE", 0.0)


# The definitions.


def test_the_catalogue_imports_nothing_of_the_loop() -> None:  # criterion 9
    script = "import sys, ig_agent.catalogue; print(*(m for m in sys.modules if m.partition('.')[0] in {names}))"
    names = {"ig_agent", "langgraph", "langchain_core"}
    said = subprocess.run(
        [sys.executable, "-c", script.format(names=names)], capture_output=True, text=True, check=True
    )
    assert set(said.stdout.split()) == {
        "ig_agent",
        "ig_agent.catalogue",
        "ig_agent.navigation",
        "ig_agent.nodes",
        "ig_agent.results",
        "ig_agent.transcript",  # the shapes that a turn is kept in, and nothing that runs one
    }


def keys(schema: Any) -> Iterator[str]:
    """Every property name of a JSON schema, nested ones too."""
    if isinstance(schema, dict):
        yield from schema.get("properties", {})
        for value in schema.values():
            yield from keys(value)
    elif isinstance(schema, list):
        for value in schema:
            yield from keys(value)


def test_each_definition_is_the_gateway_s_and_names_no_corpus_and_no_reader() -> None:
    tools = catalogue.definitions(["search", "read"])
    assert [tool["function"]["name"] for tool in tools] == ["search", "read"]
    for tool in tools:
        valid("llm-gateway", "Tool", tool)
        function = tool["function"]
        Draft202012Validator.check_schema(function["parameters"])
        assert function["strict"] is False  # it takes a scope (Runtime §6.3)
        held = set(keys(function["parameters"]))
        assert not {name for name in held if "corpus" in name or "user" in name or "role" in name}
        written = json.dumps(function["parameters"])
        assert not any(word in written for word in ("title", "null", "oneOf"))


def test_the_grammar_of_a_scope_stands_once_in_a_request_with_what_each_clause_means() -> None:
    first, second = (tool["function"]["parameters"] for tool in catalogue.definitions(["search", "read"]))
    [alone] = catalogue.definitions(["read"])
    for whole in (first, alone["function"]["parameters"]):
        assert {"all", "in", "mentions", "text", "dated", "kind", "any", "not"} <= set(keys(whole))
        assert all(form.get("description") for name, form in whole["$defs"].items() if name != "DateRange")
    told = second["properties"]["scope"]
    assert "$defs" not in second and told["type"] == "object"
    such = told["description"].partition("Written as in `search`: ")[2]  # and one as an example
    assert catalogue.Read(scope=json.loads(such)).model_dump(by_alias=True)["scope"]["all"][0]["mentions"]
    Draft202012Validator(second).validate({"scope": SCOPE})


@pytest.mark.parametrize(
    ("name", "arguments", "filled"),
    [
        ("search", {"query": "What is said?"}, {"mode": "bridge", "k": 10}),
        ("search", {"query": "q", "mode": "bridge", "scope": SCOPE, "reach": "corpus", "k": 5}, {}),
        ("read", {"refs": ["chunk:12", DOCUMENT["ref"]], "max_chars": 90}, {"around": 3}),
        ("read", {"refs": [DOCUMENT["ref"]], "scope": SCOPE, "from": "chunk:3", "around": 1}, {"max_chars": 10800}),
        ("read", {"refs": ["chunk:12"], "around": 0, "max_chars": 90}, {}),
        ("read", {"scope": SCOPE, "max_chars": 90}, {"around": 0}),
    ],
)
def test_a_call_is_one_request_of_navigation_with_the_reader_s_identity(
    name: str, arguments: dict[str, Any], filled: dict[str, Any]
) -> None:
    [tool] = catalogue.definitions([name])
    Draft202012Validator(tool["function"]["parameters"]).validate(arguments)
    empty = {"extracts": [], "chars": 0, "truncated": False, "left": {"documents": 0, "chunks": 0}, "basis": BASIS}
    empty |= {"results": [], "mode_used": "bridge"}
    result, [request] = asked(lambda _: httpx.Response(200, json=empty), name, arguments)
    assert result.error is None
    path, schema = {"search": ("search:batch", "SearchBatchRequest"), "read": ("chunks:read", "ReadRequest")}[name]
    assert (request.method, request.url.path) == ("POST", f"/v1/corpora/c/{path}")
    assert (request.headers["X-User-Id"], request.headers["X-User-Roles"]) == ("reader-1", "reader")
    assert request.headers["X-Correlation-Id"] == READER.correlation_id
    body = json.loads(request.content)
    valid("navigation", schema, body)
    if name == "search":  # its one thing, as the only question of the request
        arguments = {key: value for key, value in arguments.items() if key != "query"} | {
            "queries": [arguments["query"]]
        }
    assert body == arguments | filled


# What a reading of a scope says at its end.


def test_a_scope_that_does_not_fit_says_how_it_is_read_on() -> None:
    def said(
        left: int, had: list[str], given: dict[str, Any], bound: int = 12000, full: int = 0
    ) -> tuple[str, dict[str, Any]]:
        def answer(body: dict[str, Any]) -> httpx.Response:
            valid("navigation", "ReadRequest", body)
            texts = [] if left < 0 else ["t" * min(300, body["max_chars"] // 2)] * 2
            one = {"document": DOCUMENT, "complete": True, "next": None, "starts": [0]}
            parts = [one | {"chunks": [f"chunk:{n}"], "text": text} for n, text in enumerate(texts, 1)]
            found = {"extracts": parts, "chars": sum(map(len, texts)), "truncated": left > 0, "basis": BASIS}
            found |= {"scope_size": {"chunks": len(parts) + max(left, 0), "documents": 1}, "resolved": []}
            return httpx.Response(200, json=found | {"left": {"documents": max(left, 0), "chunks": max(left, 0)}})

        sent = list[httpx.Request]()
        transport = httpx.MockTransport(lambda request: sent.append(request) or answer(json.loads(request.content)))
        graph = navigation.Navigation(httpx.Client(base_url="http://n", transport=transport))
        result = catalogue.run(graph, "read", given, "c", READER, bound, had=had, full=full)
        assert len(result.message()) <= bound and not result.error
        assert result.counts.get("left", 0) == (max(left, 0) if "refs" not in given else 0)  # of a scope alone
        return result.then, json.loads(sent[0].content)

    scope = {"all": [{"text": ["one"]}]}
    assert said(0, [], {"scope": scope})[0] == catalogue.DATED
    assert said(8, [], {"scope": scope})[0] == catalogue.ONWARD.format(left=8)
    assert said(8, [], {"scope": scope}, 1000)[0] == catalogue.ONWARD.format(left=8)
    assert said(9, [], {"scope": scope})[0] == catalogue.MANY.format(left=9)  # more than four times what it gave
    # or, of a call that shares its step, than it would have given alone
    assert said(32, [], {"scope": scope}, 3000, 12000)[0] == catalogue.ONWARD.format(left=32)
    assert said(33, [], {"scope": scope}, 3000, 12000)[0] == catalogue.MANY.format(left=33)
    assert said(-1, ["chunk:1"], {"scope": scope})[0] == ""  # a scope that holds nothing has nothing above either
    assert said(-1, [], {"scope": scope})[0] == ""
    end, sent = said(8, ["chunk:1"], {"refs": ["chunk:1"], "scope": scope})
    assert end == catalogue.DATED and sent["scope"] == {"all": [{"text": ["one"]}]} and sent["max_chars"] == 10800
    above = [f"chunk:{n}" for n in range(1, 2001)]  # more than the clauses of a scope name
    end, sent = said(8, above, {"scope": scope})
    clauses = sent["scope"]["all"]
    assert len(clauses) == 8 and [ref for one in clauses[1:] for ref in one["not"]["in"]] == above[:1400]
    assert end == catalogue.MANY.format(left=8)  # the same call would give the same again
    assert said(8, above[:1400], {"scope": scope})[0] == catalogue.ONWARD.format(left=8)


def read_with(
    answer: Callable[[dict[str, Any]], httpx.Response], had: list[str], bound: int = 12000, **given: Any
) -> tuple[Result, list[dict[str, Any]]]:
    """A reading beside what a context `had`, and the bodies that navigation was sent."""
    sent = list[dict[str, Any]]()

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return answer(sent[-1])

    graph = navigation.Navigation(httpx.Client(base_url="http://n", transport=httpx.MockTransport(handle)))
    return catalogue.run(graph, "read", given, "c", READER, bound, had=had), sent


def test_a_scope_is_read_on_past_what_was_retired_since_it_was_read() -> None:
    def retired(body: dict[str, Any]) -> httpx.Response:
        if lost := [ref for ref in ("chunk:7", "chunk:9") if ref in json.dumps(body)]:
            error = {"code": "not_found", "message": f"no node '{lost[0]}'.", "retryable": False}
            return httpx.Response(404, json={"error": error | {"details": {"refs": lost}}})
        return texts(body, 1, 60)

    one = {"all": [{"text": ["one"]}]}
    result, sent = read_with(retired, ["chunk:7", "chunk:8", "chunk:9"], scope=one)
    above = [body["scope"]["all"][1]["not"]["in"] for body in sent]
    assert not result.error and above == [["chunk:7", "chunk:8", "chunk:9"], ["chunk:8"]]
    result, sent = read_with(retired, ["chunk:7"], scope=one)
    assert not result.error and [len(body["scope"]["all"]) for body in sent] == [2, 1]
    result, sent = read_with(retired, ["chunk:8"], scope={"all": [{"in": ["chunk:9"]}]})
    assert result.error and result.error["code"] == "not_found" and len(sent) == 1  # of the scope itself


def all_read(body: dict[str, Any], documents: int = 2, **of: Any) -> httpx.Response:
    """Navigation's reading of a scope of `documents` passages, each of a document of its own, all of which the context
    holds: as it is asked they come, and less them nothing does."""
    if not documents or any("not" in clause for clause in body["scope"]["all"]):
        nothing = {"extracts": [], "chars": 0, "truncated": False, "left": {"documents": 0, "chunks": 0}}
        return httpx.Response(200, json=nothing | {"scope_size": {"chunks": 0, "documents": 0}, "basis": BASIS})
    answer = json.loads(texts(body, documents, 60).text)
    for n, one in enumerate(answer["extracts"], 1):
        one["document"] = DOCUMENT | {"ref": f"document:{uuid.UUID(int=n)}"} | of
    return httpx.Response(200, json=answer | {"scope_size": {"chunks": documents, "documents": documents}})


def test_a_scope_whose_passages_all_stand_above_says_its_size_and_names_them() -> None:
    result, sent = read_with(all_read, ["chunk:1", "chunk:2", "chunk:7"], scope=SCOPE)
    assert [len(body["scope"]["all"]) for body in sent] == [3, 2]  # less what stands above, then as it was asked
    assert sent[1]["scope"] == SCOPE and sent[1]["max_chars"] == sent[0]["max_chars"] == 10800
    first, second = (DOCUMENT | {"ref": f"document:{uuid.UUID(int=n)}"} for n in (1, 2))
    assert found(result) == {
        "scope_size": {"chunks": 2, "documents": 2},
        "already_read": [{"document": first, "chunks": ["chunk:1"]}, {"document": second, "chunks": ["chunk:2"]}],
    }
    assert result.then == f"{catalogue.READ_ALL.format(chunks=2)} {catalogue.DATED}"
    # and no zero among its counts, which reads as nothing
    assert result.counts == {"scope_chunks": 2, "scope_documents": 2, "already_read": 2}
    assert [(one["ref"], one["read"]) for one in result.refs] == [("chunk:1", False), ("chunk:2", False)]
    assert not result.extracts and result.more_from is None and not result.error  # no text a second time
    for above, requests in ((["chunk:1"], 2), ([], 1)):  # a scope that holds nothing, and a context that does
        nothing, sent = read_with(lambda body: all_read(body, 0), above, scope=SCOPE)
        assert len(sent) == requests and found(nothing)["scope_size"]["chunks"] == 0
        assert "already_read" not in found(nothing) and not nothing.then
    undated, _ = read_with(lambda body: all_read(body, date=None), ["chunk:1", "chunk:2"], scope=SCOPE)
    assert undated.then == catalogue.READ_ALL.format(chunks=2)  # nothing of which is the newer
    _, sent = read_with(all_read, ["chunk:1", "chunk:2"], scope=SCOPE, around=2)
    assert [body["around"] for body in sent] == [2, 0]  # what stands around them may not have been read


def test_what_stands_above_of_a_scope_keeps_to_its_room_and_says_what_it_does_not_list() -> None:
    above = [f"chunk:{n}" for n in range(1, 101)]
    whole, _ = read_with(lambda body: all_read(body, 30), above, scope=SCOPE)
    assert len(found(whole)["already_read"]) == 30 and whole.counts["already_read"] == 30
    long, _ = read_with(lambda body: all_read(body, 1, title="T" * 300), above, scope=SCOPE)
    assert found(long)["already_read"][0]["document"]["title"] == "T" * 199 + "…"
    small, _ = read_with(lambda body: all_read(body, 100), above, 2000, scope=SCOPE)
    said = found(small)  # navigation gave what a reading of this room holds, and not all of that fits beside its frame
    assert len(small.message()) <= 2000 and said["scope_size"]["chunks"] == small.counts["already_read"] == 100
    assert "left" not in said  # none of them is
    assert 0 < len(said["already_read"]) == len(small.refs) < 30
    assert said["cut"].endswith(f"of 30 already_read fit: {catalogue.ABOVE}")
    assert small.then == catalogue.READ_ALL.format(chunks=100)


def test_the_passages_of_a_document_that_stand_above_are_listed_under_it() -> None:
    def of_one(body: dict[str, Any]) -> httpx.Response:
        answer = json.loads(all_read(body).text)
        if answer["extracts"]:
            answer["extracts"] = [answer["extracts"][0] | {"chunks": ["chunk:1", "chunk:2"]}]
        return httpx.Response(200, json=answer)

    result, _ = read_with(of_one, ["chunk:1", "chunk:2"], scope=SCOPE)
    assert [one["chunks"] for one in found(result)["already_read"]] == [["chunk:1", "chunk:2"]]
    assert [one["ref"] for one in result.refs] == ["chunk:1", "chunk:2"]


def test_a_passage_that_has_no_room_beside_what_stands_before_it_is_read_alone() -> None:
    def before(body: dict[str, Any]) -> httpx.Response:
        first = "chunk:5" if body["around"] else "chunk:8"
        return httpx.Response(200, json=json.loads(texts(body, 1, 60).text.replace("chunk:1", first)))

    result, sent = read_with(before, [], refs=["chunk:8"])
    assert result.chunks() == ["chunk:8"] and [body["around"] for body in sent] == [3, 0]
    for given in ({"refs": ["chunk:8"], "around": 2}, {"refs": [DOCUMENT["ref"]]}, {"refs": ["chunk:5"]}):
        assert len(read_with(before, [], **given)[1]) == 1  # as it was asked, a document, and one that came


def test_what_was_asked_for_and_had_no_room_is_named_as_not_read() -> None:
    result, _ = read_with(lambda body: texts(body, 1, 60), [], refs=["chunk:1", "chunk:30", DOCUMENT["ref"]])
    assert [(one["ref"], one["read"]) for one in result.refs][-1] == ("chunk:30", False)
    assert "not read chunk:30, which" in held.repeated(result, held.texts([held.Had(None, result)]), 1_000).content


def test_a_result_says_from_which_room_the_same_call_gives_more() -> None:
    assert asked(hits(3), "search", {"query": "q"})[0].more_from is None
    assert asked(hits(30), "search", {"query": "q"}, 3000)[0].more_from == 3001
    whole, cut = (
        asked(lambda body: texts(body, 30, 600), "read", {"refs": ["chunk:1"]}, room) for room in (60000, 2000)
    )
    assert (whole[0].more_from, cut[0].more_from) == (None, 2001)
    asks = {"refs": ["chunk:1"], "max_chars": 1200}  # which is what the model asked for, whatever the room
    assert asked(lambda body: texts(body, 30, 600), "read", asks, 12000)[0].more_from is None
    [cut, _] = asked(lambda body: texts(body, 1, 600), "read", asks | {"max_chars": 100}, 12000)
    assert "cut" in found(cut) and cut.more_from is None
    assert read_with(lambda body: texts(body, 99, 600), [], scope=SCOPE)[0].more_from == 0  # it goes on


# What a bad call is told.


def test_a_call_that_breaks_the_schema_is_told_the_field_and_what_it_takes() -> None:
    def told(name: str, arguments: dict[str, Any]) -> str:
        result, sent = asked(hits(1), name, arguments)
        assert not sent and result.error["code"] == "invalid_arguments" and not result.refs
        assert json.loads(result.content)["error"]["message"] == result.error["message"]
        return str(result.error["message"])

    assert told("search", {}) == "query: Field required"
    assert told("search", {"query": "q", "k": 101}) == "k: Input should be less than or equal to 100"
    assert told("search", {"quary": "q", "query": "q"}).startswith("quary: Extra inputs are not permitted")
    assert told("search", {"query": "a\0"}).startswith("query: ")
    assert told("search", ["q"]) == "the arguments: should be an object"

    def scope(value: Any) -> str:
        said, _, form = told("search", {"query": "q", "scope": value}).rpartition("; ")
        assert form == catalogue.FORM
        return said

    def clause(value: Any) -> str:
        return scope({"all": [{"in": ["chunk:1"]}, value]})

    assert scope([{"in": ["chunk:1"]}]) == "scope: should be an object"
    assert scope({"in": ["entity:5"]}).startswith("scope.all[0].in[0]: should be a reference")
    assert scope({"all": [], "not": {"in": ["chunk:1"]}}) == "scope.not: Extra inputs are not permitted"
    assert clause({"in": ["entity:5"]}).endswith("gave it: chunk:<id>, concept:<id>, community:<id>, document:<id>")
    assert clause({"mentions": ["entity:5"], "link": "all"}).startswith("scope.all[1].link: Input should be 'mention'")
    assert clause({"in": ["chunk:1"], "link": "any"}) == "scope.all[1].link: Extra inputs are not permitted"
    assert clause({"dated": "2024-01-01"}) == "scope.all[1].dated: should be an object"

    def takes(place: str, keys: str) -> str:
        return f"{place}: takes one of the keys {keys}, each in a clause of its own"

    every = takes("scope.all[1]", "in, mentions, text, dated, kind, any, not")
    assert clause({"about": ["chunk:1"]}) == clause("chunk:1") == every
    assert clause({"mentions": ["entity:5"], "text": ["alp"], "within": "document"}) == every
    assert clause({"any": [{"text": ["alp"]}, {"kind": ["k"]}]}) == takes("scope.all[1].any[1]", "in, mentions, text")
    assert clause({"not": {"dated": {}}}) == takes("scope.all[1].not", "in, mentions, text, kind")


def test_a_clause_by_itself_is_the_scope_that_holds_it() -> None:
    clause = {"mentions": ["entity:5"], "link": "any"}
    given = {"search": {"query": "q"}, "find_entities": {"name": "n"}, "facet": {"by": "document"}, "read": {}}
    assert given.keys() == {name for name, tool in catalogue.TOOLS.items() if "scope" in tool.arguments.model_fields}
    for name, more in given.items():
        alone, held, whole = (
            catalogue.TOOLS[name].arguments.model_validate(more | {"scope": scope})
            for scope in (clause, {"all": [clause]}, {})
        )
        assert alone == held != whole, name


AB, CHUNK, FIVE = {"text": ["AB-14"]}, {"in": ["chunk:1"]}, {"mentions": ["entity:5"], "link": "any"}
WIDE = {"within": "document"}


def words(*clauses: Iterable[str], **beside: str) -> list[dict[str, Any]]:
    return [{"text": list(items), **beside} for items in clauses]


@pytest.mark.parametrize(
    ("written", "meant"),
    [
        ({"scope": {"all": [{"text": {"text": ["AB-14"]}}]}}, {"scope": {"all": [AB]}}),  # its own key once more
        ({"scope": {"all": [CHUNK, {"mentions": FIVE}]}}, {"scope": {"all": [CHUNK, FIVE]}}),
        ({"scope": {"mentions": {"mentions": ["entity:5"]}, "link": "any"}}, {"scope": {"all": [FIVE]}}),
        ({"scope": {"all": [{"any": {"any": [AB, CHUNK]}}]}}, {"scope": {"all": [{"any": [AB, CHUNK]}]}}),
        ({"scope": {"all": {"all": [AB]}}}, {"scope": {"all": [AB]}}),
        ({"scope": {"all": [{"in": [CHUNK, "chunk:3"]}]}}, {"scope": {"all": [{"in": ["chunk:1", "chunk:3"]}]}}),
        ({"scope": {"all": [{"in": [{"ref": "chunk:1", "rank": 1}]}]}}, {"scope": {"all": [CHUNK]}}),  # a result's item
        ({"scope": {"all": [{"in": [{"ref": "chunk:3", "in": "chunk:1"}]}]}}, {"scope": {"all": [CHUNK]}}),
        ({"scope": {"mentions": [{"mentions": [{"ref": "entity:5"}]}], "link": "any"}}, {"scope": {"all": [FIVE]}}),
        ({"scope": {"all": [{"mentions": [FIVE]}]}}, {"scope": {"all": [FIVE]}}),  # with what stands beside it there
        ({"scope": {"all": [{"text": [AB | WIDE]}]}}, {"scope": {"all": [AB | WIDE]}}),
        ({"scope": {"all": [{"mentions": [FIVE, FIVE], "link": "any"}]}},
         {"scope": {"all": [{"mentions": ["entity:5"] * 2, "link": "any"}]}}),
        ({"scope": {"all": [{"in": [["chunk:1"], "chunk:3"]}]}}, {"scope": {"all": [{"in": ["chunk:1", "chunk:3"]}]}}),
        ({"scope": {"all": AB}}, {"scope": {"all": [AB]}}),  # one for a list
        ({"scope": {"all": [CHUNK, {"text": "AB-14"} | FIVE]}}, {"scope": {"all": [CHUNK, FIVE, AB]}}),  # several forms
        ({"scope": {"all": [{"text": ["old gate"]} | FIVE]}}, {"scope": {"all": [FIVE, *words(["old"], ["gate"])]}}),
        ({"scope": {"all": [{"text": "AB-14"}]}}, {"scope": {"all": [AB]}}),
        ({"scope": {"all": [{"text": ["text"]}]}}, {"scope": {"all": [{"text": ["text"]}]}}),  # a word that is its key
        ({"scope": json.dumps({"all": [AB]})}, {"scope": {"all": [AB]}}),  # JSON as a text
        ({"scope": {"all": json.dumps([AB])}}, {"scope": {"all": [AB]}}),
        ({"scope": {"all": [{"text": '["AB-14"]'}]}}, {"scope": {"all": [AB]}}),
        ({"scope": {"all": [{}, AB, {"k": 5}]}, "k": 5}, {"scope": {"all": [AB]}, "k": 5}),  # clauses that ask no more
        ({"scope": {"all": [{"text": ["annual report"]}]}}, {"scope": {"all": words(["annu"], ["repo"])}}),
        ({"scope": {"text": "annual report"} | WIDE}, {"scope": {"all": words(["annu"], ["repo"], **WIDE)}}),
        ({"scope": {"all": [{"text": ["AB-14", "annual report"]}]}},  # it, or both of them
         {"scope": {"all": words(["AB-14", "annu"], ["AB-14", "repo"])}}),
        ({"scope": {"all": [{"text": ["annual report", "the old gate"]}]}},
         {"scope": {"all": words(*product(["annu", "repo"], ["the", "old", "gate"]))}}),
        ({"scope": {"all": [{"text": ["annual report"]}, {"in": [{"ref": "chunk:1"}]}, AB]}},
         {"scope": {"all": [*words(["annu"], ["repo"]), CHUNK, AB]}}),
        ({"scope": {"text": "House of Glass"}}, {"scope": {"all": words(["Hous"], ["Glas"])}}),  # but its small words
        ({"scope": {"text": "синій м'яч"}}, {"scope": {"all": words(["сині"], ["м'яч"])}}),
        ({"scope": {"all": [{"text": ["annual report"]}, *[AB] * 5]}},  # one clause more has room
         {"scope": {"all": [*words(["annu"], ["repo"]), *[AB] * 5]}}),
    ],
)  # fmt: skip
def test_a_call_whose_meaning_is_plain_is_understood_whatever_its_shape(written: Any, meant: Any) -> None:
    before = json.dumps(written)
    (_, [sent]), (_, [right]) = (asked(hits(1), "search", {"query": "q"} | given) for given in (written, meant))
    assert json.loads(sent.content) == json.loads(right.content) and json.dumps(written) == before


@pytest.mark.parametrize(
    "scope",
    [
        {"all": [{"not": {"not": AB}}]},  # which is not its opposite
        {"all": [{"text": {"mentions": ["entity:5"]}}]},
        {"all": [{"text": [{"mentions": ["entity:5"]}]}]},
        {"all": None},
        {"all": [{"in": ["entity:5"]}]},
        {"all": [{"k": 5}]},  # which the call does not say beside it
        {"all": [{"any": [CHUNK, {"text": ["annual report"]}]}]},
        {"all": [{"not": {"text": ["annual report"]}}]},
        {"all": [{"query": "another"}]},  # or says otherwise
        "the whole of it",
        "[1]",
        "[" * 100_000,
        {"all": [{"mentions": {"mentions": ["entity:5"], "link": "any"}, "link": "mention"}]},  # two meanings
        {"all": [{"mentions": [FIVE], "link": "mention"}]},
        {"all": [{"mentions": [FIVE, FIVE | {"link": "name"}]}]},
        json.dumps({"all": [{"text": [["a"]] * 2}]} | {"any": []}),
    ],
)
def test_a_call_whose_meaning_is_not_plain_is_refused(scope: Any) -> None:
    result, sent = asked(hits(1), "search", {"query": "q", "scope": scope})
    assert result.error["code"] == "invalid_arguments" and not sent


@pytest.mark.parametrize(
    "items",
    [
        ["what the annual report says"],  # a sentence
        ["to be"],  # no word that a scope asks for
        ["old gate"] * 3,  # as many clauses as a scope holds, so that it could not be read on
        ["the old north gate"] * 20,
        ["Phase 2"],  # without its number it is any of them
        ["Plan B"],
        ["AB 14.02"],
        ["pump OR valve"],  # any of them, and not each
        ["pump, valve"],
        ["pump; valve"],
    ],
)
def test_words_that_make_no_clauses_are_refused_as_they_were_sent(items: list[str]) -> None:
    result, sent = asked(hits(1), "search", {"query": "q", "scope": {"text": items}})
    assert result.error["message"].startswith("scope.all[0].text[0]: should be one word, without a space; ")
    assert not sent


@pytest.mark.parametrize(
    ("clauses", "told"),
    [
        ([{"text": ["annual report", "of"]}], ["text[0]: should be one word", "text[1]: String should have at least"]),
        ([{"text": ["annual report"], "within": "page"}], ["text[0]: should be one word", "within: "]),
        ([*[AB] * 6, {"text": ["annual report"]}], ["scope.all[6].text[0]: should be one word"]),  # no room to read on
        ([*[AB] * 7, {"text": ["annual report"]}], ["scope.all[7].text[0]: should be one word"]),  # not nine
    ],
)
def test_a_name_beside_what_is_wrong_is_told_of_as_it_was_sent(clauses: list[Any], told: list[str]) -> None:
    result, sent = asked(hits(1), "search", {"query": "q", "scope": {"all": clauses}})
    said = result.error["message"]
    assert not sent and said.count("scope.all[") == len(told) and all(one in said for one in told)


def test_what_a_failure_says_is_short_whatever_was_wrong() -> None:
    result, _ = asked(hits(1), "search", {"query": "q", "scope": {"all": [{"in": ["entity:5"] * 200}]}})
    assert result.error["message"].count("should be a reference") == 3 and "; and 197 more; " in result.error["message"]
    result, _ = asked(hits(1), "search", {"query": "q", "x" * 5000: 1})
    assert len(result.message()) < 300
    result, _ = asked(lambda _: refusal(404, "not_found", False, message="no " * 5000), "search", {"query": "q"})
    assert len(result.message()) < 1100
