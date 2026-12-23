#!/usr/bin/env python3
"""Validate benchmark dashboard metadata and submission manifests."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any


def artifact_sha256(path: Path) -> str:
    """Hash report bytes with line endings normalized to LF for portability.

    Git checkouts and Python file writes on Windows can produce CRLF while the
    same report uses LF on Unix. Normalizing line endings keeps a manifest's
    artifact hash identical across platforms.
    """
    data = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(data).hexdigest()


def validate_manifest_data(
    manifest: Any,
    schema: dict[str, Any],
    *,
    root: Path | None = None,
) -> list[str]:
    """Validate a submission manifest against the subset of JSON Schema we use.

    When ``root`` is given and the manifest claims ``verified_in_repo``, also
    require the artifact to exist under the repository root and match its
    recorded SHA-256.
    """
    errors = _validate_instance(manifest, schema, "$")
    if errors or root is None or not isinstance(manifest, dict):
        return errors
    verification = manifest.get("verification", {})
    if verification.get("status") != "verified_in_repo":
        return errors
    artifact = manifest.get("artifact", {})
    relative = artifact.get("path")
    if not isinstance(relative, str) or not relative:
        return ["$.artifact.path: required for verified_in_repo manifests"]
    artifact_path = root / relative
    if not artifact_path.is_file():
        return [f"$.artifact.path: file does not exist: {relative}"]
    digest = artifact_sha256(artifact_path)
    expected = artifact.get("sha256")
    if digest != expected:
        return [
            f"$.artifact.sha256: expected {digest} for {relative}, got {expected}"
        ]
    return errors


def validate_manifest_file(root: Path, manifest_path: Path) -> list[str]:
    schema_path = root / "benchmarks" / "dashboard" / "submission.schema.json"
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [str(exc)]
    return validate_manifest_data(manifest, schema, root=root)


def validate_status_data(status: Any) -> list[str]:
    """Check the curated status panel has the fields the dashboard renders."""
    if not isinstance(status, dict):
        return ["status.json: top level must be an object"]
    errors: list[str] = []
    if not isinstance(status.get("as_of"), str) or not status["as_of"]:
        errors.append("status.json: as_of must be a non-empty string")
    items = status.get("items")
    if not isinstance(items, list) or not items:
        errors.append("status.json: items must be a non-empty list")
        return errors
    allowed = {
        "done",
        "in_progress",
        "next",
        "known_gap",
        "not_adopted",
        "opt_in",
        "blocked",
    }
    for index, item in enumerate(items):
        path = f"status.json items[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{path}: must be an object")
            continue
        for key in ("area", "status", "summary", "links"):
            if key not in item:
                errors.append(f"{path}: missing {key}")
        if item.get("status") not in allowed:
            errors.append(f"{path}: unknown status {item.get('status')!r}")
        for key in ("area", "summary"):
            if key in item and (
                not isinstance(item[key], str) or not item[key].strip()
            ):
                errors.append(f"{path}: {key} must be a non-empty string")
        links = item.get("links")
        if not isinstance(links, list):
            errors.append(f"{path}: links must be a list")
            continue
        for link_index, link in enumerate(links):
            link_path = f"{path}.links[{link_index}]"
            if not isinstance(link, dict):
                errors.append(f"{link_path}: must be an object")
                continue
            if not isinstance(link.get("label"), str) or not link["label"]:
                errors.append(f"{link_path}: label must be a non-empty string")
            if not isinstance(link.get("url"), str) or not link["url"]:
                errors.append(f"{link_path}: url must be a non-empty string")
    return errors


def _validate_instance(value: Any, schema: dict[str, Any], path: str) -> list[str]:
    errors: list[str] = []
    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: must equal {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: must be one of {schema['enum']!r}")
        return errors
    expected = schema.get("type")
    if expected is not None and not _matches_type(value, expected):
        return [f"{path}: expected {expected}, got {type(value).__name__}"]

    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for required in schema.get("required", []):
            if required not in value:
                errors.append(f"{path}: missing required property {required!r}")
        if schema.get("additionalProperties") is False:
            for key in value:
                if key not in properties:
                    errors.append(f"{path}: unexpected property {key!r}")
        for key, child in value.items():
            if key in properties:
                errors.extend(
                    _validate_instance(child, properties[key], f"{path}.{key}")
                )
    elif isinstance(value, list):
        minimum = schema.get("minItems")
        if minimum is not None and len(value) < minimum:
            errors.append(f"{path}: must contain at least {minimum} item(s)")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for index, child in enumerate(value):
                errors.extend(
                    _validate_instance(child, item_schema, f"{path}[{index}]")
                )
    elif isinstance(value, str):
        minimum = schema.get("minLength")
        if minimum is not None and len(value) < minimum:
            errors.append(f"{path}: must be at least {minimum} character(s)")
        pattern = schema.get("pattern")
        if pattern is not None and re.search(pattern, value) is None:
            errors.append(f"{path}: does not match pattern {pattern!r}")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        minimum = schema.get("minimum")
        if minimum is not None and value < minimum:
            errors.append(f"{path}: must be >= {minimum}")
    return errors


def _matches_type(value: Any, expected: Any) -> bool:
    if isinstance(expected, list):
        return any(_matches_type(value, item) for item in expected)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "null":
        return value is None
    return False
