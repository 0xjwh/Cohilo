"""Five independent tag groups shared by chat, local storage and the web interface."""

from unicodedata import normalize

LEVELS = ("domain", "field", "subject", "topic", "focus")


def clean_label(label):
    if not isinstance(label, str) or not label.strip():
        raise ValueError("Each category needs a nonblank text label.")
    return " ".join(label.split())


def display_label(label):
    """Apply the hub's display spelling to a tag without changing source text."""
    # Lowercase first so that ß and capital ẞ both expand to SS in upper case.
    upper = normalize("NFC", clean_label(label)).lower().upper()
    return normalize("NFC", upper)


def make_path(labels):
    """Build one independent tag group per level from the five supplied values."""
    if not isinstance(labels, (list, tuple)) or len(labels) != len(LEVELS):
        raise ValueError("Supply one tag for each of the five levels.")
    return {level: [display_label(label)] for level, label in zip(LEVELS, labels)}


def normalize_groups(tags):
    """Normalize strings in structurally validated groups without changing their ordering."""
    result = {}
    for level in LEVELS:
        labels = {}
        for value in tags[level]:
            label = display_label(value)
            labels.setdefault(label.casefold(), label)
        result[level] = list(labels.values())
    return result


def legacy_version(tags):
    if isinstance(tags, list):
        return "v1"
    if isinstance(tags, dict):
        domain = tags.get("domain")
        if isinstance(domain, dict):
            return "v2"
        if isinstance(domain, list) and domain and isinstance(domain[0], dict):
            return "v3"
    return None


def legacy_tree_labels(tree, depth=0):
    """Yield every legacy v3 node once in document order."""
    level = LEVELS[depth]
    for node in tree[level]:
        yield level, node["label"]
        if depth + 1 < len(LEVELS):
            yield from legacy_tree_labels(node, depth + 1)


def from_legacy(tags):
    """Collect independent level tags from a validated v1, v2 or v3 classification."""
    version = legacy_version(tags)
    if version == "v1":
        return make_path(tags)
    if version == "v2":
        labels = []
        for level in LEVELS:
            tags = tags[level]
            labels.append(tags["label"])
        return make_path(labels)
    if version != "v3":
        raise ValueError("Unrecognized legacy classification.")
    groups = {level: {} for level in LEVELS}
    for level, value in legacy_tree_labels(tags):
        label = clean_label(value)
        groups[level].setdefault(label.casefold(), label)
    return {level: list(labels.values()) for level, labels in groups.items()}


def tag_inventory(items):
    """Count each tag once per record globally and once per level in its effective tags."""
    groups = {level: {} for level in LEVELS}
    used = {}
    for record in items:
        classification = normalize_groups(record["reviewed_tags"] or record["suggested_tags"])
        counted = set()
        for level, labels in classification.items():
            for label in labels:
                key = label.casefold()
                term = groups[level].setdefault(key, {"label": label, "count": 0})
                term["count"] += 1
                entry = used.setdefault(key, {"label": label, "levels": set(), "count": 0})
                entry["levels"].add(level)
                if key not in counted:
                    entry["count"] += 1
                    counted.add(key)
    return {
        "levels": list(LEVELS),
        "all_tags": [
            {"label": entry["label"], "levels": [level for level in LEVELS if level in entry["levels"]],
             "count": entry["count"]}
            for _, entry in sorted(used.items())
        ],
        "tags_by_level": {
            level: [terms[key] for key in sorted(terms)] for level, terms in groups.items()
        },
    }


# Older callers import this name for the library's vocabulary.
subject_tree = tag_inventory
