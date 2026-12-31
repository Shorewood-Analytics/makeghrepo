"""The v1 library contract is data only. No plugin evaluation, arbitrary URLs or commands."""

from __future__ import annotations

import json
import re

from .api import require

SENSITIVE = re.compile(
    r"(?i)-----BEGIN |github_pat_|gh[pousr]_[a-z0-9]{8,}|AKIA[A-Z0-9]{16}|"
    r"\b(?:authorization|password|token|secret|api[_-]?key)\b[\"']?\s*[:=]|"
    r"\b(?:bearer|basic)\s+\S{12,}|[\w.+-]{1,64}@[\w.-]{1,253}\.[a-z]{2,}|"
    r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)|op://|\.makeghrepo/binding\.json"
)
FIELDS = {"schema_version", "version", "repository_id", "capabilities"}
INDEX = {"path", "repository", "revision", "split"}


def _schema(schema: dict):
    require(
        schema["type"] == "object"
        and schema["additionalProperties"] is False
        and set(schema) == {"type", "properties", "required", "additionalProperties"}
        and isinstance(schema["properties"], dict)
        and 0 < len(schema["properties"]) <= 32
        and isinstance(schema["required"], list)
        and len(set(schema["required"])) == len(schema["required"])
        and set(schema["required"]) <= schema["properties"].keys(),
        "Invalid object schema",
    )
    for name, prop in schema["properties"].items():
        kind = prop["type"]
        require(
            re.fullmatch(r"[a-z][a-z0-9_]{0,39}", name)
            and (
                (kind == "boolean" and set(prop) == {"type"})
                or (
                    kind == "string"
                    and set(prop) == {"type", "maxLength"}
                    and type(prop["maxLength"]) is int
                    and 0 < prop["maxLength"] <= 8192
                )
                or (
                    kind == "integer"
                    and set(prop) <= {"type", "minimum", "maximum"}
                    and all(type(prop[key]) is int for key in prop.keys() - {"type"})
                    and prop.get("minimum", -float("inf")) <= prop.get("maximum", float("inf"))
                )
            ),
            "Invalid field in capability schema",
        )


def validate(resource: dict, repo_id: int, command: str, *, indexed=False):
    require(
        set(resource) == (FIELDS | INDEX if indexed else FIELDS)
        and resource["schema_version"] == 1
        and resource["repository_id"] == repo_id
        and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", resource["version"])
        and isinstance(resource["capabilities"], list)
        and 0 < len(resource["capabilities"]) <= 64
        and not SENSITIVE.search(json.dumps(resource, ensure_ascii=False)),
        "Invalid resource descriptor",
    )
    seen = set()
    for capability in resource["capabilities"]:
        name = capability["name"]
        require(
            set(capability)
            == {"name", "description", "inputSchema", "outputSchema", "invocation", "schedule"}
            and re.fullmatch("[a-z][a-z0-9_]{0,39}", name)
            and name not in seen
            and isinstance(capability["description"], str)
            and 0 < len(capability["description"]) <= 240,
            "Invalid capability contract",
        )
        seen.add(name)
        _schema(capability["inputSchema"])
        _schema(capability["outputSchema"])
        schedule = capability["schedule"]
        require(
            capability["invocation"]
            == {
                "workflow": "invoke.yml",
                "inputs": ["operation", "payload", "revision"],
                "result": "result/result.json",
                "cli": [command, name],
                "mcp": {"transport": "stdio", "tool": name},
                "http": {
                    "method": "POST",
                    "path": f"/v1/{name}",
                    "contentType": "application/json",
                },
                "wasm": name,
            }
            and set(schedule) == {"supported", "trigger", "default", "variable", "utc"}
            and schedule["supported"] is True
            and schedule["trigger"] == "caller or public workflow"
            and schedule["default"] == "off"
            and re.fullmatch(r"PUBLIC_[A-Z0-9_]+", schedule["variable"])
            and re.fullmatch(r"[0-9*/ ,\-]{9,80}", schedule["utc"]),
            "Unsupported invocation or schedule",
        )


def check_object(value: dict, schema: dict) -> None:
    error = "JSON does not match the registered public interface"
    require(
        isinstance(value, dict)
        and set(schema["required"]) <= value.keys() <= schema["properties"].keys(),
        error,
    )
    for name, item in value.items():
        spec = schema["properties"][name]
        require(type(item) is {"string": str, "integer": int, "boolean": bool}[spec["type"]], error)
        if isinstance(item, str):
            require(len(item) <= spec.get("maxLength", 8192), error)
        if type(item) is int:
            require(spec.get("minimum", item) <= item <= spec.get("maximum", item), error)
