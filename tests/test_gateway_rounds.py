"""The A4 gate's tool (`tools/gateway/rounds.py`): its questions, what it reads from the wire, and its blocks run
against the stub's scripted model."""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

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


@pytest.fixture
def named(monkeypatch: pytest.MonkeyPatch) -> None:
    """What a run of the tool reads of its process, and puts there."""
    monkeypatch.setattr(chat, "client", chat.client)  # the tool puts its own in place
    monkeypatch.setattr(rounds, "LEAST", 1000)  # the stub counts words
    monkeypatch.setenv("IG_KEY", "k")
    monkeypatch.setenv("IG_TOKEN", "t")


def routed(path: Path, url: str) -> dict[str, Any]:
    """The routes file at `path`: the route `agent` on the stub at `url`."""
    route = {"capability": "chat", "backend": "b", "model": "agent", "max_concurrency": 1, "max_tokens": 4096}
    route |= {"timeouts": dict.fromkeys(("connect", "read", "write", "pool"), 5), "callers": ["agent"]}
    route |= {"context_tokens": 9000, "effort": "low", "thinking": "adaptive"}
    backend = {"type": "anthropic", "base_url": url, "key_variable": "IG_KEY"}
    config = {"backends": {"b": backend}, "callers": {"agent": "IG_TOKEN"}, "routes": {"agent": route}}
    path.write_text(json.dumps(config))
    return config


@pytest.mark.usefixtures("named")
def test_the_probe_reads_ten_turns_of_calls_for_what_they_show_and_stops_at_its_own_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    routes, out = tmp_path / "routes.json", tmp_path / "out"
    monkeypatch.setattr("sys.argv", ["rounds.py", str(routes), "agent", str(out), "E6"])
    with serving(stub.create(3)) as url:
        routed(routes, url)
        assert rounds.main() == 1  # the stub keeps no cache
        shown = "E6: of 10 turns of calls 10 hold thinking, 10 show it, 10 say what they look for, 10 do either"
        assert shown in capsys.readouterr().out
        wires = sorted((out / "wire").iterdir())
        assert len(wires) == 15 and all(rounds.INTENT.strip() in wire.read_text(encoding="utf-8") for wire in wires)
        for beside in (["E1", "E6"], ["E6", "E6"]):  # its cap, its count and its system text are the run's
            monkeypatch.setattr("sys.argv", ["rounds.py", str(routes), "agent", str(out), *beside])
            with pytest.raises(SystemExit, match="E6 is run alone"):
                rounds.main()
        assert len(list((out / "wire").iterdir())) == 15
        monkeypatch.setattr("sys.argv", ["rounds.py", str(routes), "agent", str(out), "E6"])
        monkeypatch.setattr(rounds, "PROBE", 4)
        with pytest.raises(SystemExit, match="the cap of 19 requests is spent"):
            rounds.main()


@pytest.mark.usefixtures("named")
def test_the_blocks_run_and_are_judged_from_what_went_over_the_wire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    routes, out = tmp_path / "routes.json", tmp_path / "out"
    with serving(stub.create(3)) as url:
        config = routed(routes, url)
        monkeypatch.setattr("sys.argv", ["rounds.py", str(routes), "agent", str(out)])
        assert rounds.main() == 1  # the stub keeps no cache
        said = capsys.readouterr().out
        assert "FAILS  every later request of E1, E2, E6 reads the cache (0 of 44)" in said and said.count("FAILS") == 1
        assert "holds  every request that replays a turn is accepted (81 of 81)" in said
        assert "holds  every exchange of E1, E2, E4, E6 ends in a text (32 of 32)" in said
        assert "holds  every turn goes back as it came (110 of 110)" in said
        assert "holds  a thinking block goes back in one of them at least (1 of 1)" in said
        assert "holds  240 requests at most (184 of 184)" in said
        assert "holds  every answer asked for without tools is a whole text (20 of 20)" in said
        assert "accepted: {'4 of 4 strict': True, '0 of 4 strict': True, '2 of 4 strict': True}" in said
        assert "'called': 24, 'parses': 24, 'right': 0" in said

        monkeypatch.setattr("sys.argv", ["rounds.py", str(routes), "agent", str(out), "judge"])
        assert rounds.main() == 1 and capsys.readouterr().out == said[said.index("holds") :]
        assert len(list((out / "wire").iterdir())) == 184  # a verdict asks the provider nothing

        config["backends"]["b"]["type"] = "openai"  # its requests pass the record and the cap by
        routes.write_text(json.dumps(config))
        monkeypatch.setattr("sys.argv", ["rounds.py", str(routes), "agent", str(tmp_path / "other"), "E1"])
        with pytest.raises(SystemExit, match="an openai backend"):
            rounds.main()
        assert not (tmp_path / "other" / "rounds.jsonl").exists()
        config["backends"]["b"]["type"] = "anthropic"
        routes.write_text(json.dumps(config))

        monkeypatch.setattr(rounds, "CAP", 184)
        monkeypatch.setattr("sys.argv", ["rounds.py", str(routes), "agent", str(out), "E2"])
        with pytest.raises(SystemExit, match="the cap of 184 requests is spent"):
            rounds.main()
        monkeypatch.setattr(rounds, "CAP", 240)
        rounds.main()
    for number in range(185, 191):  # a block run again, whose turns are signed otherwise, is judged against its own
        path = out / "wire" / f"{number}.json"
        path.write_text(path.read_text().replace("toolu_", "other_"))
    rounds.judged(out)
    assert "holds  every turn goes back as it came (116 of 116)" in capsys.readouterr().out
    wires = sorted((out / "wire").glob("*.json"))
    assert len(wires) == 190 and "x-api-key" not in wires[0].read_text().lower()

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
    assert "FAILS  every exchange of E1, E2, E4, E6 ends in a text (34 of 35)" in said

    path = out / "wire" / "2.json"  # a turn that went back changed
    wire = json.loads(path.read_text())
    wire["request"]["messages"][1]["content"][0]["signature"] = "another"
    path.write_text(json.dumps(wire))
    assert not rounds.judged(out) and "FAILS  every turn goes back as it came (115 of 116)" in capsys.readouterr().out

    with (out / "rounds.jsonl").open("a") as file:  # a replayed turn refused, by the gateway: nothing was sent
        line = {"block": "E1", "exchange": "1", "round": 2, "run": 0, "wire": None, "replays": 1, "status": 400}
        file.write(json.dumps(line) + "\n")
    rounds.judged(out)
    said = capsys.readouterr().out
    assert "FAILS  every request that replays a turn is accepted (85 of 86)" in said
    assert "every turn goes back as it came (115 of 116)" in said
    for path in (out / "wire").iterdir():
        path.write_text(path.read_text().replace('"thinking"', '"musing"'))
    rounds.judged(out)
    said = capsys.readouterr().out  # neither the turns nor the answers hold a thinking block now
    assert "FAILS  a thinking block goes back in one of them at least (0 of 1)" in said
    assert "FAILS  every turn goes back as it came (115 of 116)" in said


def test_a_later_request_is_one_of_a_later_round_that_was_answered(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def read(*lines: tuple[int, int, int]) -> str:
        """The cache's rule over one exchange's lines: the round, the status and the tokens read from the cache."""
        (tmp_path / "wire").mkdir(exist_ok=True)
        (tmp_path / "wire" / "1.json").write_text(json.dumps({"request": {"messages": []}, "events": []}))
        line = {"block": "E1", "exchange": "1", "wire": 1, "replays": 0, "seconds": 1, "prompt_tokens": 9}
        kept = [line | {"round": n, "status": status, "cached_prompt_tokens": held} for n, status, held in lines]
        (tmp_path / "rounds.jsonl").write_text("\n".join(json.dumps(one) for one in kept))
        rounds.judged(tmp_path)
        return next(said for said in capsys.readouterr().out.splitlines() if "reads the cache" in said)

    rule = "every later request of E1, E2, E6 reads the cache"
    assert read((1, 503, 0), (1, 200, 0), (2, 200, 8), (3, 200, 8)) == f"holds  {rule} (2 of 2)"
    assert read((1, 200, 0), (2, 503, 0), (2, 503, 0), (2, 503, 0)) == f"unread {rule} (0 of 0)"
    assert read((1, 200, 0), (2, 200, 0), (3, 200, 8)) == f"FAILS  {rule} (1 of 2)"


def test_an_answer_is_right_when_it_concludes_with_the_title_and_not_when_it_only_names_it() -> None:
    assert rounds.concludes("Two match: Paper 11 and Paper 20. Paper 20 states the larger value, 7242.", "Paper 20")
    assert rounds.concludes("**Paper 20**", "Paper 20")
    assert not rounds.concludes("Paper 21 and Paper 7 match. Paper 7 states the largest value.", "Paper 21")
    assert not rounds.concludes("Paper 21 states the largest value.", "Paper 2")
    assert not rounds.concludes("", "Paper 2")


def test_a_request_is_sent_again_or_without_strictness_as_its_refusal_says_and_a_cut_answer_is_no_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "wire").mkdir()
    monkeypatch.setattr(rounds, "PAUSE", 0)
    usage = {"prompt_tokens": 7000, "completion_tokens": 1}
    text = {"message": {"role": "assistant", "content": "a"}, "finish_reason": "stop"}
    sent: list[dict[str, Any]] = []

    def exchange(*answers: Any) -> tuple[str | None, list[Any]]:
        """What an exchange gives when the gateway answers so, a status or a turn, and each request's strictness."""
        left = iter(answers)

        def post(_: str, headers: Any, json: dict[str, Any]) -> SimpleNamespace:
            sent.append(json)
            answer = next(left)
            if answer != 422:  # the gateway's own refusal
                (tmp_path / "wire" / f"{len(sent)}.json").write_text("{}")
            error = {"error": {"retryable": answer not in (400, 422)}}
            body = {"model": "m", "choices": [answer], "usage": usage} if isinstance(answer, dict) else error
            return SimpleNamespace(status_code=200 if isinstance(answer, dict) else answer, json=lambda: body)

        begun = len(sent)
        said = rounds.Run(SimpleNamespace(post=post), "r", "t", tmp_path).exchange("E1", "1", "q")  # type: ignore[arg-type]
        return said, [one["tools"][0]["function"]["strict"] for one in sent[begun:]]

    assert exchange(text) == ("a", [True])
    assert exchange(400, text) == ("a", [True, False])
    assert exchange(429, 503, text) == ("a", [True] * 3)
    assert exchange(429, 503, 503) == (None, [True] * 3)
    assert exchange(text | {"finish_reason": "length"}) == (None, [True])
    runs = [json.loads(line)["run"] for line in (tmp_path / "rounds.jsonl").read_text().splitlines()]
    assert runs == [0, 1, 1, 3, 3, 3, 6, 6, 6, 9]  # a run's exchanges are its own, whatever their names
    assert exchange(422) == (None, [True])
    wires = [json.loads(line)["wire"] for line in (tmp_path / "rounds.jsonl").read_text().splitlines()]
    assert wires == [*range(1, 11), None]  # a request that never left is not the one before it

    for path in (tmp_path / "wire").iterdir():
        path.unlink()
    capsys.readouterr()
    assert rounds.judged(tmp_path / "none")  # nothing to read is no failure, and nothing holds
    assert capsys.readouterr().out.count("unread") == 7
    usage["prompt_tokens"] = rounds.LEAST - 1
    with pytest.raises(SystemExit, match="fewer than 6144 tokens"):
        sent.clear()
        exchange(text)
