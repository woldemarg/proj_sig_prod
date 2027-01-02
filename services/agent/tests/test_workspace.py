"""A session's notes (docs/agent/03 §5, §6, §11; plan A5.7): each command and each rule of a write, the index, what an
answer has of the notes, and the files of an export."""

import io
import json
import random
import re
import time
import uuid
import zipfile
from typing import Any

import pytest
import yaml
from ig_agent import bundle, workspace
from ig_agent.ledger import Ledger
from ig_agent.profile import NOTE
from ig_agent.transcript import Basis, StepRef, ToolStep
from ig_agent.workspace import Workspace

A, B = (f"document:{uuid.UUID(int=n)}" for n in (10, 11))
READ = [StepRef(ref=f"chunk:{n}", read=True, title="Of A", document=A) for n in (1, 2, 3)]
GIVEN = [
    StepRef(ref="chunk:5", read=False, title="Of B", document=B),
    StepRef(ref="entity:7", read=False, title="Name", document=None),
    StepRef(ref="community:2", read=False, title="Topic", document=None),
]
LEDGER = Ledger([*READ, *GIVEN])
BASIS = Basis(epoch=3, run_id=uuid.UUID(int=1))
ABOUT = {"mentions": ["entity:7"]}
FINDING = {"path": "findings/x.md", "title": "X", "content": "It is so [chunk:1]."}


def did(space: Workspace, command: str, bound: int = 20_000, log: Any = (), **given: Any) -> dict[str, Any]:
    result = space.run({"command": command} | given, LEDGER, BASIS, lambda: log, bound)
    assert len(result.content) <= bound
    told: dict[str, Any] = json.loads(result.content)
    assert (result.error is not None) == ("error" in told)
    return told


def made(*notes: dict[str, Any], question: str = "What is x?") -> Workspace:
    """A session's workspace with these notes, each what `create` is given beside what `FINDING` says."""
    space = Workspace([], "agent:a@1")
    space.planned(question)
    for note in notes:
        assert did(space, "create", **FINDING | note)["done"] == "created"
    return space


def included(space: Workspace, text: str) -> list[str]:
    return [one.path for one in space.checked(text, LEDGER)[1]]


def table(name: str, rows: str, **more: Any) -> dict[str, Any]:
    return {"path": f"findings/{name}.md", "title": name.upper(), "content": rows} | more


def test_a_note_is_written_with_its_sources_and_told_in_a_line() -> None:
    space = made()
    told = did(space, "create", **FINDING | {"content": "So [chunk:2, chunk:1]. Also[^b].", "sources": [
        {"id": "b", "resource": "entity:7"}
    ]})  # fmt: skip
    assert told == {"path": "findings/x.md", "done": "created", "index": "- [X](findings/x.md): So. Also."}
    note = space.notes["findings/x.md"]
    assert (note.type, note.status, note.basis, note.generated.by) == ("finding", "draft", BASIS, "agent:a@1")
    assert note.body == "So [chunk:2, chunk:1]. Also[^b]."  # as it was written
    assert [(one.id, one.resource, one.title) for one in note.sources] == [
        ("b", "entity:7", "Name"),
        ("chunk:2", "chunk:2", "Of A"),
        ("chunk:1", "chunk:1", "Of A"),
    ]
    assert workspace.cited(note) == "So [chunk:2, chunk:1]. Also[entity:7]."


@pytest.mark.parametrize(
    ("content", "said"),
    [
        ("It is so [chunk:1]. Also.\nMore.", "It is so. Also."),
        ("\n\n- **A** is B [chunk:1, chunk:2]\n- C", "A** is B"),
        ("---\n1. The first [chunk:1].", "1. The first."),
        ("# A heading\n\nIt is so [chunk:1].", "X"),  # the note's title
        ("| a | b |\n|---|---|\n| c | [chunk:1] |", "X"),
        ("Of " + "w" * 300 + " [chunk:1]", "Of " + "w" * 196 + "…"),
    ],
)
def test_the_index_says_of_a_note_what_it_opens_with(content: str, said: str) -> None:
    space = made({"content": content})
    assert space.notes["findings/x.md"].description == said and f"- [X](findings/x.md): {said}" in space.index()
    did(space, "str_replace", path="findings/x.md", old=content.strip("\n")[:3], new="Now this.\n\n| ")
    assert space.notes["findings/x.md"].description == "Now this."  # as it is now


def test_arguments_whose_meaning_is_plain_are_taken_as_they_are_meant() -> None:
    space = made()
    source = {"id": "s", "resource": "chunk:1"}
    for given in ({"sources": source}, {"sources": json.dumps([source])}, {"sources": [json.dumps(source)]},
                  {"sources": {"sources": [source]}}, {"tags": "wide", "sources": [source]}):  # fmt: skip
        assert did(space, "create", **FINDING | {"content": "So[^s]."} | given)["done"] == "created"
        assert [one.resource for one in space.notes["findings/x.md"].sources] == ["chunk:1"]
        did(space, "delete", path="findings/x.md")
    did(space, "create", **FINDING | {"tags": json.dumps(["a\0b"])})  # which no database holds
    assert space.notes["findings/x.md"].tags == ["a\ufffdb"]


def test_a_source_under_the_name_of_a_reference_is_that_reference_alone() -> None:
    space, listed = made(), [{"id": "chunk:1", "resource": B}, {"id": "chunk:2", "resource": B}]
    assert did(space, "create", **FINDING | {"content": "So [chunk:1].", "sources": listed})["done"] == "created"
    [source] = space.notes["findings/x.md"].sources  # as a model lists the document that each chunk is in
    assert (source.id, source.resource) == ("chunk:1", "chunk:1")


def test_a_write_that_a_bound_holds_is_told_within_it_whatever_its_words() -> None:
    told = did(made(), "create", 1000, **FINDING | {"title": '"' * 200, "content": '"' * 200 + "x [chunk:1]"})
    assert told["done"] == "created" and told["index"].endswith("…")


WHY = {
    "path": ("findings/.md", "findings/a/b.md", "others/x.md", "x.md", "plans.md", "index.md"),
    "title": ("", "x" * 201, "two\nlines"),
    "content": ("",),
    "tags": (["two\nlines"], ["t"] * 21),
    "sources": (
        [{"id": "a b", "resource": "chunk:1"}],
        [{"id": "a", "resource": "chunk:x"}],
        [{"id": f"a{n}", "resource": "chunk:1"} for n in range(201)],
    ),
    "scope": ({"mentions": ["entity:x"]}, {"all": [{"mentions": ["entity:x"]}]}),
}


@pytest.mark.parametrize(("field", "value"), [(field, value) for field, values in WHY.items() for value in values])
def test_a_field_that_has_not_its_form_is_refused_by_its_name(field: str, value: Any) -> None:
    space = made()
    space.taken()
    error = did(space, "create", **FINDING | {field: value})["error"]
    assert error["code"] == "invalid_arguments" and field in error["message"]
    assert [*space.notes] == ["plan.md"] and space.taken() == {}


@pytest.mark.parametrize(
    ("given", "code", "says"),
    [
        ({"path": "x.md"}, "invalid_arguments", "path: should be `findings/<name>.md`, `entities/"),
        ({"resource": "The name"}, "invalid_arguments", "resource: should be a reference as a result gave it: chunk:"),
        ({"sources": [{"id": "a b", "resource": "chunk:1"}]}, "invalid_arguments", "id: should be a short id without"),
        ({"scope": {"not": {"text": ["two words"]}}}, "invalid_arguments", "text[0]: should be one word, without"),
        ({"scope": {"all": [{"dated": {"from": "2024"}}]}}, "invalid_arguments", "from: should be a day, 2024-03-05"),
        ({"content": "\n"}, "invalid_arguments", "has a text"),
        ({"content": "It is so."}, "unsourced", "a finding cites a source"),
        ({"content": "It is so [chunk:5]."}, "unread", "not read: chunk:5"),  # listed only
        ({"content": f"It is so [{B}]."}, "unread", f"not read: {B}"),
        ({"content": "It is so [chunk:1], and [chunk:99]."}, "unread", "not read: chunk:99"),
        ({"content": "It is so[^a] [chunk:1]."}, "unread", "no reference: ^a"),
        ({"content": "It is so[^a](in part) [chunk:1]."}, "unread", "no reference: ^a"),
        ({"content": "It is so[^a, ^b] [chunk:1]."}, "unread", "no reference: ^a, ^b"),
        ({"content": "It is so [1]."}, "unread", "no reference: 1"),
        ({"content": "So[^a].\n\n[^a]: chunk:1", "sources": [{"id": "a", "resource": "chunk:1"}]},
         "invalid_arguments", "is defined in `sources`"),
        ({"sources": [{"id": "a", "resource": "chunk:5"}]}, "unread", "not read: chunk:5"),  # no footnote names it
        ({"sources": [{"id": "a", "resource": f"chunk:{n}"} for n in (1, 2)]}, "invalid_arguments", "an id of its own"),
        ({"resource": "concept:9"}, "unread", "given by no tool: concept:9"),
        (
            {"scope": {"all": [{"in": ["community:2"]}, {"not": {"mentions": ["entity:8"]}}]}},
            "unread",
            "given by no tool: entity:8",
        ),
        ({"scope": {"all": [{"mentions": ["entity:7"] * 200}]}}, "too_long", "a scope of 2000 characters"),
        ({"path": "entities/e.md"}, "invalid_arguments", "begins with entity:"),
        ({"path": "entities/e.md", "resource": "community:2"}, "invalid_arguments", "begins with entity:"),
        ({"path": "nodes/n.md", "resource": "entity:7"}, "invalid_arguments", "begins with concept: or community:"),
        ({"content": "x" * (NOTE - 9) + "[chunk:1]" + "y"}, "too_long", "`continues`: findings/x.md"),
        ({"path": "findings/a.md"}, "conflict", "is there already"),
        ({"content": None}, "invalid_arguments", "create.content: Input should be a valid string"),
        ({"continues": "findings/none.md"}, "not_found", "no note findings/none.md"),
        ({"continues": "plan.md"}, "invalid_arguments", "of its own folder"),
        ({"path": "entities/e.md", "resource": "entity:7", "continues": "findings/a.md"},
         "invalid_arguments", "of its own folder"),
        ({"continues": "findings/a.md"}, "conflict", "findings/b.md continues it already"),
    ],
)  # fmt: skip
def test_a_note_that_breaks_a_rule_is_refused_with_the_rule(given: dict[str, Any], code: str, says: str) -> None:
    space = made(table("a", "A [chunk:1]."), table("b", "B [chunk:1].", continues="findings/a.md"))
    space.taken()
    error = did(space, "create", **FINDING | given)["error"]
    assert says in error["message"] and error["code"] == code and len(space.notes) == 3 and space.taken() == {}


@pytest.mark.parametrize(
    "given",
    [
        {"content": "None of it holds the name.", "scope": {"all": [ABOUT, {"in": ["community:2"]}]}},  # counted
        {"path": "entities/e.md", "resource": "entity:7", "content": "12 chunks."},  # what the tools say of it
        {"path": "nodes/n.md", "resource": "community:2", "content": "Its terms are three."},
        {"content": "x" * (NOTE - 9) + "[chunk:1]"},
        {"content": f"Of a document [{A}], a year [2019] and a [page](https://a.b/c)."},
        {"content": "- chunk:1 (a letter): so.\n- to be read: chunk:5, chunk:99"},
        {"content": "So [chunk:1, letter, 2026-05-01], or [chunk:2 2026-05-02]."},
        {"path": "findings/a-2.md", "tags": ["one", "two words"], "resource": None, "continues": ""},
    ],
)
def test_a_note_that_keeps_the_rules_is_written(given: dict[str, Any]) -> None:
    [_, note] = made(given).notes.values()
    assert note.continues is None


def test_a_workspace_holds_so_many_notes() -> None:
    space = made(*({"path": f"findings/n-{n}.md"} for n in range(workspace.MOST - 1)))
    assert "at the most" in did(space, "create", **FINDING)["error"]["message"]


def test_text_that_stands_once_is_replaced_as_it_was_written() -> None:
    space = made({"content": "It is so [chunk:1, chunk:2]. It is."})
    change = lambda old, new, **more: did(space, "str_replace", path="findings/x.md", old=old, new=new, **more)  # noqa: E731
    for old, times in (("It is", 2), ("it is", 0), ("[chunk:2]", 0)):
        assert f"stands {times} times" in change(old, "")["error"]["message"]
    change("so [chunk:1, chunk:2]", "not so [chunk:3]")
    note = space.notes["findings/x.md"]
    assert note.body == "It is not so [chunk:3]. It is."
    assert [one.resource for one in note.sources] == ["chunk:3"]  # those that no mark names any more are left out
    assert "not read" in change("[chunk:3]", "[chunk:5]")["error"]["message"]
    did(
        space,
        "str_replace",
        path="findings/x.md",
        old="[chunk:3]",
        new="[^a]",
        sources=[{"id": "a", "resource": "chunk:2"}],
    )
    change("It is.", "So it is[^a].", sources=[{"id": "a", "resource": "chunk:2"}])  # named once more
    assert workspace.cited(space.notes["findings/x.md"]) == "It is not so [chunk:2]. So it is[chunk:2]."


def test_text_is_inserted_at_the_start_after_a_line_and_at_the_end() -> None:
    space = made({"content": "| a |\n| b [chunk:1] |\n"})  # rows that end in a line's end leave no gap in a table
    for line, text in ((0, "first"), (2, "third\n"), (-1, "| c [chunk:2] |\n"), (None, "| d |")):
        where = {} if line is None else {"line": line}  # left out, at the end
        assert did(space, "insert", path="findings/x.md", content=text, **where)["done"] == "changed"
    assert space.notes["findings/x.md"].body.split("\n") == [
        "first", "| a |", "third", "| b [chunk:1] |", "| c [chunk:2] |", "| d |",
    ]  # fmt: skip
    assert "has 6 lines" in did(space, "insert", path="findings/x.md", line=7, content="x")["error"]["message"]
    long = did(space, "insert", path="findings/x.md", line=-1, content="x" * NOTE)["error"]["message"]
    assert "`continues`: findings/x.md" in long and len(space.notes["findings/x.md"].body) < 100


def test_an_edit_says_when_it_was_and_on_what_the_note_is_now() -> None:
    space, new = made(), BASIS.model_copy(update={"epoch": 4})
    say = lambda basis, **given: space.run(given, LEDGER, basis, list, 9000).error  # noqa: E731
    assert say(None, command="create", **FINDING) is None and space.basis() is None
    assert say(new, command="create", **FINDING | {"path": "findings/a.md"}) is None
    made_at = space.notes["findings/x.md"].updated_at
    for basis, after in ((BASIS, BASIS), (None, BASIS), (new, new)):  # nothing read yet: as it was
        assert say(basis, command="insert", path="findings/x.md", line=0, content=f"{after}, {basis}") is None
        assert space.notes["findings/x.md"].basis == after and space.basis() == new
    assert made_at < space.notes["findings/x.md"].updated_at


def test_a_chain_keeps_its_order_when_a_note_of_it_is_renamed_or_deleted() -> None:
    names = ("a", "b", "c")
    space = made(*(table(n, f"{n} [chunk:1].", **({"continues": f"findings/{b}.md"} if b else {}))
                   for n, b in zip(names, ("", *names), strict=False)))  # fmt: skip
    order = lambda: [one.body[0] for one in space.checked("[[findings/a.md]]", LEDGER)[1]]  # noqa: E731
    assert order() == ["a", "b", "c"]
    space.taken()
    assert did(space, "rename", path="findings/b.md", to="findings/d.md")["path"] == "findings/d.md"
    assert order() == ["a", "b", "c"] and space.notes["findings/c.md"].continues == "findings/d.md"
    assert {path: note and note.continues for path, note in space.taken().items()} == {
        "findings/b.md": None, "findings/c.md": "findings/d.md", "findings/d.md": "findings/a.md",
    }  # fmt: skip
    assert did(space, "delete", path="findings/d.md") == {"path": "findings/d.md", "done": "deleted"}
    assert order() == ["a", "c"] and space.notes["findings/c.md"].continues == "findings/a.md"
    did(space, "delete", path="findings/a.md")
    assert space.notes["findings/c.md"].continues is None
    did(space, "view", path="findings/c.md")
    did(space, "delete", path="findings/c.md")
    assert not space.at_hand(3000)  # nothing is left of what was written, opened and deleted


def test_a_note_is_renamed_within_its_folder_and_to_a_free_path() -> None:
    space = made({}, table("a", "A [chunk:1]."))
    for path, says in (
        ("findings/a.md", "is there already"),
        ("nodes/x.md", "stays in its folder"),
        ("x.md", "rename.to: "),
    ):
        assert says in did(space, "rename", path="findings/x.md", to=path)["error"]["message"]
    assert did(space, "rename", path="findings/none.md", to="findings/b.md")["error"]["code"] == "not_found"


def test_the_plan_stays_and_its_body_changes() -> None:
    space = made(question="What is\nx? " + "y" * 300)
    plan = space.notes["plan.md"]
    assert plan.description.startswith("What is x? y") and len(plan.description) == 200 and plan.type == "plan"
    for command, more in (("delete", {}), ("rename", {"to": "findings/p.md"}), ("deprecate", {"reason": "r"})):
        assert "plan.md stays" in did(space, command, path="plan.md", **more)["error"]["message"]
    did(space, "insert", path="plan.md", line=1, content="- x is so [chunk:1]")
    did(space, "str_replace", path="plan.md", old="## Left to look at", new="## Left")
    body = space.notes["plan.md"].body
    assert "has a text" in did(space, "str_replace", path="plan.md", old=body, new="")["error"]["message"]
    assert "- x is so" in space.notes["plan.md"].body
    for more in ({}, {"content": None, "tags": None}):  # without a text, it is the one there is
        shown = did(space, "create", path="plan.md", title="My plan", **more)
        assert shown["path"] == "plan.md" and shown["content"] == space.notes["plan.md"].body and "error" not in shown
    for more in ({"description": "What it is"}, {"body": "- all of it"}):  # which says more than that
        refused = did(space, "create", path="plan.md", title="My plan", **more)
        assert refused["error"]["code"] == "invalid_arguments" and "content" in refused["error"]["message"]
    written = did(space, "create", path="plan.md", title="My plan", content="- all of it [chunk:1]")  # as any note
    assert written["done"] == "created" and space.notes["plan.md"].body == "- all of it [chunk:1]"
    assert (space.notes["plan.md"].title, space.notes["plan.md"].type) == ("Plan", "plan")
    space.planned("Another question?")  # a session has one, made with its first question
    assert space.notes["plan.md"].description == plan.description


def test_a_note_that_was_contradicted_is_kept_and_says_so() -> None:
    space = made({"content": "x" * (NOTE - 9) + "[chunk:1]"}, table("a", "A [chunk:1]."))
    itself = {"path": "findings/x.md", "reason": "r", "replaced_by": "findings/x.md"}
    assert "by another" in did(space, "deprecate", **itself)["error"]["message"]
    did(space, "deprecate", path="findings/x.md", reason="It is not so", replaced_by="findings/a.md")
    note = space.notes["findings/x.md"]
    assert note.status == "deprecated" and note.body.endswith("\n\nDeprecated: It is not so Replaced by findings/a.md.")
    assert f"- [X](findings/x.md): {'x' * 199}… (deprecated)" in space.index()
    for command, more in (("insert", {"line": 0, "content": "x"}), ("deprecate", {"reason": "r"})):
        assert "is deprecated" in did(space, command, path="findings/x.md", **more)["error"]["message"]
    gone = {"path": "findings/a.md", "reason": "r", "replaced_by": "findings/none.md"}
    assert did(space, "deprecate", **gone)["error"]["code"] == "not_found"
    assert did(space, "rename", path="findings/x.md", to="findings/old.md")["done"] == "renamed"


def test_a_note_is_viewed_by_as_many_lines_as_fit() -> None:
    rows = [f"| {n} {'r' * 60} [chunk:1] |" for n in range(80)]
    space = made({"content": "\n".join(rows), "scope": {"all": [ABOUT]}, "sources": [
        {"id": "a", "resource": "chunk:2"}
    ]})  # fmt: skip
    first = did(space, "view", 3000, path="findings/x.md")
    assert first["scope"] == {"all": [ABOUT | {"link": "mention"}]}
    assert "footnotes" not in first  # the body has no mark of one
    read, line = first["content"].split("\n"), first["next"]
    while line:
        more = did(space, "view", 3000, path="findings/x.md", line=line)
        read, line = read + more["content"].split("\n"), more.get("next")
    assert read == rows and "next" not in did(space, "view", path="findings/x.md")
    assert "has 80 lines" in did(space, "view", path="findings/x.md", line=80)["error"]["message"]
    did(space, "create", **FINDING | table("long", "[chunk:1] [^a] " + "\n".join(['"' * 3000, "end"]), sources=[
        {"id": "a", "resource": "chunk:2"}
    ]))  # fmt: skip
    long = did(space, "view", 1000, path="findings/long.md")
    assert long["content"].endswith('""…') and long["next"] == 1 and long["footnotes"] == {"^a": "chunk:2"}
    assert len(json.dumps(long, ensure_ascii=False, separators=(",", ":"))) > 990  # as much of the line as fits
    assert [*space.opened] == ["findings/x.md", "findings/long.md"]
    assert did(space, "view", path="findings/none.md")["error"]["code"] == "not_found"


def test_a_view_keeps_to_its_bound_whatever_the_note_holds() -> None:
    marked = "\n".join(f"| {n}[^s{n}] |" for n in range(80))
    space = made(
        {"content": marked, "sources": [{"id": f"s{n}", "resource": "chunk:1"} for n in range(80)]},
        table("odd", "\x01" * 3000 + " [chunk:1]"),
        table("wide", "[chunk:1]" + "".join(f"[^{'s' * 45}{n}]" for n in range(20)), sources=[
            {"id": f"{'s' * 45}{n}", "resource": "chunk:1"} for n in range(20)
        ]),
        table("scope", "None.", scope={"all": [{"mentions": ["entity:7"] * 120}]}),
    )  # fmt: skip
    first = did(space, "view", 1000, path="findings/x.md")
    assert [*first["footnotes"]] == [f"^s{n}" for n in range(first["next"])]  # of the lines that are shown
    assert did(space, "view", 1000, path="findings/odd.md")["content"].endswith("\x01…")
    for name in ("wide", "scope"):
        assert did(space, "view", 1000, path=f"findings/{name}.md")["error"]["code"] == "too_large"
        assert did(space, "view", 5000, path=f"findings/{name}.md")["content"]


def test_the_index_and_the_log_are_viewed_as_notes_are() -> None:
    space = made({}, {"path": "entities/e.md", "resource": "entity:7", "title": "E"})
    assert did(space, "view")["content"] == space.index() == "\n".join(
        ["- [Plan](plan.md): What is x?", "## findings", "- [X](findings/x.md): It is so.",
         "## entities", "- [E](entities/e.md): It is so."]
    )  # fmt: skip
    wrote = ToolStep(
        seq=1,
        call=1,
        tool="notes",
        input={"command": "create", "content": "b" * 99},
        outcome="ok",
        counts={"chars": 99},
    )
    log = did(space, "view", log=[wrote], path="log.md")["content"]
    assert log.endswith('`notes {"command":"create"}`: 99 chars') and log.startswith("- 20")
    failed = {"input": {"command": "create"}, "error": {"code": "unread", "message": "not read: chunk:5"}}
    refused = ToolStep.model_validate(wrote.model_dump() | failed | {"outcome": "error"})
    assert workspace.entry(refused).endswith('{"command":"create"}`: unread, not read: chunk:5')
    for name in ("index.md", "log.md"):
        assert did(space, "delete", path=name)["error"]["code"] == "not_found"


def test_notes_are_found_by_words_that_all_stand_in_one() -> None:
    space = made({"content": "One line.\nThe Other line [chunk:1]."}, table("a", "Another [chunk:1].", tags=["wide"]))
    found = lambda query: [(one["path"], one["line"]) for one in did(space, "search", query=query)["notes"]]  # noqa: E731
    assert found("LINE other") == [("findings/x.md", "One line.")]
    assert found("wide another") == [("findings/a.md", "Another.")]
    assert found("line another") == [] and len(found(" ")) == 3
    assert "command" in did(space, "find", query="x")["error"]["message"]


def test_a_row_added_to_a_note_that_is_not_there_begins_it() -> None:
    space, row, more = made(), {"content": "| a [chunk:1] |"}, {"content": "| b [chunk:1] |"}
    began = did(space, "insert", path="findings/of-rows.md", **row)
    assert (began["done"], began["index"]) == ("created", "- [of rows](findings/of-rows.md): of rows")
    assert did(space, "insert", path="findings/of-rows.md", title="Another", **more)["done"] == "changed"
    note = space.notes["findings/of-rows.md"]
    assert (note.title, note.body) == ("of rows", "| a [chunk:1] |\n| b [chunk:1] |")  # its title stays
    again = did(space, "insert", path="findings/of-rows.md", **row)["error"]
    assert again["code"] == "conflict" and "in the note already" in again["message"]
    did(space, "insert", path="findings/of-rows.md", content="| a")  # a part of a line is not the line
    assert space.notes["findings/of-rows.md"].body.endswith("\n| a")
    cites = {"content": "So[^s].", "sources": [{"id": "s", "resource": "chunk:1"}]}
    assert did(space, "insert", path="findings/b.md", title="Of B", line=4, **cites)["done"] == "created"
    assert (space.notes["findings/b.md"].title, len(space.notes["findings/b.md"].sources)) == ("Of B", 1)
    assert did(space, "insert", path="entities/e.md", resource="entity:7", **row)["done"] == "created"
    refusal = did(space, "insert", path="others/b.md", **row)["error"]
    assert "path: should be `findings/<name>.md`" in refusal["message"]
    assert did(space, "str_replace", path="findings/c.md", old="a", new="b")["error"]["code"] == "not_found"


@pytest.mark.parametrize(
    ("written", "path"),
    [
        ("findings/Two_words here.md", "findings/two-words-here.md"),
        ("findings/назва_Її.md", "findings/назва-її.md"),
        ("findings/чи\u0306", "findings/чй.md"),  # one letter, written as two signs
        ("Entities/-e-.md", "entities/e.md"),
    ],
)
def test_a_note_s_name_is_kept_in_one_form_and_met_by_any(written: str, path: str) -> None:
    space = made()
    about = {"resource": "entity:7"} if path[0] == "e" else {}
    assert did(space, "create", **FINDING | about | {"path": written})["path"] == path
    assert did(space, "view", path=written)["path"] == path
    assert did(space, "insert", path=written, content="More.")["done"] == "changed"
    assert did(space, "create", **FINDING | {"path": "findings/on.md", "continues": path}).get("error", {}).get(
        "code"
    ) == (None if path[0] == "f" else "invalid_arguments")
    assert did(space, "delete", path=written)["path"] == path


def test_the_index_holds_the_newest_notes_that_fit_and_counts_the_older() -> None:
    space = made(*({"path": f"findings/n-{n}.md", "content": "d" * (200 - 3 * n) + " [chunk:1]"} for n in range(40)),
                 *({"path": f"nodes/n-{n}.md", "resource": "community:2"} for n in range(3)))  # fmt: skip
    text = space.index(2000)
    assert (
        len(text) <= 2000
        and text.count("](nodes/") == 3
        and "findings/n-39.md" in text
        and "findings/n-0.md" not in text
    )
    shown = text.count("](findings/")
    assert shown > 10 and text.endswith(f"Older: {40 - shown} in findings.") and "plan.md" not in text
    assert re.findall(r"findings/n-(\d+)", text) == [str(n) for n in range(40 - shown, 40)]
    assert len(text) > 2000 - 120 - 200  # as many as fit
    assert len(space.index(100)) <= 100 and space.index().count("](") == 44


def test_the_notes_at_hand_are_those_written_and_then_those_opened_the_last_first() -> None:
    kept = made(*(table(n, f"{n} [chunk:1]. {'t' * 1000}") for n in "abcd"))
    space = Workspace(kept.notes.values(), "agent:a@1")  # another turn
    for path in ("a", "b"):
        did(space, "view", path=f"findings/{path}.md")
    did(space, "create", **FINDING)
    did(space, "delete", path="findings/x.md")  # and it is at hand no more
    for path in ("a", "c", "a"):
        did(space, "insert", path=f"findings/{path}.md", line=-1, content=f"more, {len(space.wrote)}")
    names = lambda most: re.findall(r'"path":"findings/(\w)', space.at_hand(most))  # noqa: E731
    assert names(9000) == ["a", "c", "b"]
    text = space.at_hand(3000)
    assert len(text) <= 3000 and names(3000) == ["a", "c"] and text.endswith("Not shown: findings/b.md")


# What an answer has of the notes.


def test_an_included_table_is_copied_with_the_notes_that_continue_it_and_each_mark_as_its_own_reference() -> None:
    row = {"sources": [{"id": "s", "resource": "chunk:1"}]}
    space = made(
        table("a", "| a[^s] |", **row),
        table("b", "| b[^s] |", continues="findings/a.md", sources=[{"id": "s", "resource": "chunk:2"}]),
        table("c", "| c [chunk:3] |", continues="findings/b.md"),
    )
    text = "Here it is [chunk:3]:\n\n[[findings/a.md]]\n\nThat is all [entity:7]."
    found, copies = space.checked(text, LEDGER)
    assert found.text == text and not found.failed
    assert [(one.path, one.under, one.title, one.body) for one in copies] == [
        ("findings/a.md", "findings/a.md", "A", "| a[chunk:1] |"),
        ("findings/b.md", "findings/a.md", "B", "| b[chunk:2] |"),
        ("findings/c.md", "findings/a.md", "C", "| c [chunk:3] |"),
    ]
    whole = workspace.whole(text, copies)
    assert [one.ref for one in LEDGER.citations(whole)] == ["chunk:3", "chunk:1", "chunk:2", "entity:7"]
    assert whole.index("a[chunk:1]") < whole.index("b[chunk:2]") < whole.index("That is all")
    twice = "[[findings/b.md]]\n[[findings/a.md]]\n[[findings/c.md]]\n[[findings/a.md]]"
    found, copies = space.checked(twice, LEDGER)  # each note once, under the first mark that reaches it
    assert [(one.path[9], one.under[9]) for one in copies] == [("b", "b"), ("c", "b"), ("a", "a")]
    assert found.text == "[[findings/b.md]]\n[[findings/a.md]]\n\n" and not found.failed
    did(space, "deprecate", path="findings/b.md", reason="It is not so")
    assert included(space, text) == ["findings/a.md", "findings/c.md"]


def test_a_mark_of_a_note_that_cannot_be_included_fails() -> None:
    space = made({}, table("old", "O [chunk:1]."))
    did(space, "deprecate", path="findings/old.md", reason="It is not so")
    text = "A [chunk:9].\n[[findings/x.md]]\n[[findings/none.md]]\n[[plan.md]]\n[[findings/old.md]]\nIn [[a.md]] text."
    found, copies = space.checked(text, LEDGER)
    assert [one.path for one in copies] == ["findings/x.md"]
    assert found.text == "A.\n[[findings/x.md]]\n\n\n\nIn [[a.md]] text."
    assert found.failed == [("chunk:9", "not read")] + [
        (path, "no note to include") for path in ("findings/none.md", "plan.md", "findings/old.md")
    ]
    assert not found.bare and space.checked("[[findings/none.md]]\n[chunk:1]", LEDGER)[0].bare


def test_a_source_that_a_note_names_bare_is_one_of_its_sources() -> None:
    space = made({"content": "- chunk:1 (a letter): so.\n- to be read: chunk:5"})
    [_, note] = space.notes.values()
    assert note.body.startswith("- chunk:1 (") and [one.resource for one in note.sources] == ["chunk:1"]
    [copy] = space.checked("[[findings/x.md]]", LEDGER)[1]
    assert copy.body == "- [chunk:1] (a letter): so.\n- to be read: chunk:5"


@pytest.mark.parametrize(
    ("line", "left"),
    [
        ("- {}", "{}"),
        ("  2. {}", "{}"),
        ("**{}**", "{}"),
        ("__{}__:", "{}"),
        ("{}.", "{}"),
        ("{} [chunk:1]", "{}\n[chunk:1]"),
        ("* [entity:7] {}, [chunk:1, chunk:2].", "{}\n[entity:7] [chunk:1, chunk:2]"),
        ("{} {}", "{}\n"),
        ("### {}", "{}"),
    ],
)
def test_a_note_s_mark_with_no_word_beside_it_includes_the_note(line: str, left: str) -> None:
    mark, space = "[[findings/x.md]]", made({})
    found, copies = space.checked(f"A.\n{line.replace('{}', mark)}\nB.", LEDGER)
    assert found.text == f"A.\n{left.replace('{}', mark)}\nB." and not found.failed
    assert [one.path for one in copies] == ["findings/x.md"]


def test_a_line_without_a_note_s_mark_stays_as_it_is() -> None:
    text = "# A\n\n---\n - \n[chunk:1]\n```\n* **[entity:7]**.\n"
    found, copies = made({}).checked(text, LEDGER)
    assert found.text == text and not (copies or found.failed)


def test_a_line_that_names_a_note_that_cannot_be_included_is_left_as_a_name() -> None:
    found, copies = made({}).checked("- [[plan.md]]\n- [[findings/none.md]]\n- [[findings/x.md]] [[plan.md]]", LEDGER)
    assert found.text == "- plan.md\n- [[findings/none.md]]\n- findings/x.md plan.md" and not (copies or found.failed)


@pytest.mark.parametrize("line", ["So: {}", "My notes are in {}.", "{} [chunk:1] (a letter)", "- x {}", "| {} |"])
def test_a_note_that_a_sentence_names_is_named_and_not_included(line: str) -> None:
    mark, space = "[[findings/x.md]]", made({})
    found, copies = space.checked(f"A [chunk:1].\n{line.replace('{}', mark)}", LEDGER)
    assert found.text == f"A [chunk:1].\n{line.replace('{}', 'findings/x.md')}" and not (copies or found.failed)
    found, copies = space.checked(f"{mark}\n{line.replace('{}', mark)}", LEDGER)  # beside one that stands alone
    assert [one.path for one in copies] == ["findings/x.md"] and found.text.startswith(f"{mark}\n")
    assert mark not in found.text.removeprefix(mark)


@pytest.mark.parametrize("mark", ["[[[findings/x.md]]]", "[[[[findings/x.md]]]]", "[[[[[findings/x.md]]]]]"])
def test_a_note_s_name_within_a_line_takes_its_brackets_with_it(mark: str) -> None:
    found, copies = made({}).checked(f"In {mark}, as [chunk:1] says.", LEDGER)
    assert re.fullmatch(r"In \[?findings/x.md\]?, as \[chunk:1\] says\.", found.text) and not copies


def test_the_notes_that_a_text_names_are_found_in_time_that_grows_with_its_length() -> None:
    began = time.perf_counter()
    made({}).checked("[" * 100_000, LEDGER)
    made({}).checked(f"[[findings/x.md]]{' ' * 100_000}a", LEDGER)
    assert time.perf_counter() - began < 2


def test_a_path_that_is_no_note_s_stays_as_it_was_written() -> None:
    found, copies = made({}).checked("See [[plan.md]], and [[findings/none.md]].", LEDGER)
    assert found.text == "See plan.md, and [[findings/none.md]]." and not (copies or found.failed)


def test_a_mark_of_a_note_is_read_on_the_line_that_a_failed_source_leaves() -> None:
    found, copies = made({}).checked("So [chunk:1].\n\n[[findings/x.md]] [chunk:9]\n[[plan.md]] [3]", LEDGER)
    assert found.text == "So [chunk:1].\n\n[[findings/x.md]]\n" and [one.path for one in copies] == ["findings/x.md"]
    assert found.failed == [("chunk:9", "not read"), ("3", "no reference"), ("plan.md", "no note to include")]


def test_the_notes_that_an_answer_used_become_stable() -> None:
    kept = made(
        table("a", "A [chunk:1]."), table("b", "B [chunk:2]."), table("c", "C [chunk:3]."), table("d", "D [chunk:1].")
    )
    space = Workspace(kept.notes.values(), "agent:a@1")
    for path in ("a", "b"):
        did(space, "view", path=f"findings/{path}.md")
    did(space, "insert", path="plan.md", line=0, content="As [chunk:1].")
    space.taken()
    copies = space.checked("[[findings/c.md]]", LEDGER)[1]
    assert space.used({"chunk:1"}, copies) == ["findings/c.md", "findings/a.md"]
    assert {path: note and note.status for path, note in space.taken().items()} == {
        "findings/a.md": "stable", "findings/c.md": "stable",
    }  # fmt: skip
    assert space.notes["findings/d.md"].status == "draft"  # it rests on the same, and this turn did not open it
    did(space, "deprecate", path="findings/a.md", reason="It is not so")
    assert space.used({"chunk:1"}, []) == []


# Files.


def parsed(text: str) -> tuple[dict[str, Any], str, dict[str, str]]:
    """A file's front matter, its body, and what its footnotes stand for."""
    _, front, rest = text.split("---\n", 2)
    ends = dict(re.findall(r"^\[\^([^\]]+)\]: (.+)$", rest, re.MULTILINE))
    return yaml.safe_load(front), re.sub(r"(\n\[\^[^\]]+\]: .+)+\n\Z", "", rest).strip("\n"), ends


def test_a_note_as_a_file_reads_back_as_it_was() -> None:
    odd = "A: \"b\" # c \u2028 \x85 'd' {e} \U0001f600"
    space = made(table("a", "A [chunk:1]."), {
        "title": odd, "tags": ["yes", "1", "[x]"], "resource": "entity:7", "continues": "findings/a.md",
        "content": "One[^s].\n\n---\n\nTwo [chunk:2].", "scope": ABOUT,
        "sources": [{"id": "s", "resource": "chunk:1"}],
    })  # fmt: skip
    note = space.notes["findings/x.md"]
    front, body, ends = parsed(bundle.filed(note))
    held = note.model_dump(mode="json", exclude={"path", "body", "updated_at"})
    assert front == held and body == note.body and front["title"] == odd
    assert ends == {"s": "chunk:1", "chunk:2": "chunk:2"}


def test_an_archive_holds_a_file_for_each_note_an_index_and_a_log() -> None:  # criterion 3
    space = made({"content": "One[^s, ^t letter, chunk:3], two [chunk:1, chunk:2].", "sources": [
        {"id": "s", "resource": "chunk:1"}, {"id": "t", "resource": "chunk:2"}
    ]}, table("a", "A [chunk:1]."))  # fmt: skip
    step = ToolStep(seq=1, call=1, tool="search", input={"query": "q"}, outcome="ok", counts={"results": 2})
    packed = zipfile.ZipFile(io.BytesIO(bundle.archive(space, [step])))
    texts = {name: packed.read(name).decode() for name in packed.namelist()}
    assert {*texts} == {"index.md", "log.md", *space.notes}
    assert yaml.safe_load(texts["index.md"].split("---\n")[1]) == {"okf_version": "0.2"}
    assert space.index() in texts["index.md"] and texts["log.md"].endswith('`search {"query":"q"}`: 2 results\n')
    for path in space.notes:
        front, body, ends = parsed(texts[path])
        assert front["type"] and {*re.findall(r"\[\^([^\]]+)\]", body)} <= {*ends}
    assert "One[^s][^t] (letter)[chunk:3], two [chunk:1, chunk:2]." in texts["findings/x.md"]  # a footnote to a mark


# Whatever is asked of it.


def test_after_any_commands_the_rules_hold_and_what_was_taken_is_what_there_is() -> None:  # criteria 1 and 2
    luck, space, kept = random.Random(7), made(), dict[str, Any]()
    paths = [f"{folder}/n-{n}.md" for folder in workspace.FOLDERS for n in range(4)] + ["plan.md"]
    bodies = ["A [chunk:1].", "B [chunk:5].", "C.", "D[^s].", "| e [chunk:2, entity:7] |"]
    done = set()
    for _ in range(3000):
        given = {
            "path": luck.choice(paths), "to": luck.choice(paths), "title": "T",
            "content": luck.choice(bodies), "old": luck.choice(bodies),
            "line": luck.randint(-1, 3),
            "new": luck.choice(bodies), "resource": luck.choice(["entity:7", "community:2", "entity:8", None]),
            "sources": luck.choice([[], [{"id": "s", "resource": luck.choice(["chunk:1", "chunk:5"])}]]),
            "continues": luck.choice([None, None, *paths]), "reason": "r", "query": "a",
            "scope": luck.choice([None, {"all": [ABOUT]}, {"all": [{"in": ["entity:8"]}]}]),
        }  # fmt: skip
        asked = luck.choice(workspace.get_args(workspace.Asked))
        named = {key: given[key] for key in asked.model_fields if key in given}
        [command] = workspace.get_args(asked.model_fields["command"].annotation)
        done.add((command, "error" in did(space, command, **named)))
        kept = {path: note for path, note in (kept | space.taken()).items() if note}
        assert kept == space.notes
    assert {command for command, failed in done if not failed} == {*workspace.DONE, "view", "search"}
    assert sorted(re.findall(r"\]\(([^)]+)\)", space.index())) == sorted(space.notes)
    for path, note in space.notes.items():
        assert note.path == path and all(LEDGER.fault(one.resource) is None for one in note.sources)
        assert note.type != "finding" or note.sources or note.scope
        assert not note.resource or LEDGER.fault(note.resource) is None
        assert not note.continues or note.continues in space.notes
    after = [note.continues for note in space.notes.values() if note.continues]
    assert len(after) == len({*after})


def test_the_tool_says_what_each_command_takes() -> None:
    does, schema = workspace.tool()
    assert (
        "`rename`: path, to;" in does and "`view`: path?, line?;" in does and "`create`: path, title, content," in does
    )
    assert not any("default" in one for one in schema["properties"].values())  # each is one command's
    names = schema["properties"].pop("command")["enum"]
    assert len(names) == 8 and all(f"`{name}`: " in does for name in names)
    assert schema["properties"]["sources"]["items"]["required"] == ["id", "resource"]
