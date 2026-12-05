"""The coordinator's OpenAPI document, generated from its code, equals the committed contract (10 §11).

The comparison is per operation: parameters, security, request body and responses, with every schema reduced to what
a client relies on: types, properties, required fields, constraints, formats, defaults, and whether a required value
may be null. An optional value that is absent and one that is null say the same, so nullability is compared only
where a value is required. Operations the contract marks `x-implemented-in` are not compared until their stage.
"""

from pathlib import Path
from typing import Any

import yaml
from ig_coordinator import api

CONTRACT = Path(__file__).resolve().parents[1] / "docs" / "ssd" / "contracts" / "coordinator.openapi.yaml"
METHODS = {"get", "put", "post", "patch", "delete"}
KEYWORDS = ("pattern", "enum", "minimum", "maximum", "minLength", "maxLength", "format", "default")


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
            [option] = [o for o in options if resolve(o).get("type") != "null"]
            return shape(option) | {"nullable": len(options) > 1} | constraints
        kind = schema.get("type")
        nullable = isinstance(kind, list) and "null" in kind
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
                "security": op.get("security"),
                "body": content(op["requestBody"]) if "requestBody" in op else None,
                "responses": {code: content(r) for code, r in op["responses"].items()},
            }
    schemes = {k: (v["type"], v["in"], v["name"]) for k, v in doc["components"].get("securitySchemes", {}).items()}
    return {"operations": operations, "security_schemes": schemes}


def test_the_generated_openapi_equals_the_committed_contract_for_the_implemented_operations() -> None:
    committed = surface(yaml.safe_load(CONTRACT.read_text(encoding="utf-8")), implemented_only=True)
    document = api.create("postgresql://unused").openapi()
    generated = surface(document, implemented_only=False)
    assert not {"HTTPValidationError", "ValidationError"} & set(document["components"]["schemas"])  # no 422 left
    assert generated["security_schemes"] == committed["security_schemes"]
    assert sorted(generated["operations"]) == sorted(committed["operations"])
    for operation, expected in committed["operations"].items():
        assert generated["operations"][operation] == expected, operation


def test_the_contract_marks_only_the_operations_of_later_stages() -> None:
    doc = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    later = sorted(
        (op["x-implemented-in"], f"{method} {path}")
        for path, item in doc["paths"].items()
        for method, op in item.items()
        if method in METHODS and "x-implemented-in" in op
    )
    assert later == [
        ("Stage 3", "get /v1/corpora/{corpus_id}/campaigns/{campaign_id}"),
        ("Stage 3", "post /v1/corpora/{corpus_id}/campaigns"),
        ("Stage 5", "put /v1/aliases/{alias}"),
        ("Stage 6", "post /v1/corpora/{corpus_id}/analytics:run"),
        ("Stage 9", "get /v1/corpora/{corpus_id}/events:stream"),
    ]
