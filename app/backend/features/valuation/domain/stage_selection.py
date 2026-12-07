"""Check that stage provenance retains the user's approved forecast sources."""


def _parents(data):
    parents = {}
    for point in data.get("points", []):
        parents.setdefault(point["id"], set()).update(point.get("input_ids", []))
    for transformation in data.get("transformations", []):
        parents.setdefault(transformation["output_point_id"], set()).update(transformation["input_point_ids"])
    return parents


def _links_to(point_id, selected, parents):
    pending, visited = [point_id], set()
    while pending:
        current = pending.pop()
        if current == selected:
            return True
        if current not in visited:
            visited.add(current)
            pending.extend(parents.get(current, []))
    return False


def _matching_points(data, parents, period, metric, selected):
    return {point["id"] for point in data.get("points", [])
            if point.get("status") == "available" and point.get("value") is not None
            and point.get("period_id") == period and point.get("metric") == metric
            and _links_to(point["id"], selected, parents)}


def forecast_selection_issues(stage_id, output_data, selections, normalized_data):
    """Return source-link failures after the caller validates the service envelopes."""
    if stage_id not in {"normalized_data", "assumptions"} or not selections:
        return []
    data = output_data if stage_id == "normalized_data" else (normalized_data or {})
    parents = _parents(data)
    issues = []
    if stage_id == "assumptions" and not output_data.get("scenario_paths"):
        return ["Scenario forecast anchors are missing for the selected published sources."]
    for period, choices in selections.items():
        for metric, selected in choices.items():
            comparable = _matching_points(data, parents, period, metric, selected)
            if stage_id == "normalized_data":
                if not comparable:
                    issues.append(f"{period} {metric.upper()} has no available normalized point linked to selected source {selected}.")
                continue
            for scenario in output_data["scenario_paths"]:
                rows = [row for row in scenario.get("forecasts", [])
                        if row.get("period_id") == period and row.get("metric") == metric]
                if not rows:
                    issues.append(f"The {scenario['scenario']} scenario has no {period} {metric.upper()} forecast linked to the selected source.")
                    continue
                permitted = comparable | {selected}
                if any(not permitted.intersection(row.get("source_anchor_ids", [])) for row in rows):
                    issues.append(f"The {scenario['scenario']} scenario's {period} {metric.upper()} anchors do not link to selected source {selected}.")
    return issues
