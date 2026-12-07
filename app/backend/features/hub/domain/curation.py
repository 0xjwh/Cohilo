"""Review personal assessments and retrieve matching records from an iterable."""

from copy import deepcopy

from .taxonomy import LEVELS, display_label, normalize_groups


def apply_review(record, request):
    """Return the requested revision. The caller validates contracts and persists it."""
    if request["id"] != record["id"]:
        raise ValueError("The review ID differs from the selected record ID.")
    if request["expected_revision"] != record["revision"]:
        raise ValueError(
            f"Expected revision {request['expected_revision']}, "
            f"but the current revision is {record['revision']}. "
            "Read the current item before applying the review."
        )
    if "reason" in request and "weight" not in request:
        raise ValueError("Supply a weight with its reason.")
    result = deepcopy(record)
    if "tags" in request:
        tags = request["tags"]
        if tags == "accept":
            result["reviewed_tags"] = deepcopy(record["suggested_tags"])
        else:
            result["reviewed_tags"] = normalize_groups(tags)
    if "weight" in request:
        weight = request["weight"]
        reason = request.get("reason")
        if weight is None and reason is not None:
            raise ValueError("Clear the reason when clearing the weight.")
        if "reason" in request or weight != record["weight"] or weight is None:
            result["weight_reason"] = reason.strip() if reason is not None else None
        result["weight"] = weight
    if result == record:
        raise ValueError("The review makes no changes to the current tags or assessment.")
    result["revision"] += 1
    return result


def retrieve(records, query):
    """Return full latest records ordered by match count, user weight, then item ID."""
    tags = [display_label(label) for label in query.get("tags", [])]
    wanted = {label.casefold() for label in tags}
    if len(wanted) != len(tags):
        raise ValueError("Query tags must be distinct after trimming and case folding.")
    match = query.get("match", "all")
    reviewed_only = query.get("reviewed_only", False)
    positional = [display_label(label) for label in query.get("path", [])]
    level_tags = {
        level: [display_label(tag) for tag in tags_at_level]
        for level, tags_at_level in query.get("level_tags", {}).items() if tags_at_level
    }
    level_filters = {
        level: {tag.casefold() for tag in tags_at_level}
        for level, tags_at_level in level_tags.items()
    }
    if any(len(values) != len(level_filters[level]) for level, values in level_tags.items()):
        raise ValueError("Filters at the same level must use distinct tags.")
    required = {level: tag.casefold() for level, tag in zip(LEVELS, positional)}
    latest = {}
    for record in records:
        previous = latest.get(record["id"])
        if previous is None or record["revision"] > previous["revision"]:
            latest[record["id"]] = record
        elif record["revision"] == previous["revision"] and record != previous:
            raise ValueError(f"Conflicting copies of {record['id']} revision {record['revision']}.")

    ranked = []
    for record in latest.values():
        reviewed = record["reviewed_tags"]
        if reviewed_only and reviewed is None:
            continue
        classification = reviewed if reviewed is not None else record["suggested_tags"]
        groups = {level: {label.casefold() for label in labels} for level, labels in classification.items()}
        if any(label not in groups[level] for level, label in required.items()):
            continue
        if any(labels.isdisjoint(groups[level]) for level, labels in level_filters.items()):
            continue
        matches = len(wanted.intersection(set().union(*groups.values())))
        if wanted and (matches == 0 or (match == "all" and matches < len(wanted))):
            continue
        ranked.append((matches, record))

    ranked.sort(key=lambda hit: (-hit[0], -(hit[1]["weight"] or 0), hit[1]["id"]))
    return {
        "schema_version": "4.0",
        "query": {"tags": tags, "match": match, "reviewed_only": reviewed_only,
                  "path": positional, "level_tags": level_tags},
        "count": len(ranked),
        "items": [record for _, record in ranked],
    }
