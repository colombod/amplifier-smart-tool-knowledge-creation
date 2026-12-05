"""Notebook-local evidence identities, sealed citations and curator decisions."""

from hashlib import sha256
import json
import secrets

from knowledge_creation.schemas import KnowledgeCreationError

MAX_NOTES = 64
FIELDS = ("derivation", "evidence_catalog", "evidence_notes")


def _digest(*parts: object) -> str:
    # JSON preserves type and component boundaries, including false versus 0 and string versus numeric IDs.
    data = json.dumps(parts, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return sha256(data.encode("ascii")).hexdigest()[:32]


def scope(private_key: str) -> str:
    """A public lineage marker is not an access credential."""
    return "notebook:" + _digest("interview-evidence/v1", private_key)


def _contents(entry: dict) -> dict:
    return {k: v for k, v in entry.items() if k not in {"id", "origin"}}


def artifact_info(model: dict | None) -> dict | None:
    if model is None:
        return None
    info = {
        k: model[k] for k in ("format", "name", "version", "example", "node_types", "relationship_types") if k in model
    }
    if model.get("format") != "source-dialect/v1":
        info.update(
            format="sst",
            node_types=sorted({n["sst_type"] for n in model["nodes"]}),
            relationship_types=sorted({e["edge_type"] for e in model["edges"]}),
        )
    info["fingerprint"] = _digest(model)
    return info


def _records(graph: dict, projected: bool) -> list[tuple[str, str, dict, dict]]:
    """Decorate edges without replacing their native identity or relation vocabulary."""
    endpoints = {}
    records = []
    for node in graph["nodes"]:
        label = node["name"] if projected else node["label"]
        endpoints[node["id"]] = {
            "id": node["id"],
            "name": label,
            "type": node.get("type", node.get("sst_type", node.get("kind"))),
        }
        if "uncertain" in node:
            endpoints[node["id"]]["uncertain"] = node["uncertain"]
        records.append(("node", label, node, {}))
    for edge in graph["edges"]:
        start, end = endpoints[edge["from"]], endpoints[edge["to"]]
        relation = edge.get("relation", edge.get("semantic_label", edge.get("label")))
        label = f"{start['name']} - {relation} - {end['name']}"
        records.append(("edge", label, edge, {"endpoints": {"from": start, "to": end}}))
    return records


def _project(
    owner: str, origin: dict, state: dict, graph: dict, model: dict | None, previous: list[dict]
) -> list[dict]:
    """Bind source-native records and witnesses. Reuse only concrete versions still continuously present."""
    prior = {_digest(_contents(e)): e for e in previous}
    catalog = []

    def add(kind: str, layer: str, label: str, record: dict, **extra: object) -> str:
        body: dict = {"kind": kind, "layer": layer, "label": label, "record": record, **extra}
        signature = _digest(body)
        entry = prior.get(signature)
        if entry is not None:
            catalog.append(entry)
            return entry["id"]
        ident = _digest(owner, origin, signature)
        catalog.append({"id": ident, "origin": origin, **body})
        return ident

    row_ids = {}
    if sample := state["sample"]:
        for number, row in enumerate(sample["rows"], start=1):
            row_ids[number] = add("raw", "sample", f"Sample row {number}", row, row=number, format=sample["format"])

    for kind, label, item, extra in _records(graph, projected=False):
        rows = dict.fromkeys(row_ids[s["row"]] for s in item["sources"] if s["kind"] in {"cell", "row"})
        add(kind, "working", label, item, witness_ids=list(rows), **extra)
    if model is not None:
        dialect = model.get("format") == "source-dialect/v1"
        layer = "source-dialect" if dialect else "sst"
        artifact = {k: model[k] for k in ("format", "name", "version", "example") if k in model}
        artifact["fingerprint"] = _digest(model)
        witness_ids = {w["id"]: add("raw", layer, w["label"], w, artifact=artifact) for w in model.get("witnesses", [])}
        for kind, label, item, extra in _records(model, projected=True):
            if "witness_ids" in item:
                # Native IDs stay in the record. Only this link list addresses the notebook catalog.
                ids = item["witness_ids"]
                extra["witness_ids"] = [witness_ids[i] for i in ids] if ids is not None else None
            add(kind, layer, label, item, artifact=artifact, **extra)
    return catalog


def refresh(owner: str, rev: int, doc: dict, graph: dict, model: dict | None, replaced_sample: bool = False) -> None:
    current = doc.get("evidence_catalog", [])
    frozen = [e for e in current if e["origin"]["kind"] == "checkpoint"]
    local = [
        e for e in current if e["origin"]["kind"] == "notebook" and not (replaced_sample and e["layer"] == "sample")
    ]
    # A new sample, even with identical cells, is a new observation. Mapped items include its versioned row IDs.
    doc["evidence_catalog"] = frozen + _project(
        owner, {"kind": "notebook", "id": owner, "revision": rev}, doc, graph, model, local
    )


def defaults(owner: str, rev: int, doc: dict, graph: dict, model: dict | None) -> None:
    doc.setdefault("derivation", None)
    doc.setdefault("evidence_notes", [])
    if "evidence_catalog" not in doc:
        # Old documents get a deterministic projection in memory. Reading never writes a migration.
        refresh(owner, rev, doc, graph, model)


def _rekey_entry(owner: str, entry: dict) -> dict:
    result = {**entry, "id": _digest(owner, "citation", entry["id"])}
    if entry.get("witness_ids") is not None:
        result["witness_ids"] = [_digest(owner, "citation", i) for i in entry["witness_ids"]]
    return result


def derive(owner: str, pin: dict, state: dict, model: dict | None) -> list[dict]:
    # A derived notebook can itself be pinned. Preserve inherited sources, never reinterpret them as its target graph.
    inherited = [
        _rekey_entry(owner, e) for e in state.get("evidence_catalog", []) if e["origin"]["kind"] == "checkpoint"
    ]
    return inherited + _project(owner, {"kind": "checkpoint", **pin}, state, state["graph"], model, [])


def rekey_fork(owner: str, doc: dict) -> None:
    """Transfer even archived note records without accepting references issued to a different notebook."""
    doc["evidence_catalog"] = [_rekey_entry(owner, e) for e in doc.get("evidence_catalog", [])]
    for n in doc.get("evidence_notes", []):
        n["id"] = _digest(owner, "note", n["id"])
        n["selection"] = [_digest(owner, "citation", i) for i in n["selection"]]
        n["evidence"] = [_rekey_entry(owner, e) for e in n["evidence"]]
        for item in n["required_inputs"]:
            item["evidence_ids"] = [_digest(owner, "citation", i) for i in item["evidence_ids"]]
            if match := item.get("match"):
                match["evidence_id"] = _digest(owner, "citation", match["evidence_id"])


def save_note(doc: dict, args: dict, owner: str, rev: int) -> None:
    notes = doc["evidence_notes"]
    if len(notes) >= MAX_NOTES:
        raise KnowledgeCreationError(f"This notebook reached its {MAX_NOTES}-note limit. Start a new notebook.")
    catalog = {e["id"]: e for e in doc["evidence_catalog"]}
    if any(i not in catalog for i in args["selection"]):
        raise KnowledgeCreationError(
            "Select current evidence from this notebook. A selected record is no longer available."
        )
    selected = {i: catalog[i] for i in args["selection"]}
    required = args.get("required_inputs", [])
    if (
        doc["derivation"]
        and args["kind"] == "answer"
        and not (
            args.get("rule")
            and required
            and args.get("counterexample")
            and any(e["origin"]["kind"] == "checkpoint" for e in selected.values())
        )
    ):
        raise KnowledgeCreationError(
            "For a derived answer cite its pinned source, give the target rule, required inputs and a counterexample."
        )
    for item in required:
        result = None
        if "match" in item:
            from knowledge_creation.capabilities.interview import criterion

            result = criterion.evaluate(item, selected)
            if item["status"] == "witnessed" and result != "matched":
                raise KnowledgeCreationError(
                    "The cited field does not match. Correct the witness or record a gap or contradiction."
                )
        item["match_result"] = result
    coverage = (
        ("witnessed" if all(i["status"] == "witnessed" for i in required) else "partial")
        if required
        else "not_assessed"
    )
    notes.append(
        {
            "id": secrets.token_hex(16),
            "kind": args["kind"],
            "text": args["text"],
            "selection": list(selected),
            "evidence": list(selected.values()),
            "rule": args.get("rule"),
            "required_inputs": required,
            "counterexample": args.get("counterexample"),
            "coverage": coverage,
            "status": "pending",
            "created_revision": rev,
            "evidence_revision": args["expected_revision"],
            "target_domain": doc["answers"].get("domain"),
            "created_in": owner,
            "reviewed_revision": None,
            "reviewed_in": None,
        }
    )


def review_note(doc: dict, args: dict, owner: str, rev: int) -> None:
    note = next((n for n in doc["evidence_notes"] if n["id"] == args["note_id"]), None)
    if note is None or note["status"] != "pending":
        raise KnowledgeCreationError("Select a pending evidence note from this notebook.")
    accepted = args["decision"] == "accept"
    if accepted and not {e["id"] for e in doc["evidence_catalog"]}.issuperset(note["selection"]):
        raise KnowledgeCreationError(
            "Cited evidence was retracted. Reject this note or draft a new one against current evidence."
        )
    # Curator review changes no criterion, interview answer, derived fact or graph.
    note.update(status="accepted" if accepted else "rejected", reviewed_revision=rev, reviewed_in=owner)


def export(doc: dict, rev: int) -> dict:
    return {
        "format": "interview-evidence/v1",
        "revision": rev,
        "derivation": doc.get("derivation"),
        "evidence_notes": [n for n in doc.get("evidence_notes", []) if n["status"] == "accepted"],
    }
