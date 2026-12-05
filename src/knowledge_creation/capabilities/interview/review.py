"""Queue and review drafts. Source material never writes an answer by itself."""

from collections import Counter
from hashlib import sha256
import json
from typing import Any

from knowledge_creation.capabilities.interview import dialogue
from knowledge_creation.schemas import KnowledgeCreationError

HISTORY_LIMIT = 64


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def queue(doc: dict, seed: dict) -> bool:
    """Return False for a replay, including proposals the expert already rejected."""
    known = {p["id"] for p in doc["proposals"]}
    new = []
    for draft in seed["proposals"]:
        citations = {_canonical(c): c for c in draft["citations"]}
        normalized = {**draft, "citations": [citations[c] for c in sorted(citations)]}
        proposal_id = sha256(_canonical(normalized).encode("ascii")).hexdigest()[:32]
        if proposal_id not in known:
            new.append({**draft, "citations": list(citations.values()), "id": proposal_id, "status": "pending"})
            known.add(proposal_id)
    gaps = [g for g in dict.fromkeys(seed.get("gaps", [])) if g not in doc["gaps"]]
    if len(known) > HISTORY_LIMIT or len(doc["gaps"]) + len(gaps) > HISTORY_LIMIT:
        raise KnowledgeCreationError(
            f"The review history limit is {HISTORY_LIMIT} unique proposals and gaps each. Start a new interview to retain more."
        )
    doc["proposals"].extend(new)
    doc["gaps"].extend(gaps)
    return bool(new or gaps)


def _items(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [value]


def _matching_indices(supported: list[Any], value: Any) -> list[int]:
    # Count occurrences: an expert adding a second identical line did not cite it a second time.
    remaining = Counter(_canonical(item) for item in supported)
    indices = []
    for i, entry in enumerate(_items(value)):
        encoded = _canonical(entry)
        if remaining[encoded]:
            indices.append(i)
            remaining[encoded] -= 1
    return indices


def track_edit(doc: dict, key: str, old_value: Any) -> None:
    """Keep provenance only for unchanged entries; never resurrect a manually retyped citation."""
    old = _items(old_value)
    for p in doc["proposals"]:
        if p["key"] == key and p["status"] == "accepted" and p["supported_indices"]:
            supported = [old[i] for i in p["supported_indices"]]
            p["supported_indices"] = _matching_indices(supported, doc["answers"][key])


def decide(doc: dict, args: dict) -> None:
    proposal = next((p for p in doc["proposals"] if p["id"] == args["proposal_id"]), None)
    if proposal is None or proposal["status"] != "pending":
        raise KnowledgeCreationError("Select a pending proposal from the current interview.")
    if args["decision"] == "reject":
        proposal["status"] = "rejected"
        return
    key = proposal["key"]
    value = dialogue.validated_answer(key, args.get("value", proposal["value"]))
    if not value:
        raise KnowledgeCreationError("Accept a nonempty answer, or reject this proposal to leave a gap.")
    old = doc["answers"].get(key)
    doc["answers"][key] = value
    track_edit(doc, key, old)
    proposal.update(
        status="accepted", accepted_value=value, supported_indices=_matching_indices(_items(proposal["value"]), value)
    )


def attach_citations(graph: dict, proposals: list[dict]) -> None:
    """Project approved source references onto answer sources, never onto sample observations."""
    by_slot: dict[tuple[str, int], list[dict]] = {}
    for p in proposals:
        if p["status"] == "accepted":
            for i in p["supported_indices"]:
                refs = by_slot.setdefault((p["key"], i), [])
                for c in p["citations"]:
                    refs.append(
                        {
                            "kind": "citation",
                            "source_kind": c["kind"],
                            "locator": c["locator"],
                            "excerpt": c["excerpt"],
                            "proposal_id": p["id"],
                            "key": p["key"],
                            **({"index": i} if isinstance(p["value"], list) else {}),
                        }
                    )
    for item in (*graph["nodes"], *graph["edges"]):
        citations = [
            c for s in item["sources"] if s["kind"] == "answer" for c in by_slot.get((s["key"], s.get("index", 0)), [])
        ]
        item["sources"].extend(citations)
