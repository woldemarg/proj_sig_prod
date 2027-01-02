"""A scope's clauses are told apart by their key (`ig_common.scope`): an error lies in the form that was meant, and a
scope that was read is written back as it came, but a clause of `all` that holds several forms, which is read as a
clause for each. What a scope selects is tested with navigation."""

import warnings
from typing import Any

import pytest
from ig_common import scope
from ig_common.scope import Scope
from pydantic import ValidationError

CLAUSES: list[dict[str, Any]] = [
    {"in": ["chunk:1"]},
    {"mentions": ["entity:5"], "link": "any"},
    {"text": ["AB-14"], "within": "document"},
    {"dated": {"from": "2024-01-01"}},
    {"kind": ["report"]},
    {"any": [{"in": ["concept:2"]}, {"text": ["alp"]}]},
    {"not": {"kind": ["report"]}},
]


def test_a_scope_is_written_back_as_it_was_read() -> None:
    read = Scope.model_validate({"all": CLAUSES})
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # pydantic's word that it could not tell a form
        assert read.model_dump(by_alias=True, exclude_unset=True) == {"all": CLAUSES}


@pytest.mark.parametrize(
    ("clause", "places"),
    [
        ({"in": ["entity:5", "chunk:1", "x"]}, [("<in>", "in", 0), ("<in>", "in", 2)]),
        (
            {"any": [{"text": ["a"]}, {"in": []}]},
            [("<any>", "any", 0, "<text>", "text", 0), ("<any>", "any", 1, "<in>", "in")],
        ),
        ({"not": {"any": []}}, [("<not>", "not")]),
        ({"mentions": ["entity:5"], "text": ["alp"], "within": "document"}, [()]),  # which of the two it widens
        ({"in": ["chunk:1"], "kind": ["report"], "link": "name"}, [()]),  # no form that `link` goes with
        ({"in": ["chunk:1"], "text": ["alp"], "within": "document", "link": "any"}, [()]),
        ({"in": ["chunk:1"], "text": ["alp"], "about": 1}, [()]),
        ({"any": [{"text": ["alp"], "in": ["chunk:1"]}, {"text": ["bet"]}]}, [("<any>", "any", 0)]),  # either, or both?
        ({"not": {"text": ["alp"], "kind": ["report"]}}, [("<not>", "not")]),
        ({"in": ["x"], "text": ["alp"]}, [("<in>", "in", 0)]),  # in the clause as it was sent
        ({"mentions": ["entity:5"], "text": "alp", "kind": []}, [("<text>", "text")]),  # the first part that is wrong
        ({"about": 1}, [()]),
        ("chunk:1", [()]),
    ],
)
def test_an_error_lies_in_the_form_whose_key_the_clause_holds(clause: Any, places: list[tuple[Any, ...]]) -> None:
    with pytest.raises(ValidationError) as raised:
        Scope.model_validate({"all": [clause]})
    found = [one["loc"][2:] for one in raised.value.errors()]
    assert found == places


def test_the_keys_beside_a_form_s_own_are_those_that_the_forms_take() -> None:
    forms = (scope.In, scope.Mentions, scope.Text, scope.Dated, scope.Kind, scope.AnyOf, scope.Not)
    beside = dict[str, tuple[str, ...]]()
    for form, model in zip(scope.FORMS, forms, strict=True):
        for name, field in model.model_fields.items():
            if (key := field.alias or name) != form:
                beside[key] = (*beside.get(key, ()), form)
    assert beside == scope.BESIDE


ONE, WIDE = {"in": ["chunk:1"]}, {"within": "document"}
FIVE, ALP, DAY, KIND = {"mentions": ["entity:5"]}, {"text": ["alp"]}, {"dated": {"to": "2024-01-01"}}, {"kind": ["k"]}
EITHER, NONE = {"any": [{"in": ["concept:2"]}, {"text": ["bet"]}]}, {"not": {"kind": ["report"]}}


@pytest.mark.parametrize(
    ("clause", "read"),
    [
        (ALP | ONE, [ONE, ALP]),  # in the order of the forms, whatever the clause's
        (ALP | FIVE, [FIVE, ALP]),
        (ALP | FIVE | {"link": "name"}, [FIVE | {"link": "name"}, ALP]),  # `link` is of `mentions` alone
        (ONE | FIVE | KIND | {"link": "any"} | WIDE, [ONE, FIVE | {"link": "any"} | WIDE, KIND]),
        (FIVE | KIND | WIDE, [FIVE | WIDE, KIND]),  # `within` is of the one of `mentions` and `text` that is there
        (ALP | DAY | WIDE, [ALP | WIDE, DAY]),
        (ONE | FIVE | ALP | DAY | KIND, [ONE, FIVE, ALP, DAY, KIND]),
        (ALP | NONE | EITHER, [ALP, EITHER, NONE]),
        (FIVE | DAY | NONE | EITHER | {"link": "name"} | WIDE, [FIVE | {"link": "name"} | WIDE, DAY, EITHER, NONE]),
    ],
)
def test_a_clause_of_all_with_several_forms_is_read_as_a_clause_for_each(
    clause: dict[str, Any], read: list[dict[str, Any]]
) -> None:
    several = Scope.model_validate({"all": [KIND, clause, DAY]})  # its place among the others is kept
    assert several == Scope.model_validate({"all": [KIND, *read, DAY]})
    assert several.model_dump(by_alias=True, exclude_unset=True) == {"all": [KIND, *read, DAY]}


def test_a_scope_holds_eight_clauses_after_those_of_several_forms_are_read() -> None:
    assert len(Scope.model_validate({"all": [ALP | ONE] * 4}).all) == 8
    with pytest.raises(ValidationError) as raised:
        Scope.model_validate({"all": [*[ALP | ONE] * 4, KIND]})
    assert [(one["loc"], one["type"]) for one in raised.value.errors()] == [(("all",), "too_long")]
    assert "at most 8" in raised.value.errors()[0]["msg"]


def test_an_error_after_a_clause_of_several_forms_lies_where_it_was_sent() -> None:
    with pytest.raises(ValidationError) as raised:
        Scope.model_validate({"all": [ALP | ONE, {"in": ["x"]}]})
    assert [one["loc"] for one in raised.value.errors()] == [("all", 1, "<in>", "in", 0)]


def test_the_schema_of_a_scope_knows_one_form_a_clause() -> None:
    schema = Scope.model_json_schema()
    assert {*schema["properties"]} == {"all"} and schema["properties"]["all"]["maxItems"] == 8
    assert [form["$ref"].rpartition("/")[2] for form in schema["properties"]["all"]["items"]["oneOf"]] == [
        "In", "Mentions", "Text", "Dated", "Kind", "AnyOf", "Not",
    ]  # fmt: skip
