#!/usr/bin/env python3
"""Validate an AI-SSAS ProcessingRun manifest against its versioned schema."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from jsonschema import Draft202012Validator, FormatChecker


DEFAULT_SCHEMA = Path(__file__).with_name("contracts") / "run-manifest.schema.json"


def load_json(path: Path) -> object:
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def format_path(parts: Sequence[object]) -> str:
    if not parts:
        return "$"
    result = "$"
    for part in parts:
        result += f"[{part}]" if isinstance(part, int) else f".{part}"
    return result


def validate_manifest(manifest: object, schema: object) -> list[str]:
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    errors = sorted(validator.iter_errors(manifest), key=lambda error: list(error.path))
    messages = [f"{format_path(tuple(error.path))}: {error.message}" for error in errors]
    if not isinstance(manifest, dict):
        return messages

    for field, identity in (
        ("stages", "name"),
        ("artifacts", "artifact_id"),
        ("record_sets", "name"),
    ):
        values = manifest.get(field)
        if not isinstance(values, list):
            continue
        identities = [item.get(identity) for item in values if isinstance(item, dict)]
        duplicates = sorted({value for value in identities if identities.count(value) > 1})
        for duplicate in duplicates:
            messages.append(f"$.{field}: duplicate {identity} {duplicate!r}")

    stages = manifest.get("stages")
    if isinstance(stages, list):
        sequences = [item.get("sequence") for item in stages if isinstance(item, dict)]
        duplicates = sorted({value for value in sequences if sequences.count(value) > 1})
        for duplicate in duplicates:
            messages.append(f"$.stages: duplicate sequence {duplicate!r}")

    expected_record_sets = {"carlist", "carlist1", "kinematics", "conflicts"}
    record_sets = manifest.get("record_sets")
    if isinstance(record_sets, list):
        actual = {item.get("name") for item in record_sets if isinstance(item, dict)}
        for missing in sorted(expected_record_sets - actual):
            messages.append(f"$.record_sets: missing required record set {missing!r}")

    return messages


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        schema = load_json(arguments.schema)
        manifest = load_json(arguments.manifest)
        errors = validate_manifest(manifest, schema)
    except (OSError, json.JSONDecodeError, ValueError) as error:
        print(f"validation failed: {error}", file=sys.stderr)
        return 2

    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1

    print(f"valid: {arguments.manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
