"""The A4 gate's tool (`tools/gateway/rounds.py`): its questions, what it reads from the wire, and its five blocks run
against the stub's scripted model."""

import json
from pathlib import Path

import made_up
import pytest
import rounds
from ig_llm_gateway import chat, stub
from jsonschema import Draft202012Validator
from loopback import serving


def test_each_question_s_scope_is_of_the_contract_s_grammar_and_selects_a_part_of_the_corpus_of_its_own() -> None:
    validator = Draft202012Validator(made_up.scope_schema())
    scopes = [scope for _, scope in made_up.scopes()]
    for scope in scopes:
        validator.validate(scope)
        assert 0 < len(made_up.chosen(scope)) < len(made_up.chunks()), scope
    assert len(scopes) == len({made_up.chosen(scope) for scope in scopes}) == 24
    assert len({question for question, _ in made_up.largest()}) == 20
    assert made_up.chosen({}) == {chunk.ref for chunk in made_up.chunks()}


def test_a_tool_answers_a_bad_call_as_an_error_and_a_chain_leads_through_its_documents() -> None:
    for arguments in ("{", "[]", '{"ref": "document:1"}', '{"name": "a"}'):
        assert made_up.answer({"function": {"name": "read", "arguments": arguments}})[1]
    ref, read = made_up.documents()[0].ref, []
    while ref:
        content, failed = made_up.answer({"function": {"name": "read", "arguments": json.dumps({"ref": ref})}})
        assert not failed
        read.append(ref)
        ref = next((document.ref for document in made_up.documents() if document.ref in content), "")
    assert read == [document.ref for document in made_up.documents()[: made_up.CHAIN]]


def test_the_blocks_run_and_are_judged_from_what_went_over_the_wire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(chat, "client", chat.client)  # the tool puts its own in place
    monkeypatch.setattr(rounds, "LEAST", 1000)  # the stub counts words
    monkeypatch.setenv("IG_KEY", "k")
    monkeypatch.setenv("IG_TOKEN", "t")
    routes = tmp_path / "routes.json"
    out = tmp_path / "out"
    with serving(stub.create(3)) as url:
        route = {"capability": "chat", "backend": "b", "model": "agent", "max_concurrency": 1, "max_tokens": 4096}
        route |= {"timeouts": dict.fromkeys(("connect", "read", "write", "pool"), 5), "callers": ["agent"]}
        route |= {"context_tokens": 9000, "effort": "low", "thinking": "adaptive"}
        backend = {"type": "anthropic", "base_url": url, "key_variable": "IG_KEY"}
        config = {"backends": {"b": backend}, "callers": {"agent": "IG_TOKEN"}, "routes": {"agent": route}}
        routes.write_text(json.dumps(config))
        monkeypatch.setattr("sys.argv", ["rounds.py", str(routes), "agent", str(out)])
        assert rounds.main() == 1  # the stub keeps no cache
        said = capsys.readouterr().out
        assert "FAILS  every later request of E1, E2 reads the cache (0 of 44)" in said and said.count("FAILS") == 1
        assert "holds  every request that replays a turn is accepted (81 of 81)" in said
        assert "holds  every exchange of E1, E2, E4 ends in a text (32 of 32)" in said
        assert "holds  every turn goes back as it came (110 of 110, 110 with thinking)" in said
        assert "holds  240 requests at most (184)" in said
        assert "holds  every answer asked for without tools is a whole text (20 of 20)" in said
        assert "accepted: {'four strict': True, '0 of 4 strict': True, '2 of 4 strict': True}" in said
        assert "'called': 24, 'parses': 24, 'right': 0" in said

        monkeypatch.setattr(rounds, "CAP", 184)
        monkeypatch.setattr("sys.argv", ["rounds.py", str(routes), "agent", str(out), "E2"])
        with pytest.raises(SystemExit, match="the cap of 184 requests is spent"):
            rounds.main()
    wires = sorted((out / "wire").glob("*.json"))
    assert len(wires) == 184 and "x-api-key" not in wires[0].read_text().lower()

    sent = [json.loads(path.read_text())["request"] for path in sorted(wires, key=lambda path: int(path.stem))]
    assert [sum(tool["strict"] for tool in one["tools"]) for one in sent if len(one["tools"]) == 4] == [4, 0, 2]
    last = [json.dumps(one["messages"][-1]) for one in sent if one["tool_choice"]["type"] == "none"]
    assert ["No tool can be called" in message for message in last[-30:]] == [False, True, True] * 10

    with (out / "ended.jsonl").open("a") as file:  # a bare end decides nothing, one that was asked for does
        file.write(json.dumps({"block": "E5", "arm": "bare", "ended": False, "right": False}) + "\n")
    rounds.judged(out)
    assert "holds  every answer asked for without tools is a whole text (20 of 20)" in capsys.readouterr().out
    with (out / "ended.jsonl").open("a") as file:
        file.write(json.dumps({"block": "E5", "arm": "told", "ended": False, "right": False}) + "\n")
        file.write(json.dumps({"block": "E4", "text": None, "right": False}) + "\n")
    rounds.judged(out)
    said = capsys.readouterr().out
    assert "FAILS  every answer asked for without tools is a whole text (20 of 21)" in said
    assert "FAILS  every exchange of E1, E2, E4 ends in a text (32 of 33)" in said

    path = out / "wire" / "2.json"  # a turn that went back changed
    wire = json.loads(path.read_text())
    wire["request"]["messages"][1]["content"][0]["signature"] = "another"
    path.write_text(json.dumps(wire))
    assert not rounds.judged(out) and "FAILS  every turn goes back as it came (109 of 110" in capsys.readouterr().out
