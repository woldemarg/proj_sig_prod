"""A tool call that a model writes as text in place of an answer (13 §7.1): which texts hold one, and which only speak
of a tool or quote code."""

import time

import pytest
from ig_agent import held, replies, workspace
from ig_agent.results import Result
from ig_agent.transcript import ToolStep

CALLED = ToolStep(seq=1, call=1, tool="search", input={"query": "Alpha"}, outcome="ok", counts={"results": 2})
FACETED = held.Had(("facet", '{"by":"entity"}'), Result('{"groups":[]}'))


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
        'I will read its description.\n\nслово `describe {"node_ref":"concept:19"}`',  # and a word that strayed there
        'I search.\n\nthought\n<search>\n{"k":20,"query":"Alpha"}\n</search>\n\nthought\n<results>\n[chunk:3] 9 l.',
        '<search>{"limit": 5, "query": "Alpha"}</search>',
        'I will search.\n\nthought\n\n```json\n[\n  {\n    "facet": {\n      "text": [\n        "Alpha"\n      ],\n'
        '      "scope": {\n        "all": []\n      }\n    },\n    "mode": "lexical"\n  }\n]\n```\n\nthought\nNothing.',
        'I will look.\n\n[{"facet": {"text": ["Alpha"], "by": "concept"}}]',
    ],
)
def test_a_call_that_a_text_holds_is_known(text: str) -> None:
    assert replies.writes(text)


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
        "The page has a <search> box and a <map>{{ rows }}</map> [chunk:8].",
        'The docs say <map>{"query": "x"}</map> is invalid [chunk:1].',  # an argument of another tool
        'See <search>{"limit": 5}</search> in the UI [chunk:1].',
        'Nothing was found.\n\nI looked by `search {"query": "Alpha"}`',
        'Its file opens with {"search": {"fuzzy": 1, "query": "Alpha"}} and no more [chunk:8].',
        'The file has:\n\n{"map": {"zoom": 4}, "title": "Overview", "query": "Alpha"}\n\n[chunk:8]',
        'The file has:\n\n{"map": {"name": "base"}}\n\n[chunk:8]',  # another tool's argument
        'The file has:\n\n{"search": {"fuzzy": true, "in": {"query": "Alpha"}}}\n\n[chunk:8]',
        'Settings:\n\n```json\n{\n  "map": {\n    "zoom": 4\n  },\n  "search": {"fuzzy": true}\n}\n```\n\n[chunk:8]',
        "So I looked:\n\n"
        + workspace.entry(CALLED)
        + "\n"
        + held.material([FACETED]),  # as the log and a result say it
        "",
    ],
)
def test_a_text_that_names_a_tool_or_quotes_code_holds_no_call(text: str) -> None:
    assert not replies.writes(text)


def test_a_long_run_of_blanks_or_of_empty_lines_costs_no_time() -> None:
    for run in ("search" + " " * 40_000 + "x", "a" + " \n\n" * 13_000, "\n" * 40_000):
        began = time.perf_counter()
        assert not replies.writes(run) and time.perf_counter() - began < 1
