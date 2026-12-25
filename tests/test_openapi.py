"""Each API's OpenAPI document, generated from its code, equals its committed contract (10 §11).

The comparison is per operation: parameters, security, request body and responses, with every schema reduced to what
a client relies on: types, properties, required fields, constraints, formats, defaults, and whether a required value
may be null. An optional value that is absent and one that is null say the same, so nullability is compared only
where a value is required. A value of several types is compared as the set of their shapes. Operations the contract
marks `x-implemented-in` are not compared until their stage, and a security scheme only once a compared operation
names it.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi import FastAPI
from ig_coordinator import api
from ig_description import __main__ as description
from ig_ingestion import api as ingestion
from ig_llm_gateway import api as gateway
from ig_navigation import api as navigation

CONTRACTS = Path(__file__).resolve().parents[1] / "docs" / "ssd" / "contracts"
LATER = {
    "agent": [  # its packages, docs/plans/agent-service.md
        ("A5.1", "delete /v1/corpora/{corpus_id}/agent/sessions/{session_id}"),
        ("A5.1", "get /diagnostics"),
        ("A5.1", "get /health"),
        ("A5.1", "get /metrics"),
        ("A5.1", "get /ready"),
        ("A5.1", "get /v1/corpora/{corpus_id}/agent/sessions"),
        ("A5.1", "get /v1/corpora/{corpus_id}/agent/sessions/{session_id}"),
        ("A5.1", "post /v1/corpora/{corpus_id}/agent/sessions"),
        ("A5.4", "get /v1/corpora/{corpus_id}/agent/sessions/{session_id}/turns/{turn_id}"),
        ("A5.4", "post /v1/corpora/{corpus_id}/agent/sessions/{session_id}/turns"),
        ("A5.4", "post /v1/corpora/{corpus_id}/agent/sessions/{session_id}/turns/{turn_id}:cancel"),
        ("A5.7", "get /v1/corpora/{corpus_id}/agent/sessions/{session_id}/workspace"),
    ],
    "coordinator": [
        ("Stage 10", "get /v1/corpora/{corpus_id}/events:stream"),  # sorted as text
        ("Stage 5", "put /v1/aliases/{alias}"),
    ],
    "description": [],
    "ingestion": [],
    "llm-gateway": [],
    "navigation": [],
}
APIS: dict[str, Callable[[], FastAPI]] = {
    "coordinator": lambda: api.create("postgresql://unused"),
    "description": lambda: description.create("postgresql://unused"),
    "ingestion": lambda: ingestion.create("postgresql://unused", Path("unused"), 4096, {"text/plain"}, 400),
    "llm-gateway": lambda: gateway.create(gateway.Config(backends={}, callers={}, routes={}), {}, 4096),
    "navigation": lambda: navigation.create("postgresql://unused", 1, 1, 1.0),
}
METHODS = {"get", "put", "post", "patch", "delete"}
KEYWORDS = {
    "pattern",
    "enum",
    "const",
    "minimum",
    "maximum",
    "minLength",
    "maxLength",
    "minItems",
    "maxItems",
    "format",
    "default",
}


def surface(doc: dict[str, Any], implemented_only: bool) -> dict[str, Any]:
    def resolve(node: dict[str, Any]) -> dict[str, Any]:
        while "$ref" in node:
            _, _, kind, name = node["$ref"].split("/")
            node = doc["components"][kind][name]
        return node

    def optional(reduced: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in reduced.items() if k != "nullable" and (k, v) != ("default", None)}

    def shape(schema: dict[str, Any]) -> dict[str, Any]:
        schema = resolve(schema)
        constraints = {k: schema[k] for k in KEYWORDS if k in schema}
        if "allOf" in schema:
            parts = [shape(part) for part in schema["allOf"]]
            properties = {k: v for part in parts for k, v in part["properties"].items()}
            required = sorted(name for part in parts for name in part["required"])
            return {"type": "object", "nullable": False, "properties": properties, "required": required}
        if options := schema.get("anyOf", schema.get("oneOf")):
            kept = [o for o in options if resolve(o).get("type") != "null"]
            nullable = {"nullable": len(kept) < len(options)}
            if len(kept) > 1:
                shapes = sorted((shape(option) for option in kept), key=lambda one: json.dumps(one, sort_keys=True))
                return {"one_of": shapes} | nullable | constraints
            return shape(kept[0]) | nullable | constraints
        kind = schema.get("type")
        nullable = isinstance(kind, list) and "null" in kind
        if nullable and "enum" in constraints:  # JSON Schema checks an enum apart from the type, so it lists null too
            constraints["enum"] = [value for value in constraints["enum"] if value is not None]
        if isinstance(kind, list):
            [kind] = [k for k in kind if k != "null"]
        reduced = {"type": kind, "nullable": nullable} | constraints
        if kind == "array":
            reduced["items"] = shape(schema["items"])
        if kind == "object":
            required = sorted(schema.get("required", []))
            properties = schema.get("properties", {}).items()
            reduced["properties"] = {k: shape(v) if k in required else optional(shape(v)) for k, v in properties}
            reduced["required"] = required
            if schema.get("additionalProperties") is False:
                reduced["closed"] = True  # an unknown key is refused
            if isinstance(schema.get("additionalProperties"), dict):
                reduced["values"] = shape(schema["additionalProperties"])
        return reduced

    def content(node: dict[str, Any]) -> dict[str, Any]:
        return {media: shape(c.get("schema", {})) for media, c in resolve(node).get("content", {}).items()}

    operations = {}
    for path, item in doc["paths"].items():
        for method, op in item.items():
            if method not in METHODS or (implemented_only and "x-implemented-in" in op):
                continue
            parameters = [resolve(p) for p in item.get("parameters", []) + op.get("parameters", [])]
            operations[f"{method} {path}"] = {
                "parameters": sorted(
                    (p["name"].lower(), p["in"], p.get("required", False), repr(optional(shape(p["schema"]))))
                    for p in parameters
                ),
                "security": op.get("security", doc.get("security")) or None,
                "body": content(op["requestBody"]) if "requestBody" in op else None,
                "responses": {code: content(r) for code, r in op["responses"].items()},
            }
    named = {name for op in operations.values() for need in op["security"] or [] for name in need}
    schemes = {
        k: tuple(v.get(field) for field in ("type", "in", "name", "scheme"))
        for k, v in doc["components"].get("securitySchemes", {}).items()
        if k in named
    }
    return {"operations": operations, "security_schemes": schemes}


@pytest.mark.parametrize("service", APIS)
def test_the_generated_openapi_equals_the_committed_contract_for_the_implemented_operations(service: str) -> None:
    contract = CONTRACTS / f"{service}.openapi.yaml"
    committed = surface(yaml.safe_load(contract.read_text(encoding="utf-8")), implemented_only=True)
    document = APIS[service]().openapi()
    generated = surface(document, implemented_only=False)
    assert not {"HTTPValidationError", "ValidationError"} & set(document["components"]["schemas"])  # no 422 left
    assert generated["security_schemes"] == committed["security_schemes"]
    assert sorted(generated["operations"]) == sorted(committed["operations"])
    for operation, expected in committed["operations"].items():
        assert generated["operations"][operation] == expected, operation


@pytest.mark.parametrize("service", sorted(path.name.split(".")[0] for path in CONTRACTS.glob("*.openapi.yaml")))
def test_the_contract_marks_only_the_operations_of_later_stages(service: str) -> None:
    doc = yaml.safe_load((CONTRACTS / f"{service}.openapi.yaml").read_text(encoding="utf-8"))
    later = sorted(
        (op["x-implemented-in"], f"{method} {path}")
        for path, item in doc["paths"].items()
        for method, op in item.items()
        if method in METHODS and "x-implemented-in" in op
    )
    assert later == LATER[service]
    surface(doc, implemented_only=False)  # every reference of a later operation resolves too
