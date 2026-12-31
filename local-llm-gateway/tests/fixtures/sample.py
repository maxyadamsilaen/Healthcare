"""Bounded examples for a deliberately small subset of JSON Schema."""

import json

from jsonschema import Draft202012Validator


def example(schema):
    left = 256
    allowed = {
        "type",
        "title",
        "description",
        "properties",
        "required",
        "additionalProperties",
        "items",
        "enum",
        "minItems",
        "maxItems",
    }

    def validate(node, depth=0):
        if (
            depth > 12
            or not isinstance(node, dict)
            or any(k.startswith("$") for k in node)
        ):
            raise ValueError()
        for sub in node.get("properties", {}).values():
            validate(sub, depth + 1)
        if "items" in node:
            validate(node["items"], depth + 1)
        if set(node) - allowed or isinstance(node.get("additionalProperties"), dict):
            raise ValueError()
        if any(isinstance(item, (list, dict)) for item in node.get("enum", [])):
            raise ValueError()

    def generate(node, depth=0):
        nonlocal left
        left -= 1
        if left < 0:
            raise ValueError()
        kind = node.get("type")
        if isinstance(kind, list):
            kind = kind[0]
        if "enum" in node:
            return node["enum"][0]
        if kind == "object":
            return {
                key: generate(sub, depth + 1)
                for key, sub in node.get("properties", {}).items()
            }
        if kind == "array":
            count = max(node.get("minItems", 0), min(1, node.get("maxItems", 16)))
            if count > 16:
                raise ValueError()
            if not count:
                generate(node["items"], depth + 1)
            return [generate(node["items"], depth + 1) for _ in range(count)]
        return {
            "integer": 1,
            "number": 1.5,
            "string": "demo",
            "null": None,
            "boolean": True,
        }[kind]

    validate(schema)
    value = generate(schema)
    text = json.dumps(value, allow_nan=False)
    if len(text.encode()) > 32768 or not Draft202012Validator(schema).is_valid(value):
        raise ValueError()
    return text
