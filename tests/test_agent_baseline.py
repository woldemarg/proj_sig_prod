"""The two baselines of the agent's gate (ig_agent/baseline.py; docs/agent/05-reference-flows.md §7.2), on recorded
answers of navigation and a model by script: what each asks, in which order, and what is kept of its answer."""

import io
import json
import re
from typing import Any

import pytest
from agenttest import BASIS, DOCUMENT, SHIPPED, Model, extract, found, graph, says, valid
from ig_agent import baseline, navigation, prompt
from ig_common.http import ApiError
from ig_common.worker import JobFailed

ASKED = {"id": "q-1", "question": "Who keeps A?"}


def entity(number: int, match: str) -> dict[str, Any]:
    """As `entities:search` lists them: by the match, then by the mentions."""
    one = {"ref": f"entity:{number}", "name": f"Name {number}", "label": "organization", "match": match, "chunks": None}
    return one | {
        "mention_degree": 9,
        "name_degree": 9,
        "anchor_status": "pending",
        "status": "active",
        "redirect": None,
    }


def topic(number: int) -> dict[str, Any]:
    one = {"ref": f"concept:{number}", "title": None, "top_terms": ["one"], "size": 5, "score": 0.5}
    return one | {"community": None, "domain": None, "concepts": None}


def turned(
    model: Model, entities: list[dict[str, Any]] | None = None, hits: int = 2, room: int = 100, **asked: Any
) -> tuple[dict[str, Any], list[tuple[str, Any]]]:
    """The baseline's turn, and what navigation was asked: it reads at most `room` chunks at once."""
    sent = list[tuple[str, Any]]()

    def answer(path: str, body: dict[str, Any]) -> dict[str, Any]:
        sent.append((path, body))
        if path == "search":
            return found(hits)
        listed = {"total": 1, "truncated": False, "basis": BASIS}
        if path == "entities:search":
            return listed | {"items": entities or []}
        if path == "nodes:search":
            return listed | {"items": [topic(4)], "mode_used": "semantic"}
        texts = [extract(f"Text {ref}.", int(ref.split(":")[1])) for ref in body["refs"][:room]]
        extracts = [one for text in texts for one in text["extracts"]]
        return texts[0] | {"extracts": extracts, "chars": sum(text["chars"] for text in texts)}

    client = navigation.Navigation(graph(answer))
    return baseline.turn(baseline.Question(**ASKED | asked), "c", client, model), sent


def test_the_first_searches_the_corpus_and_reads_what_it_found_whole() -> None:
    model = Model(says("A is kept by B [chunk:2], and by C [chunk:9]."))
    given, sent = turned(model, hits=20, room=8)
    assert sent[0] == ("search", {"query": "Who keeps A?", "mode": "bridge", "k": 20})
    refs = [f"chunk:{n}" for n in range(1, 21)]
    assert [body["refs"] for _, body in sent[1:]] == [refs, refs[8:], refs[16:]]  # on from what had no room
    [body] = model.sent
    assert (body["model"], body["max_tokens"], body.get("tools")) == ("agent", 8000, None)
    [system, user] = body["messages"]
    assert (system["role"], user["role"]) == ("system", "user") and user["content"].endswith("Who keeps A?")
    assert re.findall(r"Text (chunk:\d+)\.", user["content"]) == refs
    assert (given["id"], given["state"], given["error"]) == ("q-1", "answered", None)
    answer = given["answer"]
    assert answer["text"] == "A is kept by B [chunk:2], and by C [chunk:9]." and answer["grounded"]
    assert [(one["ref"], one["document"]) for one in answer["citations"]] == [
        ("chunk:2", DOCUMENT["ref"]),
        ("chunk:9", DOCUMENT["ref"]),
    ]
    assert [step["tool"] for step in given["steps"]] == ["search", "read", "read", "read"]
    assert given["usage"]["calls"] == 1 and given["usage"]["prompt_tokens"] > 100 and given["usage"]["model"] == "m-1"
    assert given["started_at"] <= given["finished_at"]


def test_a_mark_of_what_was_not_read_is_taken_out_and_not_asked_for_again() -> None:
    model = Model(says("B [chunk:1]. C [chunk:77]."))
    answer = turned(model)[0]["answer"]
    assert (answer["text"], answer["grounded"], answer["removed"]) == ("B [chunk:1]. C.", False, 1)
    assert len(model.sent) == 1


@pytest.mark.parametrize(
    ("entities", "taken"),
    [
        ([entity(7, "exact"), entity(5, "exact"), entity(6, "words")], ["entity:7", "entity:5"]),
        ([entity(6, "words"), entity(8, "prefix")], ["entity:6"]),
        ([entity(n, "exact") for n in range(1, 101)], [f"entity:{n}" for n in range(1, 101)]),
    ],
    ids=["two exact", "none exact", "as many as one request lists"],
)
def test_the_second_searches_where_the_name_is_mentioned(entities: list[dict[str, Any]], taken: list[str]) -> None:
    given, sent = turned(Model(says("B.")), entities, second=True, name="Name")
    assert sent[0] == ("entities:search", {"name": "Name", "limit": 100})
    search = {"query": "Who keeps A?", "mode": "bridge", "k": 20, "reach": "scope"}
    assert sent[1] == ("search", search | {"scope": {"all": [{"mentions": taken, "link": "mention"}]}})
    assert [step["tool"] for step in given["steps"]] == ["find_entities", "search", "read"]


@pytest.mark.parametrize("name", [None, "Nobody"])
def test_the_second_searches_the_nearest_topic_where_no_name_leads(name: str | None) -> None:
    given, sent = turned(Model(says("B.")), second=True, name=name)
    asked = [path for path, _ in sent]
    assert asked == [*(["entities:search"] if name else []), "nodes:search", "search", "chunks:read"]
    assert sent[-3][1] == {"query": "Who keeps A?", "level": 0, "limit": 1}
    assert sent[-2][1]["scope"] == {"all": [{"in": ["concept:4"]}]}
    assert given["state"] == "answered"


def test_a_search_that_finds_nothing_is_told_to_the_model() -> None:
    model = Model(says("Nothing is said of it."))
    given, sent = turned(model, hits=0)
    assert [path for path, _ in sent] == ["search"] and given["answer"]["text"] == "Nothing is said of it."
    assert baseline.NOTHING in model.sent[0]["messages"][1]["content"]


def test_a_reply_that_is_no_answer_is_asked_for_once_more() -> None:
    model = Model(says("B is", "length"), says("B."))
    given, _ = turned(model)
    assert (given["answer"]["text"], given["usage"]["calls"]) == ("B.", 2) and model.sent[0] == model.sent[1]
    given, _ = turned(Model(says("")))
    assert (given["state"], given["answer"], given["error"]["code"]) == ("failed", None, "upstream_error")
    assert given["usage"]["calls"] == 2  # it was paid for


@pytest.mark.parametrize("failure", [JobFailed("rate_limited", "later", True), ApiError("upstream_error", "gone")])
def test_a_failure_is_a_turn_that_failed(failure: Exception) -> None:
    def fails(_: dict[str, Any]) -> dict[str, Any]:
        raise failure

    given = baseline.turn(baseline.Question(**ASKED), "c", navigation.Navigation(graph(lambda *_: found(0))), fails)
    assert (given["state"], given["error"]) == ("failed", {"code": failure.code, "message": str(failure)})  # type: ignore[attr-defined]


def test_a_call_of_navigation_that_fails_is_the_turn_s_failure() -> None:
    given, _ = turned(Model(says("B.")), hits=1, question="q" * 2001)  # longer than a search takes
    assert (given["state"], given["error"]["code"], given["usage"]["calls"]) == ("failed", "invalid_arguments", 0)


def test_the_model_is_told_of_sources_what_the_agent_is_told() -> None:
    profile = SHIPPED["window-200k"]
    told = " ".join(prompt.system(profile["prompt"]["version"], profile["tools"]).split())
    own = "You answer a question about a document collection from the passages that are given to you with it."
    said = " ".join(baseline.SYSTEM.split())
    assert said.startswith(own)
    for sentence in re.split(r"(?<=[.])\s+(?=[A-Z])", said.removeprefix(own).strip()):
        assert sentence.rstrip(".") in told, sentence
    assert (profile["route"], profile["limits"]["output_tokens"]) == (baseline.ROUTE, baseline.OUTPUT)


def test_the_command_answers_each_line_with_a_line(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    lines = [json.dumps(ASKED | {"id": f"q-{n}"}) for n in range(3)]
    monkeypatch.setattr("sys.stdin", io.StringIO("\n".join(lines)))
    environment = {"IG_NAVIGATION_API_URL": "http://n", "IG_LLM_GATEWAY_URL": "http://g", "IG_SERVICE_TOKEN": "t"}
    for name, value in (environment | {"IG_DATABASE_URL": "postgresql://none"}).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(navigation, "client", lambda url: graph(lambda path, _: found(0)))
    sent = list[tuple[str, str]]()

    def request(client: Any, method: str, path: str, body: dict[str, Any], **_: Any) -> dict[str, Any]:
        sent.append((str(client.base_url), client.headers["X-Caller"]))
        assert (method, path) == ("POST", "/v1/chat/completions")
        return Model(says("Nothing."))(body)

    monkeypatch.setattr("ig_common.gateway.request", request)
    baseline.main("c")
    said = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert sorted((one["id"], one["state"]) for one in said) == [(f"q-{n}", "answered") for n in range(3)]
    assert sent == [("http://g", "agent")] * 3
    valid("agent", "Answer", said[0]["answer"])
