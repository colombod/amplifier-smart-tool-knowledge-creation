"""A local field comparison, not a verifier of execution or a whole target domain."""


def evaluate(required_input: dict, selected_by_id: dict[str, dict]) -> str:
    match = required_input["match"]
    entry = selected_by_id.get(match["evidence_id"])
    if not entry:
        return "unavailable"
    record = entry["record"]
    # Only evidence fields are comparable. An edge ID, label or notebook metadata is not a result field.
    fields = record if entry["layer"] == "sample" else record.get("fields", {})
    if not isinstance(fields, dict) or match["field"] not in fields:
        return "unavailable"
    actual, expected = fields[match["field"]], match["equals"]
    # JSON booleans are not numbers, and a missing key is not JSON null.
    same_type = type(actual) is type(expected) or (type(actual) in (int, float) and type(expected) in (int, float))
    return "matched" if same_type and actual == expected else "mismatched"
