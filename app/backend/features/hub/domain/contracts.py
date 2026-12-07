"""Validate the versioned interchange formats from the local schema registry."""

from datetime import date
from functools import lru_cache
import json
from pathlib import Path
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from .taxonomy import clean_label, legacy_tree_labels


CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"
formats = FormatChecker()


@formats.checks("distinct-sibling-labels", raises=ValueError)
def distinct_sibling_labels(value):
    if not isinstance(value, list):
        return True
    seen = set()
    for node in value:
        if isinstance(node, dict) and isinstance(node.get("label"), str):
            key = clean_label(node["label"]).casefold()
            if key in seen:
                raise ValueError(f"Duplicate sibling category: {node['label']}")
            seen.add(key)
    return True


@formats.checks("normalized-subject-labels")
def normalized_subject_labels(value):
    if not isinstance(value, dict):
        return True
    try:
        return all(label == clean_label(label) for _, label in legacy_tree_labels(value))
    except (KeyError, TypeError, ValueError):
        return False


@formats.checks("distinct-tag-values", raises=ValueError)
def distinct_tag_values(value):
    if not isinstance(value, list):
        return True
    tags = [clean_label(tag).casefold() for tag in value if isinstance(tag, str)]
    return len(tags) == len(set(tags))


@formats.checks("normalized-tag-groups", raises=(TypeError, ValueError))
def normalized_tag_groups(value):
    if not isinstance(value, dict):
        return True
    return all(label == clean_label(label) for labels in value.values() for label in labels)


@formats.checks("date-time", raises=ValueError)
def valid_calendar_date(value):
    # The schema checks time, fraction and UTC offset syntax.
    if isinstance(value, str):
        date.fromisoformat(value[:10])
    return True


@formats.checks("uri", raises=ValueError)
def valid_source_url(value):
    if not isinstance(value, str):
        return True
    url = urlsplit(value)
    return bool(
        url.scheme in ("http", "https") and url.hostname and url.username is None
        and (url.port is None or url.port > 0) and "\\" not in url.netloc
    )


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON property {key!r}")
        result[key] = value
    return result


def read_json(path):
    def invalid_constant(value):
        raise ValueError(f"{value} is not valid JSON")

    try:
        with path.open(encoding="utf-8") as source:
            return json.load(source, object_pairs_hook=unique_keys, parse_constant=invalid_constant)
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc


@lru_cache(maxsize=1)
def validators():
    schemas = {}
    for path in sorted(CONTRACTS.rglob("*.schema.json")):
        schema = read_json(path)
        name = path.relative_to(CONTRACTS).as_posix().removesuffix(".schema.json")
        schemas[name] = schema
    registry = Registry().with_resources(
        (schema["$id"], Resource.from_contents(schema)) for schema in schemas.values()
    )
    return {
        name: Draft202012Validator(schema, registry=registry, format_checker=formats)
        for name, schema in schemas.items()
    }


def validate(name, value):
    error = next(validators()[name].iter_errors(value), None)
    if error is not None:
        location = ".".join(str(part) for part in error.absolute_path) or "(root)"
        raise ValueError(f"Invalid {name} at {location}: {error.message}")
