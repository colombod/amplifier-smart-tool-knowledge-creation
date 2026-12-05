"""Deterministic two-stage dialogue and the Knowledge Designer discovery handoff."""

from typing import Any

from pydantic import ValidationError

from knowledge_creation.capabilities.interview.inputs import LinkHint, TypeHint, links_only
from knowledge_creation.schemas import KnowledgeCreationError

# Insertion order is the interview order, independent of how saved JSON was serialized.
KINDS = {
    "domain": "text",
    "intent": "text",
    "scope_in": "lines",
    "scope_out": "lines",
    "focal_points": "lines",
    "principles": "lines",
    "stage2_notes": "types",
    "relationships": "links",
}
_FOLLOW_UP = {
    "intent": "What would you like this work to help you do?",
    "scope_in": "What belongs inside the part you want to focus on?",
    "scope_out": "What touches that work but sits outside it?",
    "focal_points": "What do people keep coming back to when they talk about this work?",
    "principles": "What rule or value matters most in how this work is done?",
    "stage2_notes": "Which names, if any, refer to something that happens, persists, is a grouping, or is still unclear?",
    "relationships": "Might one trigger, include, describe, or tend to occur alongside another?",
}


def empty() -> dict[str, Any]:
    """Start without examples or implied answers."""
    return {"answers": {}, "sample": None, "mapping": None}


def _text(value: object, limit: int, key: str) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise KnowledgeCreationError(f"Enter text of at most {limit} characters for {key}.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise KnowledgeCreationError(f"Use valid Unicode text for {key}.") from None
    return value


def _answer(key: str, value: object) -> Any:
    kind = KINDS[key]
    if kind == "text":
        text = _text(value, 128 if key == "domain" else 1024, key)
        return text if text.strip() else ""
    if not isinstance(value, list) or len(value) > 16:
        raise KnowledgeCreationError(f"Provide an array of up to 16 entries for {key}, or [] for a gap.")
    if kind == "lines":
        lines = [_text(v, 256, key) for v in value]
        if not all(line.strip() for line in lines):
            raise KnowledgeCreationError(f"Remove blank entries from {key}; use [] for a gap.")
        return lines
    model = TypeHint if kind == "types" else LinkHint
    records = []
    for entry in value:
        try:
            record = model.model_validate(entry).model_dump(by_alias=True)
        except ValidationError:
            raise KnowledgeCreationError(
                f"Use the {model.__name__} fields and an allowed hint for each {key} entry."
            ) from None
        if not all(field.strip() for name, field in record.items() if name != "evidence"):
            raise KnowledgeCreationError(f"Name the participants in {key}, or use [] to leave a gap.")
        records.append(record)
    return records


def _validated(answers: dict) -> dict[str, Any]:
    if not isinstance(answers, dict) or any(key not in KINDS for key in answers):
        raise KnowledgeCreationError("Use an answers object with only known interview question keys.")
    return {key: _answer(key, answers[key]) for key in KINDS if key in answers}


def validated_answer(key: str, value: object) -> Any:
    """Validate a newly supplied answer, independent of the interview's question order."""
    if key not in KINDS:
        raise KnowledgeCreationError("Choose an existing interview question key.")
    if key == "domain" and isinstance(value, str) and len(value) <= 1024 and links_only(value):
        raise KnowledgeCreationError(
            "A link locates a source, not a domain. Inspect the source or describe the domain."
        )
    return _answer(key, value)


def _reflection(answers: dict[str, Any], key: str) -> str:
    # For orientation, refer to a named participant rather than asking if a principle is an entity.
    keys = (
        ("stage2_notes", "focal_points", "scope_in", "domain")
        if key in ("stage2_notes", "relationships")
        else reversed(tuple(KINDS)[: list(KINDS).index(key)])
    )
    for previous in keys:
        value = answers.get(previous)
        if not value:
            continue
        fragment = value if isinstance(value, str) else value[0]
        if isinstance(fragment, dict):
            fragment = fragment.get("entity") or fragment.get("from")
        if fragment:
            return f'You mentioned "{fragment}". '
    return ""


def question(answers: dict) -> dict[str, Any] | None:
    """The next prompt, or None once every slot has an answer or an explicit gap."""
    known = _validated(answers)
    key = next((k for k in KINDS if k not in known), None)
    if key is None:
        return None
    stage = 2 if key in ("stage2_notes", "relationships") else 1
    if key == "domain":
        prompt = "Tell me about the domain you want to model."
    else:
        prompt = _reflection(known, key) + _FOLLOW_UP[key]
        if key == "stage2_notes":
            transition = "Let me now ask a few different kinds of questions. "
            if all(known[k] for k in ("intent", "scope_in", "focal_points", "principles")):
                transition = "I have a clear picture of the domain; let me now ask a few different kinds of questions. "
            prompt = transition + prompt
    return {"key": key, "prompt": prompt, "kind": KINDS[key], "stage": stage}


def save_answer(answers: dict, key: str, value: object) -> None:
    """Save the current answer or revise a previous one without discarding later evidence."""
    known = _validated(answers)
    if not isinstance(key, str) or key not in KINDS:
        raise KnowledgeCreationError("Choose an existing interview question key.")
    current = next((k for k in KINDS if k not in known), None)
    if key not in known and key != current:
        raise KnowledgeCreationError(f"Answer {current} first, or edit an answer already saved.")
    answers[key] = validated_answer(key, value)


def handoff(answers: dict) -> dict[str, Any]:
    """Export exactly eight fields, using empty strings or arrays rather than inferring gaps."""
    known = _validated(answers)
    return {key: known.get(key, "" if kind == "text" else []) for key, kind in KINDS.items()}
