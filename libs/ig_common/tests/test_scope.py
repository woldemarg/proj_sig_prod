"""A scope's clauses are told apart by their key (`ig_common.scope`): an error lies in the form that was meant, and a
scope that was read is written back as it came. What a scope selects is tested with navigation."""

import warnings
from typing import Any

import pytest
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
        ({"in": ["chunk:1"], "text": ["alp"]}, [()]),
        ({"about": 1}, [()]),
        ("chunk:1", [()]),
    ],
)
def test_an_error_lies_in_the_form_whose_key_the_clause_holds(clause: Any, places: list[tuple[Any, ...]]) -> None:
    with pytest.raises(ValidationError) as raised:
        Scope.model_validate({"all": [clause]})
    found = [one["loc"][2:] for one in raised.value.errors()]
    assert found == places
