"""Where the agent's answers look over a corpus whose documents carry labels (tools/agent/labelled.py): the set that the
gate's runner asks, and what is read of the records."""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import labelled
import places
import planted
import pytest
from agent_gate import Run
from gatetest import HAIKU, SIZE, TOOK
from navigationtest import corpus
from pgtest import connect
from telemetry import RESEARCH
from test_agent_arms import ref, text, tool, within
from test_agent_gate import Service, run, spend  # noqa: F401  (fixtures)

TEXTS = {"place-1": "Which?", "place-2": "Які?"}


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The set of a corpus of two rubrics, one document of which has gone."""
    suite = [
        {"id": key, "language": language, "rubrics": rubrics, "sha256": hashlib.sha256(TEXTS[key].encode()).hexdigest()}
        for key, language, rubrics in (("place-1", "en", ["r-1"]), ("place-2", "uk", ["r-1", "r-2"]))
    ]
    (tmp_path / "set").mkdir()
    documents = [{"id": "a", "topic": "r-1"}, {"id": "b", "topic": "r-2"}, {"id": "gone", "topic": "r-2"}]
    held = {"suite.json": suite, "set/questions.json": TEXTS, "set/manifest.json": {"documents": documents}}
    held["set/documents.jsonl"] = documents[0]
    for name, of in held.items():
        (tmp_path / name).write_text(json.dumps(of), encoding="utf-8")
    monkeypatch.setattr(places, "LIFELONG", tmp_path / "suite.json")
    return tmp_path / "set"


def begun(
    folder: Path, monkeypatch: pytest.MonkeyPatch, *rows: tuple[Any, ...], on: tuple[Any, ...] = (), suite: str = ""
) -> Path:
    """The folder of a run over a corpus of these chunks, begun; `on` is where its passages lie."""
    levels = [(node, level) for _, *way in on for node, level in zip(way, (1, 2), strict=True)]
    gives = {labelled.CURRENT: rows, labelled.LYING: on, labelled.SERVED: dict(levels).items()}

    class Connection:
        def __enter__(self) -> Connection:
            return self

        def __exit__(self, *_: object) -> None: ...

        def execute(self, query: str, _: Any) -> list[tuple[Any, ...]]:
            return [*gives[query]]

    monkeypatch.setattr(labelled.psycopg, "connect", lambda url: Connection())
    monkeypatch.setenv("IG_ADMIN_DATABASE_URL", "url")
    labelled.main("begin", "c", str(folder), str(folder.parent / "out"), *filter(None, [suite]))
    return folder.parent / "out"


ROWS = (("a", "d-a", 1, 0, 9), ("a", "d-a", 2, 9, 20), ("b", "d-b", 3, 0, 9), ("other", "d-o", 4, 0, 9))


def test_a_run_is_given_the_questions_with_their_rubrics_and_what_gives_each_document_and_the_set_nothing(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = sorted(folder.iterdir())
    out = begun(folder, monkeypatch, *ROWS)
    assert sorted(folder.iterdir()) == held  # ingestion reads the set's folder, and no service reads an answer
    truth = json.loads((out / "truth.json").read_text("utf-8"))
    assert truth["papers"] == {"r-1": ["a"], "r-2": ["b", "gone"]}
    [first, second] = truth["questions"]
    assert (first["question"], first["rubrics"]) == ("Which?", ["r-1"]) and second["question"] == "Які?"
    assert first["family"] == "place" and "parts" not in first
    assert json.loads((out / "where.json").read_text("utf-8")) == {
        "a": ["chunk:1", "chunk:2", "document:d-a"],
        "b": ["chunk:3", "document:d-b"],
        "other": ["chunk:4", "document:d-o"],
    }


def test_the_references_are_those_of_a_served_corpus_and_lie_by_their_heaviest_topic(
    url: str, folder: Path, tmp_path: Path
) -> None:
    g = corpus(url)
    with connect(url) as admin:
        admin.execute("INSERT INTO analytics.current_run (corpus_id, run_id) VALUES ('c', %s)", (g.r1,))
        admin.cursor().executemany(
            "INSERT INTO graph.chunk_concepts (corpus_id, chunk_id, concept_id, activation, weight, assigned_batch_seq)"
            " VALUES ('c', %s, %s, %s, %s, 1)",
            [(g.b0, g.k1, 0.2, 0.2), (g.b0, g.k3, 0.4, 0.4)],
        )
    labelled.begin(url, "c", folder, tmp_path / "out")
    where, lay = (json.loads((tmp_path / "out" / f"{name}.json").read_text("utf-8")) for name in ("where", "map"))
    assert {f"chunk:{one}" for one in (g.a0, g.a1, g.a2)} == {*where["a"][:-1]} and f"chunk:{g.b1}" not in where["b"]
    m1, m2, m3, t1, t2 = (f"community:{one}" for one in (g.m1, g.m2, g.m3, g.t1, g.t2))
    assert lay["levels"] == {m1: 1, m2: 1, m3: 1, t1: 2, t2: 2}
    assert lay["lies"] == dict.fromkeys(where["a"], [m1, t1]) | dict.fromkeys(where["b"], [m2, t1])


M1, M2, M3, M4, T1, T2, T3 = (f"community:{n}" for n in (1, 2, 3, 4, 11, 12, 13))


def lying(*counts: tuple[str, str, int]) -> tuple[tuple[str, str, str], ...]:
    """Passages from 1 on, so many in each community and its domain."""
    homes = [(home, domain) for home, domain, count in counts for _ in range(count)]
    return tuple((f"chunk:{n}", *home) for n, home in enumerate(homes, 1))


def test_an_overview_looks_for_the_large_domains_or_for_the_large_communities_of_the_area_of_its_rubrics() -> None:
    lies = {one: on for one, *on in lying((M1, T1, 10), (M2, T1, 189), (M3, T2, 191), (M4, T3, 10))}
    gives = {"a": ["chunk:1"], "b": ["chunk:11"], "c": ["chunk:200"], "d": ["chunk:201"]}
    rubrics = {"r-1": ["a", "b"], "r-2": ["c", "gone"], "r-4": ["a", "c", "d"]}

    def of(*codes: str) -> list[str]:
        return labelled.parts({"id": "o", "kind": "overview", "rubrics": [*codes]}, lies, gives, rubrics)

    assert of() == [T1, T2]  # 10 passages of 400 are no large part
    assert of("r-1") == [M1, M2] and of("r-1", "r-2") == [M1, M2]  # 10 of 199 are; the area holds the most of them
    assert of("r-2") == [M3] and of("r-4") == [M3]  # two of the last one's three lie there
    lies["chunk:401"] = [M2, T1]
    assert of("r-1") == [M1, M2]  # one in twenty exactly
    lies["chunk:402"] = [M2, T1]
    assert of("r-1") == [M2]
    gives["b"] = ["chunk:9000"]  # a document that no node of the map holds
    rubrics["r-3"] = ["b", "gone"]
    with pytest.raises(SystemExit, match="o: nothing of r-3 lies on the map"):
        of("r-1", "r-3")
    lies |= {f"chunk:{n}": [f"community:{n}", f"community:{n}"] for n in range(1000, 20000)}
    with pytest.raises(SystemExit, match="o: the map has no part that it asks of"):
        of()


def test_a_map_of_one_level_has_no_domain_to_ask_of() -> None:
    lies: dict[str, Any] = {"chunk:1": [M1, None]}
    with pytest.raises(SystemExit, match="o: the map has no part that it asks of"):
        labelled.parts({"id": "o", "kind": "overview", "rubrics": []}, lies, {}, {})


def test_a_question_of_many_branches_looks_for_the_communities_that_hold_a_fifth_of_a_rubric() -> None:
    homes = {"a": M1, "b": M1, "c": M1, "d": M1, "e": M2, "f": M2, "g": M3, "h": M1}
    gives = {name: [f"document:{name}"] for name in homes}
    lies = {f"document:{name}": [home, T1] for name, home in homes.items()}
    rubrics = {"r-1": ["a", "b", "c", "d", "e"], "r-2": ["f"], "r-3": ["g", "gone"], "r-4": ["h"]}

    def of(*codes: str) -> list[str]:
        return labelled.parts({"id": "m", "kind": "multi-branch", "rubrics": [*codes]}, lies, gives, rubrics)

    assert of("r-1", "r-2", "r-3") == [M1, M2, M3]
    lies["document:f"] = [M4, T1]
    assert of("r-1", "r-2", "r-3") == [M1, M2, M3, M4]  # a fifth of the first, one document of five
    rubrics["r-1"] = ["a", "b", "c", "d", "h", "e"]
    assert of("r-1", "r-2", "r-3") == [M1, M3, M4]  # a sixth is none; of two that hold as many the first leads
    with pytest.raises(SystemExit, match="m: its rubrics lie in 2 communities"):
        of("r-1", "r-3", "r-4")


def test_a_document_lies_where_the_most_of_its_passages_do() -> None:
    lies = {one: on for one, *on in lying((M1, T1, 1), (M3, T2, 2), (M1, T1, 1))}
    gives = {"a": ["chunk:1", "chunk:2", "chunk:3", "document:a"], "b": ["chunk:3", "chunk:4", "document:b"]}
    placed = labelled.placed(lies, gives | {"c": ["chunk:9", "document:c"]})
    assert placed == lies | {"document:a": [M3, T2], "document:b": [M1, T1]}  # of a tie the first; `c` is on no map


def test_a_part_is_confirmed_by_a_source_that_lies_in_it_and_not_by_its_name() -> None:
    lies = {"chunk:1": [M1, T1], "document:b": [M2, T1], "chunk:3": [M3, T2]}
    wide = {"family": "overview", "parts": [M1, M2, M3]}
    assert labelled.confirmed(wide, {"chunk:1", "document:b", M1, M3, "chunk:9"}, lies, set()) == ({M1, M2}, {M3})
    assert labelled.confirmed(wide | {"parts": [T1, T2]}, {"chunk:1", T2}, lies, set()) == ({T1}, {T2})
    many = {"family": "multi-branch", "parts": [M1, M2, M3]}  # of its rubrics, not any that lies there
    assert labelled.confirmed(many, {"chunk:1", "chunk:3"}, lies, {"chunk:3"}) == ({M3}, set())


def test_the_model_goes_over_the_map_from_the_node_whose_call_gave_the_next_one() -> None:
    levels = {T1: 2, T2: 2, M1: 1, M2: 1}

    def went(*rows: dict[str, Any]) -> dict[str, int]:
        return dict(labelled.moves({"turn": {"steps": [row | {"seq": n} for n, row in enumerate(rows)]}}, levels))

    opening, down = tool(0, "map", ref(T1)), tool(1, "map", ref(M1), ref(M2), parent=T1)
    reads = tool(2, "read", text(1), **within(M1))
    assert went(opening, down) == {"entered": 1} and went(opening, down, reads) == {
        "entered": 1, "down": 1, "into passages": 1,
    }  # fmt: skip
    lists = tool(1, "find_nodes", ref(M2), parent=T1, query="q")
    near = tool(3, "neighbors", ref(M2), ref("concept:5"), node_ref=M1)
    told = tool(4, "describe", ref(T1), ref("concept:5"), node_ref="concept:5")
    told_of = tool(1, "describe", ref(M1), node_ref=M2)  # which nothing had given yet
    assert went(opening, told_of, near) == {"entered": 1, "sideways": 1}
    assert went(opening, lists | {"call": 2}, tool(2, "describe", node_ref=M2)) == {"entered": 2}  # in one reply
    assert went(opening, near, told, reads) == {"entered": 1, "down": 1, "into passages": 1}
    assert went(told, tool(5, "facet", ref(M1), by="community", **within("concept:5")), tool(6, "map", parent=T1)) == {
        "entered": 1, "up": 1,
    }  # fmt: skip
    again = tool(3, "read", text(1), **within(M1))  # a node named before, and a passage that was read
    assert went(opening, down, reads, again) == went(opening, down, reads)
    assert went(opening, lists, tool(2, "describe", node_ref=M2)) == {"entered": 1, "down": 1}
    lists["input"].pop("parent")  # by a subject alone, from no node
    assert went(opening, lists, tool(2, "describe", node_ref=M2)) == {"entered": 1}
    below = tool(1, "map", ref(M2), parent=T1)  # of two that gave it the last is where the model stood
    assert went(opening, below, lists | {"call": 2}, tool(3, "describe", node_ref=M2)) == {"entered": 2}
    of_entity = {"scope": {"all": [{"mentions": ["entity:5"], "link": "any"}]}}  # nor is an entity one
    lists = tool(1, "facet", ref(M2), by="community", **of_entity)
    assert went(opening, lists, tool(2, "describe", node_ref=M2)) == {"entered": 1}
    assert went(opening, tool(1, "search", text(1), query="q")) == {}  # passages, and by no node
    card = tool(1, "find_nodes", ref("concept:5"), ref("chunk:1"), query="q")
    by_card = tool(2, "read", text(1), refs=["chunk:1"])
    assert went(opening, card, by_card) == {"into passages": 1}  # by a passage that a node's card named
    assert (
        went(opening, card, tool(2, "search", text(1), query="p")) == {} == went(opening, card, by_card | {"call": 1})
    )
    assert went(opening, tool(1, "read", text(1), refs=["chunk:1"]), card | {"call": 2}, by_card | {"call": 3}) == {}
    both = tool(0, "map", ref(T1), ref(T2))  # the opening names them all, and a neighbour is gone to from its node
    near = tool(1, "neighbors", ref(T2), node_ref=T1)
    assert went(both, near, tool(2, "map", parent=T2)) == {"entered": 1, "sideways": 1}


def test_the_research_suite_is_begun_with_its_parts_and_read_by_what_is_confirmed(
    folder: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    suite = json.loads((folder.parent / "suite.json").read_text("utf-8"))
    suite[0] |= {"kind": "overview", "rubrics": []}
    at = folder.parent / "suites" / "wide"
    at.mkdir(parents=True)
    (at / "questions.json").write_text(json.dumps(suite[:1]), "utf-8")
    monkeypatch.setattr(labelled, "EVALS", folder.parent)
    on = (("chunk:1", M1, T1), ("chunk:2", M1, T1), ("chunk:3", M3, T2), ("chunk:4", M4, T3), ("chunk:5", M4, T3))
    out = begun(folder, monkeypatch, *ROWS, on=on, suite="wide")
    [asked] = json.loads((out / "truth.json").read_text("utf-8"))["questions"]
    assert (asked["family"], asked["parts"]) == ("overview", [T1, T2, T3])
    assert "chunk:5" not in json.loads((out / "map.json").read_text("utf-8"))["lies"]  # of a document that is gone
    (out / "off").mkdir()
    answer = {"text": f"One [chunk:1], two [{T2}].", "inclusions": [], "citations": [], "partial": False, "removed": 0}
    steps = [tool(1, "map", parent=T1) | {"seq": 0}]
    turn = {"state": "answered", "answer": answer, "steps": steps, "usage": {"model": HAIKU, "calls": 1} | TOOK}
    turn |= {"error": None, "started_at": "2026-01-01T00:00:00Z", "finished_at": "2026-01-01T00:00:30Z"}
    record = {"session": "s", "turn": turn, "calls": [TOOK], "usd": 0.01, "lost": 0}
    (out / "off" / "place-1.json").write_text(json.dumps(record), "utf-8")
    (out / "still").mkdir()  # a turn that went nowhere over the map has its row too
    (out / "still" / "place-1.json").write_text(json.dumps(record | {"turn": turn | {"steps": []}}), "utf-8")
    (out / "run.json").write_text('{"suite": "agent-labelled"}', "utf-8")
    monkeypatch.setenv("IG_CHAT_PROVIDER", "")
    labelled.main("read", str(out))
    told = capsys.readouterr().out
    assert "| still, over the map |" in told and "| place-1 | 0 | 0 | 0 | 0 | 0 |" in told
    assert "| off | parts confirmed | of | named alone |" in told and "| place-1 | 1 | 3 | 1 |" in told
    assert "| off, over the map | entered | down | up | sideways | into passages |" in told
    assert "| place-1 | 1 | 0 | 0 | 0 | 0 |" in told
    [kept] = json.loads((out / "run.json").read_text("utf-8"))["metrics"]["labelled"]["off"].values()
    assert (kept["parts"], kept["alone"], kept["inside"]) == ([1, 3], 1, [0, 0])  # of no rubric none is asked for


def test_the_committed_research_suite_is_half_overviews_and_half_of_each_language() -> None:
    suite = json.loads((planted.EVALS / "suites" / "lifelong-research" / "questions.json").read_text("utf-8"))
    kinds = [(one["kind"], one["language"]) for one in suite]
    assert sorted(kinds) == sorted([(kind, of) for kind in RESEARCH for of in ("en", "uk")] * 2)
    assert all(len(one["rubrics"]) in (3, 4) for one in suite if one["kind"] == "multi-branch")
    assert all({*one} == {"id", "kind", "language", "rubrics", "sha256"} for one in suite)  # and no text


def test_the_gate_s_runner_asks_the_set_as_it_was_begun(
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    run: Callable[..., Run],  # noqa: F811
) -> None:
    out = begun(folder, monkeypatch, *ROWS)
    (tmp_path / "aside").mkdir()
    service, questions = (
        Service(tmp_path / "aside"),
        json.loads((out / "truth.json").read_text("utf-8"))["questions"],
    )
    run(service=service, questions={one["id"]: one for one in questions}).run([])
    assert sorted(question for _, question in service.asked) == ["Which?", "Які?"] and service.sessions == 2


def test_the_set_is_asked_as_a_suite_of_its_own(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = begun(folder, monkeypatch, *ROWS)
    asked = list[Any]()
    monkeypatch.setattr(labelled, "ask", lambda *of: asked.extend(of))
    for name, value in {"API_URL": "http://a", "API_TOKEN": "t", "AGENT_DEBUG": str(folder)}.items():
        monkeypatch.setenv(f"IG_{name}", value)
    labelled.main("run", "c", HAIKU, str(folder / "spend.csv"), str(out), "off", "place-2")
    suite, of, begins, chosen = asked
    assert (suite, of, chosen) == ("agent-labelled", str(out), ["place-2"])
    assert (begins.corpus, begins.model, begins.at) == ("c", HAIKU, out / "off")
    assert planted.dataset(of)["sha256"]  # the run's record names what was asked


@pytest.mark.parametrize("marked", [True, False])
def test_an_answer_is_read_by_the_documents_that_it_cites_and_never_by_its_text(
    folder: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], marked: bool
) -> None:
    out = begun(folder, monkeypatch, *ROWS)
    (out / "agent-1").mkdir()
    (out / "agent-2").mkdir()  # begun, and nothing was asked
    second = "It is [chunk:2] and [chunk:3]." if marked else "It is [concept:7]."
    for key, said in {"place-1": "Secret [chunk:1], [chunk:4].", "place-2": second}.items():
        answer = {"text": said, "inclusions": [], "citations": [{"ref": "chunk:1"}], "partial": False, "removed": 0}
        step = {"kind": "tool", "tool": "search", "call": 1, "input": {"query": "x"}, "error": None, "refs": []} | SIZE
        step |= {"seq": 0}
        turn = {"state": "answered", "answer": answer, "steps": [step], "usage": {"model": HAIKU, "calls": 1} | TOOK}
        turn |= {"error": None, "started_at": "2026-01-01T00:00:00Z", "finished_at": "2026-01-01T00:00:30Z"}
        record = {"session": "s", "turn": turn, "calls": [TOOK], "usd": 0.01, "lost": 0}
        (out / "agent-1" / f"{key}.json").write_text(json.dumps(record), encoding="utf-8")
    (out / "run.json").write_text('{"suite": "agent-labelled"}', encoding="utf-8")
    monkeypatch.setenv("IG_CHAT_PROVIDER", "")
    labelled.main("read", str(out))
    told, record = capsys.readouterr().out, json.loads((out / "run.json").read_text("utf-8"))
    assert record["usd"] == 0.02 and record["metrics"]["labelled"] == {
        "agent-1": {
            "place-1": {"documents": 1, "rubrics": [1, 1], "inside": [1, 2]},
            "place-2": {"documents": 2, "rubrics": [2, 2], "inside": [2, 2]}
            if marked
            else {"documents": 0, "rubrics": [0, 2], "inside": [0, 0]},
        }
    }
    assert record["metrics"]["arms"]["agent-1"]["support"] is None  # nothing was planted for a mark to bear
    assert "| place-1 | en | 1 | 1/1 | 1/2 |" in told and ("| place-2 | uk | 2 | 2/2 | 2/2 |" in told) == marked
    mean = "1.5 |  | 0.75 over 2" if marked else "0.5 |  | 0.50 over 1"  # an answer without such a mark has no share
    assert f"| 2 of 2, the mean |  | {mean} |" in told
    assert "| search | 2 |" in told and "Secret" not in told and "Which?" not in told and "agent-2" not in told
