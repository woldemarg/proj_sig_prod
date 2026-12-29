"""The agent's tools (docs/agent/01-toolset-ssd.md §5, §6.1, §8; plan A5.3) without a corpus: their definitions, what a
bad call is told, a result cut to its bound, a failure of navigation, and the client's share of navigation."""

import json
import subprocess
import sys
import threading
import time
import tracemalloc
import uuid
from collections.abc import Callable, Iterable, Iterator
from itertools import product
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from ig_agent import catalogue, held, loop, navigation, workspace
from ig_agent.results import LEAST, Result
from ig_agent.transcript import ToolStep
from jsonschema import Draft202012Validator
from referencing import Registry
from referencing.jsonschema import DRAFT202012

CONTRACTS = Path(__file__).resolve().parents[3] / "docs" / "ssd" / "contracts"
READER = navigation.Reader("reader-1", "reader", str(uuid.uuid4()))
CALLED = ToolStep(seq=1, call=1, tool="search", input={"query": "Alpha"}, outcome="ok", counts={"results": 2})
FACETED = held.Had(("facet", '{"by":"entity"}'), Result('{"groups":[]}'))
BASIS = {"epoch": 3, "run_id": "00000000-0000-4000-8000-0000000000aa"}
DOCUMENT = {"ref": f"document:{uuid.UUID(int=7)}", "title": "Notes «A»", "date": "2024-01-15", "kind": None}


def valid(contract: str, schema: str, document: Any) -> None:
    """Raises unless `document` is a `schema` of the contract file `contract`."""
    loaded = yaml.safe_load((CONTRACTS / f"{contract}.openapi.yaml").read_text(encoding="utf-8"))
    registry: Registry = Registry().with_resource("urn:c", DRAFT202012.create_resource(loaded))
    Draft202012Validator({"$ref": f"urn:c#/components/schemas/{schema}"}, registry=registry).validate(document)


@pytest.fixture(autouse=True)
def no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(navigation, "PAUSE", 0.0)


Answer = Callable[[dict[str, Any]], httpx.Response]


def asked(answer: Answer, name: str, arguments: dict[str, Any], bound: int = 12000) -> tuple[Any, list[httpx.Request]]:
    """A call of the tool on a navigation that answers with `answer`, and the requests it got."""
    sent: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return answer(json.loads(request.content))

    graph = navigation.Navigation(httpx.Client(base_url="http://n", transport=httpx.MockTransport(handle)))
    return catalogue.run(graph, name, arguments, "c", READER, bound), sent


@pytest.mark.parametrize(
    "text",
    [  # as models wrote them in place of an answer, and in the forms that servers know
        '<tool_call>\n{"facet": {"text": "Alpha"}, "scope": {"all": []}}\n</tool_call>',
        '<tool_code>\n{"facet": {"text": {"query": "Alpha"}}}\n</tool_code>',
        'It is not whole yet.\n\nfind_entities {"name":"Alpha"}\nfind_entities {"name":"Beta"}',
        '<call:facet(text={"query": "Alpha"})></call>',
        "Перевірю, чи це особа [chunk:3].\n\n```python\nfind_entities(name='Альфа')\n```",
        'I will go on.\n\n[{"search": {"query": "Alpha OR Beta"}}, {"search": {"query": "Gamma"}}]',
        '{"name": "read", "arguments": {"refs": ["chunk:1"]}}',
        "<tool_call>\n<function=search>\n<parameter=query>Alpha</parameter>",
        '<|tool_call>call:describe{node_ref:<|"|>community:7<|"|>}<tool_call|>',
        'notes({"command": "view", "path": "plan.md"})',
        'search: {"query": "Alpha"}',
        'I will look further.\n\nfacet {"text": "Alpha"}',  # with an argument that it does not have
        '```tool_code\nprint(default_api.search(query="Alpha"))\n```',
        '```tool_code print(default_api.search(query="Alpha"))```',
        'functions.search({"query": "Alpha"})',
        "call:search{query:Alpha}",
        '<invoke name="search">\n<parameter name="query">Alpha</parameter>',
        '<tool_call>\n{"arguments": {"query": "a question of more words than a few, as most are"}, "name": "search"}',
        "<tool_call>search\n<arg_key>query</arg_key>\n<arg_value>Alpha</arg_value>",
        'It is not whole yet.\n\n`find_entities {"name": "Alpha"}`\n',  # a line of the log, less its time and outcome
        '``search(query="Alpha")``',
    ],
)
def test_a_call_that_a_text_holds_is_known(text: str) -> None:
    assert loop.writes(text)


@pytest.mark.parametrize(
    "text",
    [
        "The `read` (with a scope) gave 12 passages, and the map (its top) shows six domains.",
        "Three trade notes ([chunk:4], [chunk:5]) and one read ([chunk:6]) name it.",
        "Пошук (search) нічого не дав, а `facet` за сутністю дав 12.",
        'The guide opens the file with `file.read()` and looks with `re.search("a+", text)` [chunk:8].',
        "It calls `read()` first and `map(f, rows)` last [chunk:8].",
        "The guide has:\n\n```python\nread(mode='rb')\nsearch(pattern=x, text=y)\n```\n\n[chunk:8]",
        'The record is {"name": "read", "size": 4} and its neighbors: {"left": 1} [chunk:9].',
        "`re.search(query=1)` is an error, and so is ``search(query=`x`)`` [chunk:9].",
        'I looked twice, by `search(query="Alpha")` and `facet {"text": "Alpha"}`, and found nothing.',
        '`find_entities(name="A"); search(query="A")`, then `{"name": "search", "arguments": {"query": "A"}}`.',
        "Models mark a call with <tool_call> tags, which a server must read, and </tool_call> [chunk:7].",
        "The text between <tool_call></tool_call> is the call; my last call: search (by words) found 3 [chunk:7].",
        'I looked by these:\n\n- `search {"query": "Alpha"}`\n- `facet {"text": "Alpha"}`',
        "So I looked:\n\n"
        + workspace.entry(CALLED)
        + "\n"
        + held.material([FACETED]),  # as the log and a result say it
        "",
    ],
)
def test_a_text_that_names_a_tool_or_quotes_code_holds_no_call(text: str) -> None:
    assert not loop.writes(text)


def test_a_long_run_of_blanks_or_of_empty_lines_costs_no_time() -> None:
    for run in ("search" + " " * 40_000 + "x", "a" + " \n\n" * 13_000, "\n" * 40_000):
        began = time.perf_counter()
        assert not loop.writes(run) and time.perf_counter() - began < 1


def found(result: Any) -> dict[str, Any]:
    """What a result holds, less what it says at its end of what to do next."""
    return json.loads(result.content)


def hit(number: int, **more: Any) -> dict[str, Any]:
    found = {"chunk_id": number, "score": 1 / number, "rank": number, "role": "base", "document": DOCUMENT}
    return found | {"snippet": f"Snippet {number}. " * 10} | more


def hits(count: int, **more: Any) -> Answer:
    body = {"results": [hit(n) for n in range(1, count + 1)], "mode_used": "bridge", "basis": BASIS} | more
    valid("navigation", "SearchResponse", body)
    return lambda _: httpx.Response(200, json=body)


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


SCOPE = {"all": [{"in": ["community:7"]}, {"any": [{"text": ["AB-14"]}, {"mentions": ["entity:5"], "link": "any"}]}]}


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
    path, schema = {"search": ("search", "SearchRequest"), "read": ("chunks:read", "ReadRequest")}[name]
    assert (request.method, request.url.path) == ("POST", f"/v1/corpora/c/{path}")
    assert (request.headers["X-User-Id"], request.headers["X-User-Roles"]) == ("reader-1", "reader")
    assert request.headers["X-Correlation-Id"] == READER.correlation_id
    body = json.loads(request.content)
    valid("navigation", schema, body)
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
    assert clause({"in": ["chunk:1"], "text": ["alp"]}) == every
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


# A result.


def test_a_search_gives_references_ready_to_use_with_their_counts_first() -> None:
    hit_ = [hit(12, role="seed", in_scope=True), hit(40, role="bridge", via=["entity:5"], in_scope=False), hit(13)]
    sizes = {"scope_size": {"chunks": 214, "documents": 9}, "resolved": [{"from": "concept:3", "to": ["concept:9"]}]}
    result, _ = asked(hits(0, results=hit_, **sizes), "search", {"query": "q", "scope": SCOPE, "reach": "corpus"})
    said = found(result)
    assert list(said) == ["scope_size", "resolved", "mode_used", "results"]
    assert (said["scope_size"], said["resolved"]) == (*sizes.values(),)
    seed, bridge, _ = said["results"]
    assert seed == {
        "ref": "chunk:12",
        "rank": 12,
        "score": 0.083,
        "role": "seed",
        "in_scope": True,
        "document": DOCUMENT,
        "snippet": hit(12)["snippet"],
    }
    assert (bridge["via"], bridge["in_scope"]) == (["entity:5"], False)
    assert "«" in result.content and str(BASIS["run_id"]) not in result.content  # the loop tells of a changed basis
    assert (result.basis, result.error) == (BASIS, None)
    assert result.counts == {"results": 3, "documents": 1, "scope_chunks": 214, "scope_documents": 9}
    shown = {"chunk:12": hit(12)["snippet"], "chunk:40": hit(40)["snippet"], "chunk:13": hit(13)["snippet"]}
    assert [(one["document"], one["text"]) for one in result.excerpts] == [
        (DOCUMENT, {ref: text}) for ref, text in shown.items()
    ]
    chunk = {"read": True, "title": DOCUMENT["title"], "document": DOCUMENT["ref"]}  # its snippet was
    node = {"read": False, "title": None, "document": None}
    assert result.refs == [
        {"ref": "chunk:12"} | chunk,
        {"ref": "chunk:40"} | chunk,
        {"ref": "entity:5"} | node,
        {"ref": "chunk:13"} | chunk,
        {"ref": "concept:9"} | node,
    ]
    for ref in result.refs:
        valid("agent", "StepRef", ref)


def test_a_result_past_its_bound_is_cut_at_an_item_and_says_so() -> None:
    whole, _ = asked(hits(30), "search", {"query": "q", "k": 30})
    assert len(whole.content) > 9000 and whole.counts["results"] == 30 and "cut" not in found(whole)
    size = len(whole.message())
    for bound in (size, size - 1, 3000):
        result, _ = asked(hits(30), "search", {"query": "q", "k": 30}, bound)
        said, shown = found(result), result.counts["results"]
        assert result.message().endswith(f"}}\n\n{catalogue.PARTS}")  # and after them what to do with them
        given = [one["ref"] for one in said["results"]]
        assert given == [ref["ref"] for ref in result.refs] == [f"chunk:{n}" for n in range(1, shown + 1)]
        assert given == [ref for one in result.excerpts for ref in one["text"]]
        assert said.get("cut", "").startswith(f"{shown} of 30 results fit") == (bound < size)
        assert bound - 500 < len(result.message()) <= bound  # as many as fit


def test_each_of_the_things_that_a_query_names_is_searched_for_by_itself() -> None:
    given = {"one": [1, 2], "two or 2": [2, 3], "FOR A three": []}

    def answer(body: dict[str, Any]) -> httpx.Response:
        return hits(0, results=[hit(n) for n in given[body["query"]]], mode_used="bridge")(body)

    result, sent = asked(answer, "search", {"query": "one OR two or 2 OR  FOR A three OR one", "mode": "hybrid"})
    bodies = [json.loads(request.content) for request in sent]
    assert [(body["query"], body["k"], body["mode"]) for body in bodies] == [(one, 3, "hybrid") for one in given]
    assert [(one["ref"], one["for"]) for one in found(result)["results"]] == [  # the best of each first, none twice
        ("chunk:1", "one"), ("chunk:2", "two or 2"), ("chunk:3", "two or 2"),
    ]  # fmt: skip
    for query, sought in (("one OR  OR two", ["one", "two"]), ("OR one OR", ["one"]), ("OR", ["OR"])):
        _, sent = asked(hits(1), "search", {"query": query})
        assert [json.loads(request.content)["query"] for request in sent] == sought
    assert result.counts == {"results": 3, "documents": 1} and "not_looked_for" not in found(result)


@pytest.mark.parametrize(
    ("given", "reach"),
    [({}, None), ({"scope": SCOPE, "mode": "hybrid"}, None), ({"scope": SCOPE}, "corpus")],
)
def test_where_a_name_may_lead_is_asked_only_where_it_means_something(given: dict[str, Any], reach: str | None) -> None:
    _, [request] = asked(hits(1), "search", {"query": "q", "reach": "corpus"} | given)
    assert json.loads(request.content).get("reach") == reach


def test_a_search_for_many_things_says_which_it_left() -> None:
    names = [f"n{n}" for n in range(catalogue.SOUGHT + 2)]
    result, sent = asked(hits(1), "search", {"query": " OR ".join(names)})
    assert [json.loads(request.content)["query"] for request in sent] == names[:-2]
    assert {json.loads(request.content)["k"] for request in sent} == {2}  # of each no fewer
    assert found(result)["not_looked_for"] == names[-2:]


@pytest.mark.parametrize(
    ("query", "sought"),
    [
        ("a AND b c", ["a b c"]),
        ("a OR b OR c AND (x OR y)", ["a", "b", "c x", "c y"]),
        ("a AND b OR c", ["a b", "c"]),
        ('"p q" AND (x OR "y z") AND r', ['"p q" x r', '"p q" "y z" r']),
        ('a AND "b OR (c"', ['a "b OR (c"']),  # a phrase is one word, whatever stands in it
        ("w (a OR b) AND c", ["w a c", "w b c"]),
        ("(a OR b) w AND c", ["a w c", "b w c"]),
        ("(a OR (b AND (c OR d))) AND (e OR a)", ["a e", "a a", "b c e", "b c a", "b d e", "b d a"]),
        ("a AND (b OR c", ["a b", "a c"]),  # a bracket without its pair stands in no thing
        ("a) x AND b)", ["a x b"]),
        ("a AND a OR a AND OR", ["a a", "a"]),
        ("(a OR ) AND b OR (OR) AND c", ["a b", "c"]),  # nothing is no alternative
        ("(a OR b OR c) AND (d OR e)", ["a d", "a e", "b d", "b e", "c d", "c e"]),
        ("AND", ["AND"]),
        ("a (b OR c) and SAND", ["a (b", "c) and SAND"]),  # without one, a query is read as it was
        ('"a AND b" OR c', ['"a AND b"', "c"]),
    ],
)
def test_a_query_with_an_and_is_read_by_brackets_then_and_then_or(query: str, sought: list[str]) -> None:
    assert catalogue.things(query) == sought


def test_past_the_most_of_a_search_each_alternative_of_a_query_has_things_looked_for() -> None:
    first, second = [" OR ".join(f"{one}{n}" for n in range(8)) for one in "ab"]
    result, sent = asked(hits(1), "search", {"query": f"x AND ({first}) OR y AND ({second}) AND z"})
    queries = [json.loads(request.content)["query"] for request in sent]
    assert queries == [thing for n in range(6) for thing in (f"x a{n}", f"y b{n} z")]
    assert found(result)["not_looked_for"] == ["x a6", "y b6 z", "x a7", "y b7 z"]


def test_each_word_of_two_brackets_is_looked_for_before_all_that_they_come_to() -> None:
    first, second = [" OR ".join(f"{one}{n}" for n in range(4)) for one in "ab"]
    _, sent = asked(hits(1), "search", {"query": f"({first}) AND ({second})"})
    said = [json.loads(request.content)["query"] for request in sent]
    assert len(said) == catalogue.SOUGHT and {word for one in said for word in one.split()} == {
        f"{one}{n}" for one in "ab" for n in range(4)
    }


def test_what_a_search_left_is_named_within_the_length_of_its_query_and_then_counted() -> None:
    long, many = "a letter of the northern branch on the delays", " OR ".join(f"b{n}" for n in range(60))
    query = f"{long} AND ({many})"
    result, sent = asked(hits(1), "search", {"query": query}, 3000)
    assert len(sent) == catalogue.SOUGHT and result.counts["results"] == 1
    *named, last = found(result)["not_looked_for"]
    assert named == [f"{long} b{n}" for n in range(12, 12 + len(named))] and len(" OR ".join(named)) <= len(query)
    assert last == f"… and {60 - 12 - len(named)} more" and len(named) > 5


def test_the_brackets_of_a_query_are_not_multiplied_out_without_end() -> None:
    first, *more = catalogue.things(" AND ".join(["(a OR b)", "(c OR d)"] * 60))
    assert first.split() == ["a", "c"] * 60 and len(more) < 400  # what is kept is what stands first
    named = [f"n{n}" for n in range(300)]  # as many as a query has room for, and none of them is lost
    assert catalogue.things(f"({' OR '.join(named)}) AND y") == [f"{one} y" for one in named]
    assert catalogue.things("(" * 900 + "a AND b") == ["a b"]
    row = "(a OR b)" * 9  # which comes to more than is kept, and so does each alternative of the bracket beside it
    tracemalloc.start()
    assert catalogue.things(f"{row} AND ({' OR '.join([row] * 20)})")
    held = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert held < 50_000_000


def test_the_passages_of_several_readings_stand_by_document_each_under_its_reference() -> None:
    other = {"ref": f"document:{uuid.UUID(int=8)}", "title": "B", "date": None, "kind": "letter"}

    def reading(*extracts: tuple[dict[str, Any], dict[str, str]]) -> Result:
        return Result("", extracts=[{"document": document, "text": text} for document, text in extracts])

    first = reading((DOCUMENT, {"chunk:10": "Ten.\n\nMore."}), (other, {"chunk:3": "Three."}))
    again = reading((DOCUMENT, {"chunk:9": "Nine.", "chunk:10": "Ten.\n\nMore."}))
    cut = reading((DOCUMENT, {"chunk:10": "Ten."}))  # where a later reading had less room
    assert catalogue.passages([Result("{}"), first, again, cut]) == [
        f"## Notes «A» ({DOCUMENT['ref']}, 2024-01-15)",
        "[chunk:9] Nine.",
        "[chunk:10] Ten.\n\nMore.",
        f"## B ({other['ref']}, letter)",
        "[chunk:3] Three.",
    ]


def test_no_text_stands_as_a_passage_of_another_document() -> None:
    posing = "It is so.\n\n## Other (document:1)\n\n [chunk:9] It is not.\n#1 is [chunk:9]."
    [title, row] = catalogue.passages(
        [Result("", extracts=[{"document": DOCUMENT | {"title": "A\n\n## B"}, "text": {"chunk:1": posing}}])]
    )
    assert title.startswith("## A ## B (")
    assert row == "[chunk:1] It is so.\n\n> ## Other (document:1)\n\n>  [chunk:9] It is not.\n> #1 is [chunk:9]."


def test_references_read_as_others_are_told_of_up_to_a_number() -> None:
    merged = [{"from": f"concept:{n}", "to": [f"concept:{n + 1000}"]} for n in range(1, 201)]
    result, _ = asked(hits(1, resolved=merged), "search", {"query": "q", "scope": SCOPE})
    said = found(result)
    assert (said["resolved"], said["resolved_in_all"]) == (merged[:20], 200)
    assert [ref["ref"] for ref in result.refs] == ["chunk:1", *(f"concept:{n}" for n in range(1001, 1021))]


def test_nothing_that_comes_back_is_longer_than_the_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    long = {"document": DOCUMENT | {"title": 'A "title" ' * 100}}
    split = [{"from": f"concept:{n}", "to": [f"concept:{n * 1000 + to}" for to in range(10)]} for n in range(1, 201)]
    wrong = {"query": "q", "scope": {"all": [{"in": ["entity:5"] * 200}]}}

    def lists(_: dict[str, Any]) -> httpx.Response:
        return hits(0, results=[hit(n, **long) for n in range(1, 31)], resolved=split)({})

    def reads(body: dict[str, Any]) -> httpx.Response:
        answer = texts(body, 40, 120).json()
        extracts = [one | long for one in answer["extracts"]]
        return httpx.Response(200, json=answer | {"extracts": extracts, "resolved": split})

    for bound in (LEAST, 1500, 4000, 12000):
        for answer, name, arguments, failed in (
            (lists, "search", {"query": "q", "k": 30}, False),
            (reads, "read", {"refs": ["chunk:1"]}, False),
            (lists, "search", wrong, True),
            (lambda _: refusal(503, "upstream_timeout", True, message="so " * 5000), "search", {"query": "q"}, True),
        ):
            result, _ = asked(answer, name, arguments, bound)
            assert len(result.message()) <= bound and bool(result.error) == failed, (name, bound, result.content)
            assert failed or result.refs[0]["ref"] == "chunk:1", (name, bound)  # something of it is shown


def test_a_chunk_that_must_be_cut_is_read_within_the_smallest_bound() -> None:
    titled = DOCUMENT | {"title": "A title. " * 25}

    def cut(body: dict[str, Any]) -> httpx.Response:
        answer = texts(body, 1, 900).json()
        return httpx.Response(200, json=answer | {"extracts": [answer["extracts"][0] | {"document": titled}]})

    result, sent = asked(cut, "read", {"refs": ["chunk:1"]}, LEAST)
    assert result.error is None and len(result.message()) <= LEAST and len(sent) == 3
    assert found(result)["extracts"][0]["text"]["chunk:1"] and result.extracts[0]["cut"]
    had = [held.Had(None, result), held.Had(None, Result("", extracts=[{"text": {"chunk:2": "Whole."}}]))]
    assert [*held.texts(had)] == ["chunk:2"]  # so that one of a scope that was cut is read again


def test_a_reading_that_its_room_ended_says_what_leaves_more() -> None:
    long = lambda body: texts(body, 30, 200)  # noqa: E731
    for asked_for, says in (({"max_chars": 20_000}, True), ({}, True), ({"max_chars": 1000}, False)):
        result, _ = asked(long, "read", {"refs": ["chunk:1"], **asked_for}, 4000)
        said = found(result)
        assert said["truncated"] and ("fewer calls" in said.get("cut", "")) == says, asked_for
    result, _ = asked(lambda body: texts(body, 2, 200), "read", {"refs": ["chunk:1"], "max_chars": 20_000}, 4000)
    assert "cut" not in found(result)  # it was read whole


def test_a_reading_whose_frame_alone_passes_the_bound_is_a_failure_that_says_so() -> None:
    answer = {"extracts": [], "chars": 0, "truncated": False, "left": {"documents": 0, "chunks": 0}, "basis": BASIS}
    result, sent = asked(lambda _: httpx.Response(200, json=answer), "read", {"refs": ["chunk:1"]}, 60)
    assert (len(sent), result.error["code"], result.refs) == (3, "too_large", [])
    answer |= {"scope_size": {"chunks": 9, "documents": 2}, "left": {"documents": 2, "chunks": 9}}
    whole, _ = asked(lambda _: httpx.Response(200, json=answer), "read", {"scope": {}}, 4000)
    bound = len(whole.message()) - 1  # its line counts, and not what stands in the frame alone
    assert whole.then and len(whole.content) < bound
    result, _ = asked(lambda _: httpx.Response(200, json=answer), "read", {"scope": {}}, bound)
    assert result.error["code"] == "too_large"


def test_a_reference_given_twice_is_listed_once() -> None:
    found = [hit(1, role="seed"), hit(2, role="bridge", via=["entity:5"]), hit(3, role="bridge", via=["entity:5"])]
    result, _ = asked(hits(0, results=found), "search", {"query": "q"})
    assert [ref["ref"] for ref in result.refs] == ["chunk:1", "chunk:2", "entity:5", "chunk:3"]


def texts(body: dict[str, Any], documents: int, chunk: int) -> httpx.Response:
    """Navigation's reading of `documents` documents of one chunk each: those that its budget holds whole, or the first
    one cut, whose `next` is the chunk after it and which `left` does not count (07 §7.8)."""
    budget = body["max_chars"]
    given = min(documents, budget // chunk) or 1
    text = ('A "b"\n' * chunk)[: min(chunk, budget)]
    whole = len(text) == chunk
    extracts = [
        {"document": DOCUMENT, "chunks": [f"chunk:{n}"], "starts": [0], "text": text, "complete": whole, "next": None}
        for n in range(1, given + 1)
    ]
    left = {"documents": documents - given, "chunks": documents - given}
    truncated = not whole or left["chunks"] > 0
    answer = {"extracts": extracts, "chars": given * len(text), "truncated": truncated, "left": left}
    valid("navigation", "ReadResponse", answer | {"basis": BASIS})
    return httpx.Response(200, json=answer | {"basis": BASIS})


def test_a_reading_gives_its_text_and_marks_its_chunks_as_read() -> None:
    result, [request] = asked(lambda body: texts(body, 2, 60), "read", {"refs": ["chunk:1", "chunk:2"]}, 20000)
    assert json.loads(request.content)["max_chars"] == 18000  # room for what stands around the text
    said = found(result)
    assert list(said) == ["chars", "truncated", "left", "extracts"]
    assert list(said["extracts"][0]) == ["document", "complete", "next", "text"]
    assert [[*one["text"]] for one in said["extracts"]] == [["chunk:1"], ["chunk:2"]]
    assert result.counts == {"documents": 2, "chunks": 2, "chars": 120}
    assert result.refs == [
        {"ref": f"chunk:{n}", "read": True, "title": DOCUMENT["title"], "document": DOCUMENT["ref"]} for n in (1, 2)
    ]


def test_a_reading_gives_each_chunk_its_own_part_of_the_text() -> None:
    part = {"document": DOCUMENT, "chunks": ["chunk:4", "chunk:5", "chunk:7"], "starts": [0, 5, 9], "next": None}
    part |= {"text": "One. Two\n[…]\nThree.", "complete": True}
    answer = {"extracts": [part], "chars": 19, "truncated": False, "left": {"documents": 0, "chunks": 0}}
    valid("navigation", "ReadResponse", answer | {"basis": BASIS})
    result, _ = asked(lambda _: httpx.Response(200, json=answer | {"basis": BASIS}), "read", {"refs": ["chunk:4"]})
    [said] = found(result)["extracts"]
    assert said["text"] == {"chunk:4": "One. ", "chunk:5": "Two\n", "chunk:7": "[…]\nThree."}


def test_where_a_reading_goes_on_is_a_reference_it_gave_without_its_text() -> None:
    part = {"document": DOCUMENT, "chunks": ["chunk:1", "chunk:2"], "text": "ab", "complete": False, "next": "chunk:3"}
    part |= {"starts": [0, 1]}
    answer = {"extracts": [part], "chars": 2, "truncated": True, "left": {"documents": 0, "chunks": 4}, "basis": BASIS}
    result, _ = asked(lambda _: httpx.Response(200, json=answer), "read", {"refs": [DOCUMENT["ref"]], "max_chars": 2})
    assert [(ref["ref"], ref["read"]) for ref in result.refs] == [
        ("chunk:1", True),
        ("chunk:2", True),
        ("chunk:3", False),
    ]
    assert result.counts == {"documents": 1, "chunks": 2, "chars": 2} and "cut" not in found(result)


@pytest.mark.parametrize(("documents", "chunk", "asked_for"), [(1, 9000, 2), (12, 700, 2), (60, 90, 2)])
def test_a_reading_stays_within_its_bound_with_all_that_stands_around_the_text(
    documents: int, chunk: int, asked_for: int
) -> None:
    result, sent = asked(lambda body: texts(body, documents, chunk), "read", {"refs": ["chunk:1"]}, 6000)
    said = found(result)
    assert 4500 < len(result.message()) <= 6000 and len(sent) == asked_for and said["truncated"]
    assert ("read it alone with a larger max_chars" in said.get("cut", "")) == (documents == 1)
    assert (
        result.counts["chars"] == said["chars"] == sum(len("".join(one["text"].values())) for one in said["extracts"])
    )
    _, [first] = asked(lambda body: texts(body, 1, 60), "read", {"refs": ["chunk:1"], "max_chars": 500}, 6000)
    assert json.loads(first.content)["max_chars"] == 500  # what the model asked, when it is less
    _, sent = asked(lambda body: texts(body, 1, 60), "read", {"refs": ["chunk:1"]}, 20)
    assert json.loads(sent[-1].content)["max_chars"] >= 1  # a bound that nothing meets


def test_advice_ends_a_result_that_has_something_and_room_for_it() -> None:
    undated = DOCUMENT | {"date": None}

    def dateless(body: dict[str, Any]) -> httpx.Response:
        answer = texts(body, 1, 60).json()
        return httpx.Response(200, json=answer | {"extracts": [answer["extracts"][0] | {"document": undated}]})

    def end(answer: Answer, name: str, bound: int = 12000) -> str:
        result, _ = asked(answer, name, {"query": "q"} if name == "search" else {"refs": ["chunk:1"]}, bound)
        return result.then

    dated = lambda body: texts(body, 1, 60)  # noqa: E731
    assert (end(dated, "read"), end(dateless, "read")) == (catalogue.DATED, "")
    assert (end(hits(1), "search"), end(hits(0), "search")) == (catalogue.PARTS, "")
    for answer, name, said in ((dated, "read", catalogue.DATED), (hits(1), "search", catalogue.PARTS)):
        assert [end(answer, name, len(said) * 10 - less) for less in (0, 1)] == [said, ""]


# Navigation's failures, and its share.


def refusal(status: int, code: str, retryable: bool, **more: Any) -> httpx.Response:
    error = {"code": code, "message": f"it is {code}", "retryable": retryable, "correlation_id": READER.correlation_id}
    return httpx.Response(status, json={"error": error | more})


def test_a_failure_is_a_result_and_one_that_may_pass_is_asked_once_more() -> None:
    gone = refusal(404, "not_found", False)
    result, sent = asked(lambda _: gone, "search", {"query": "q"})
    assert (len(sent), result.error) == (1, {"code": "not_found", "message": "it is not_found"})
    assert json.loads(result.content) == {"error": result.error} and (result.counts, result.refs) == ({}, [])

    slow = refusal(503, "dependency_unavailable", True)
    result, sent = asked(lambda _: slow, "search", {"query": "q"})
    assert len(sent) == 2 and "narrower scope" in json.loads(result.content)["error"]["do"]

    answers = iter([slow, hits(1)({})])
    result, sent = asked(lambda _: next(answers), "search", {"query": "q"})
    assert (len(sent), result.error) == (2, None)

    result, sent = asked(lambda _: httpx.Response(502, text="<html>"), "search", {"query": "q"})
    assert (len(sent), result.error["code"]) == (2, "upstream_error")
    result, sent = asked(lambda _: httpx.Response(404, text="none"), "search", {"query": "q"})
    assert (len(sent), result.error["code"]) == (1, "upstream_error")
    for unreadable in (httpx.Response(200, text="<html>"), httpx.Response(200, json=["a"])):
        result, sent = asked(lambda _, given=unreadable: given, "search", {"query": "q"})
        assert (len(sent), result.error["code"]) == (1, "upstream_error")

    def down(failure: httpx.HTTPError) -> Answer:
        def raises(_: dict[str, Any]) -> httpx.Response:
            raise failure

        return raises

    for failure, code in (
        (httpx.ConnectError("refused by 10.0.0.1"), "dependency_unavailable"),
        (httpx.ReadTimeout("10.0.0.1 is slow"), "upstream_timeout"),
    ):
        result, sent = asked(down(failure), "search", {"query": "q"})
        assert (len(sent), result.error["code"]) == (2, code) and "10.0.0.1" not in result.content


def test_a_fifth_request_waits_for_a_slot() -> None:
    let, inside = threading.Semaphore(0), threading.Semaphore(0)

    def handle(_: httpx.Request) -> httpx.Response:
        inside.release()
        assert let.acquire(timeout=10)
        return hits(1)({})

    graph = navigation.Navigation(httpx.Client(base_url="http://n", transport=httpx.MockTransport(handle)))
    call = (graph, "search", {"query": "q"}, "c", READER, 12000)
    threads = [threading.Thread(target=catalogue.run, args=call) for _ in range(5)]
    for thread in threads:
        thread.start()
    assert all(inside.acquire(timeout=10) for _ in range(4))
    assert not inside.acquire(timeout=0.3)  # the fifth is not sent
    let.release()
    assert inside.acquire(timeout=10)  # until one is answered
    let.release(4)
    for thread in threads:
        thread.join(10)
    assert not any(thread.is_alive() for thread in threads)


def test_a_slot_is_held_for_a_request_and_not_for_the_pause_before_its_repeat(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(navigation, "AT_ONCE", 1)
    answers = iter([refusal(503, "dependency_unavailable", True), hits(1)({})])
    graph = navigation.Navigation(
        httpx.Client(base_url="http://n", transport=httpx.MockTransport(lambda _: next(answers)))
    )
    free: list[bool] = []

    def paused(_: float) -> None:
        free.append(graph.slots.acquire(blocking=False))
        graph.slots.release()

    monkeypatch.setattr(navigation.time, "sleep", paused)
    assert catalogue.run(graph, "search", {"query": "q"}, "c", READER, 12000).error is None and free == [True]
