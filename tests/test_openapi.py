"""The coordinator's OpenAPI document, generated from its code, equals the committed contract (10 §11).

The comparison is per operation: parameters, security, request body and responses, with every schema reduced to its
shape (types, properties and required fields). Operations the contract marks `x-implemented-in` are not compared until
their stage. FastAPI's own `422` response is dropped: the API answers a malformed request with `400 invalid_request`.
"""

from pathlib import Path
from typing import Any

import yaml
from ig_coordinator import api

CONTRACT = Path(__file__).resolve().parents[1] / "docs" / "ssd" / "contracts" / "coordinator.openapi.yaml"
METHODS = {"get", "put", "post", "patch", "delete"}


def surface(doc: dict[str, Any], implemented_only: bool) -> dict[str, Any]:
    def resolve(node: dict[str, Any]) -> dict[str, Any]:
        while "$ref" in node:
            _, _, kind, name = node["$ref"].split("/")
            node = doc["components"][kind][name]
        return node

    def shape(schema: dict[str, Any]) -> Any:
        schema = resolve(schema)
        if "allOf" in schema:
            parts = [shape(part) for part in schema["allOf"]]
            return {
                "properties": {k: v for part in parts for k, v in part["properties"].items()},
                "required": sorted(name for part in parts for name in part["required"]),
            }
        options = [s for s in schema.get("anyOf", schema.get("oneOf", [])) if resolve(s).get("type") != "null"]
        if options:  # a nullable value: its one other option
            return shape(options[0])
        kind = schema.get("type")
        if isinstance(kind, list):
            [kind] = [k for k in kind if k != "null"]
        if kind == "array":
            return [shape(schema["items"])]
        if kind == "object":
            properties = {k: shape(v) for k, v in schema.get("properties", {}).items()}
            return {"properties": properties, "required": sorted(schema.get("required", []))}
        return kind

    def content(node: dict[str, Any]) -> dict[str, Any]:
        return {media: shape(c.get("schema", {})) for media, c in resolve(node).get("content", {}).items()}

    operations = {}
    for path, item in doc["paths"].items():
        for method, op in item.items():
            if method not in METHODS or (implemented_only and "x-implemented-in" in op):
                continue
            parameters = [resolve(p) for p in item.get("parameters", []) + op.get("parameters", [])]
            operations[f"{method} {path}"] = {
                "parameters": sorted((p["name"].lower(), p["in"], p.get("required", False)) for p in parameters),
                "security": sorted({name for requirement in op.get("security", []) for name in requirement}),
                "body": content(op["requestBody"]) if "requestBody" in op else None,
                "responses": {code: content(r) for code, r in op["responses"].items() if code != "422"},
            }
    schemes = {k: (v["type"], v["in"], v["name"]) for k, v in doc["components"].get("securitySchemes", {}).items()}
    return {"operations": operations, "security_schemes": schemes}


def test_the_generated_openapi_equals_the_committed_contract_for_the_implemented_operations() -> None:
    committed = surface(yaml.safe_load(CONTRACT.read_text(encoding="utf-8")), implemented_only=True)
    generated = surface(api.create("postgresql://unused").openapi(), implemented_only=False)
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
