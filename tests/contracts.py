"""Validation of jobs and events against the contract files, read in place from `docs/ssd/contracts` (10 §11).

`validator("jobs")` or `validator("events")` checks types, patterns and the formats `uuid` and `date-time`. The tests
validate every job and event they produce with it, and give it to the worker library as its validator: images carry no
contract files (IM-08).
"""

import functools
import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

CONTRACTS = Path(__file__).resolve().parents[1] / "docs" / "ssd" / "contracts"


@functools.cache
def validator(name: str) -> Draft202012Validator:
    """The validator of `<name>.schema.json`; the other contract files resolve its `$ref`s."""
    schemas = {path.name: json.loads(path.read_text(encoding="utf-8")) for path in CONTRACTS.glob("*.schema.json")}
    registry: Registry = Registry().with_resources(
        (schema["$id"], Resource.from_contents(schema)) for schema in schemas.values()
    )
    return Draft202012Validator(schemas[f"{name}.schema.json"], registry=registry, format_checker=FormatChecker())


def validate(name: str, document: dict[str, Any]) -> None:
    """Raises if `document` breaks contract `name`; the worker library's `validate` callable."""
    validator(name).validate(document)
