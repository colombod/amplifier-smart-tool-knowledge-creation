"""Validate an untrusted portable notebook without opening storage or consulting a provider."""

from collections import Counter
from datetime import datetime, timedelta
from itertools import pairwise
import json
import re
from typing import Any

from pydantic import TypeAdapter, ValidationError

from knowledge_creation.capabilities.interview import (
    checkpoints,
    dialect,
    dialogue,
    evidence,
    inputs,
    ontology_preview,
    review,
    sample,
    store,
)
from knowledge_creation.schemas import KnowledgeCreationError

_SNAPSHOT = {*checkpoints.DOCUMENT_FIELDS, "revision", "question", "graph", "diff"}
_SUMMARY = {"id", "name", "revision", "captured_at", "has_model"}
_LOCAL = "notebook"
_WRITE = {"domain_id": "0" * 32, "expected_revision": 0}  # Input schemas only. Never used for storage.
_MAX_REVISION = 2**53 - 1
_GRAPH_ID = re.compile(r"(interview-answer|entity-hint|relationship-hint|sample-value|sample-link):[0-9a-f]{32}")
_GAP = TypeAdapter(inputs.Gap)
_NAME = TypeAdapter(dialect.Name)


def _need(test: object, part: str) -> None:
    if not test:
        raise KnowledgeCreationError(f"Invalid portable notebook {part}. Open an intact sst-notebook/v1 file.")


def _keys(obj: dict, keys: set[str]) -> None:
    _need(isinstance(obj, dict) and obj.keys() == keys, "object fields")


def _list(value: list, limit: int | None = None) -> list:
    _need(isinstance(value, list) and (limit is None or len(value) <= limit), "array")
    return value


def _unique(values: list) -> None:
    _need(len(set(values)) == len(values), "duplicate record or reference")


def _id(value: str) -> None:
    _need(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{32}", value), "identifier")


def _lineage(value: str) -> None:
    _need(isinstance(value, str) and re.fullmatch(r"notebook:[0-9a-f]{32}", value), "lineage")


def _revision(value: int) -> None:
    _need(type(value) is int and 0 <= value <= _MAX_REVISION, "revision")


def _equal(left: Any, right: Any) -> bool:
    # Python equality treats False, 0 and 0.0 as equal. Evidence identities do not.
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_equal(v, right[k]) for k, v in left.items())
    if isinstance(left, list):
        return len(left) == len(right) and all(_equal(a, b) for a, b in zip(left, right, strict=True))
    if isinstance(left, float):
        return left.hex() == right.hex()
    return left == right


def _summary(pin: dict) -> None:
    _keys(pin, _SUMMARY)
    _id(pin["id"])
    _revision(pin["revision"])
    _need(inputs.SaveCheckpoint.model_validate({**_WRITE, "name": pin["name"]}).name == pin["name"], "checkpoint name")
    _need(type(pin["has_model"]) is bool, "checkpoint model flag")
    if (clock := pin["captured_at"]) is not None:
        _need(isinstance(clock, str) and datetime.fromisoformat(clock).utcoffset() == timedelta(0), "checkpoint time")


def _model(model: dict | None) -> None:
    if model is not None:
        _keys(model, {"input", "preview"})
        selection = model["input"]
        inputs.SaveCheckpoint.model_validate({**_WRITE, "name": "Model", "model": selection})
        _need(_equal(model, checkpoints.select_model(selection, None)), "model input/preview")


def _proposals(state: dict) -> None:
    generated: dict = {"proposals": [], "gaps": []}
    gaps = _list(state["gaps"], review.HISTORY_LIMIT)
    _unique(gaps)
    for gap in gaps:
        _GAP.validate_python(gap, strict=True)
    for p in _list(state["proposals"], review.HISTORY_LIMIT):
        draft = {k: p[k] for k in ("key", "value", "citations")}
        inputs.Proposal.model_validate(draft)
        _need(review.queue(generated, {"proposals": [draft]}), "duplicate proposal")
        pending = generated["proposals"][-1]
        accepted = p["status"] == "accepted"
        _keys(p, pending.keys() | ({"accepted_value", "supported_indices"} if accepted else set()))
        _need(all(_equal(p[k], v) for k, v in pending.items() if k != "status"), "proposal identity")
        _need(p["status"] in ("pending", "rejected", "accepted"), "proposal decision")
        if accepted:
            key = p["key"]
            accepted_value = dialogue.validated_answer(key, p["accepted_value"])
            _need(
                accepted_value and _equal(accepted_value, p["accepted_value"]) and key in state["answers"],
                "accepted proposal",
            )
            indices = _list(p["supported_indices"], 16)
            answer = review._items(state["answers"][key])
            _need(
                all(type(i) is int and 0 <= i < len(answer) for i in indices) and indices == sorted(set(indices)),
                "supported answer indices",
            )
            supported = Counter(review._canonical(answer[i]) for i in indices)
            for value in (accepted_value, p["value"]):
                _need(supported <= Counter(map(review._canonical, review._items(value))), "approved citation support")


def _diff(state: dict) -> None:
    current = {r["id"]: r for rows in state["graph"].values() for r in rows}
    diff = state["diff"]
    _keys(diff, {"added", "changed", "removed"})
    seen = set()
    for change, rows in diff.items():
        for row in _list(rows):
            _keys(row, {"id", "kind", "label"})
            i = row["id"]
            match = _GRAPH_ID.fullmatch(i)
            _need(match and match[1] == row["kind"] and i not in seen, "graph diff identifier")
            seen.add(i)
            if change == "removed":
                _need(
                    i not in current and isinstance(row["label"], str) and len(row["label"]) <= 1024,
                    "removed graph record",
                )
            else:
                _need(i in current and row == {k: current[i][k] for k in row}, "current graph diff")


def _projection(state: dict) -> None:
    _revision(state["revision"])
    _need(isinstance(state["answers"], dict), "answers")
    for k, v in state["answers"].items():
        _need(_equal(dialogue.validated_answer(k, v), v), "answer")
    _proposals(state)
    _need(_equal(state["question"], dialogue.question(state["answers"])), "current question")
    if (s := state["sample"]) is not None:
        _need(_equal(s, sample.parse_sample(s["text"], s["format"])), "saved sample")
    _need(_equal(state["graph"], sample.graph(state)), "saved working graph")
    _diff(state)


def _artifact(info: dict, vocab: bool) -> None:
    is_dialect = info.get("format") == "source-dialect/v1"
    keys = {"example", "fingerprint"}
    if is_dialect:
        keys.update(("name", "version", "format"))
        for field in ("name", "version"):
            _NAME.validate_python(info[field], strict=True)
    if vocab:
        keys.update(("format", "node_types", "relationship_types"))
        _need(is_dialect or info["format"] == "sst", "derivation format")
        for key, max_items, allowed in (
            ("node_types", 120, ("e", "t", "c", "?")),
            ("relationship_types", 240, ("ST0", "ST1", "ST2", "ST3")),
        ):
            names = _list(info[key], max_items)
            _unique(names)
            for name in names:
                _NAME.validate_python(name, strict=True)
                _need(is_dialect or name in allowed, "SST vocabulary")
    _keys(info, keys)
    _id(info["fingerprint"])
    _need(type(info["example"]) is bool and not (is_dialect and info["example"]), "artifact metadata")


def _derivation(d: dict | None) -> None:
    if d is None:
        return
    _keys(d, {"target_domain", "source"})
    _need(bool(dialogue.validated_answer("domain", d["target_domain"])), "derivation target")
    src = d["source"]
    _keys(src, _SUMMARY | {"artifact"})
    _summary({key: src[key] for key in _SUMMARY})
    _need(src["has_model"] is (src["artifact"] is not None), "derivation model flag")
    if src["artifact"] is not None:
        _artifact(src["artifact"], vocab=True)


def _origin(entry: dict, derivation: dict | None) -> None:
    origin = entry["origin"]
    if origin["kind"] == _LOCAL:
        _keys(origin, {"kind", "id", "revision"})
        _lineage(origin["id"])
        _revision(origin["revision"])
    else:
        _need(origin["kind"] == "checkpoint" and derivation is not None, "pinned evidence origin")
        _summary({k: v for k, v in origin.items() if k != "kind"})
        if entry["layer"] in ("sst", "source-dialect"):
            _need(origin["has_model"], "model evidence at an unmodeled checkpoint")
        if derivation and origin["id"] == derivation["source"]["id"]:
            source = derivation["source"]
            _need(all(_equal(origin[k], source[k]) for k in _SUMMARY), "source checkpoint identity")
            if entry["layer"] in ("sst", "source-dialect"):
                artifact = source["artifact"]
                expected_format = "sst" if entry["layer"] == "sst" else "source-dialect/v1"
                _need(artifact and artifact["format"] == expected_format, "source artifact format")
                _need(
                    artifact is not None and all(_equal(v, artifact.get(k)) for k, v in entry["artifact"].items()),
                    "source artifact identity",
                )


def _sample_cell(key: str, value: object, fmt: str) -> None:
    sample._column(key)
    if isinstance(value, str):
        sample._bounded_text(value, sample.MAX_CELL, "sample cell")
    else:
        _need(fmt == "json" and (value is None or type(value) in (bool, int, float)), "sample cell")
        if type(value) in (int, float):
            sample._number(str(value))


def _working_source(src: dict, rec: dict) -> None:
    kind = src["kind"]
    if kind in ("answer", "citation"):
        key = src["key"]
        _need(key in dialogue.KINDS, "source question")
        indexed = dialogue.KINDS[key] != "text"
        slot = {"index"} if indexed else set()
        if indexed:
            _need(type(src["index"]) is int and 0 <= src["index"] < 16, "answer index")
        if kind == "citation":
            _keys(src, {"kind", "key", "source_kind", "locator", "excerpt", "proposal_id"} | slot)
            _id(src["proposal_id"])
            inputs.Citation.model_validate(
                {"kind": src["source_kind"], "locator": src["locator"], "excerpt": src["excerpt"]}
            )
            return
        _keys(src, {"kind", "key", "value"} | slot)
        val = [src["value"]] if indexed else src["value"]
        g = sample._Graph()
        sample._interview_graph(g, {key: dialogue.validated_answer(key, val)})
    else:
        _need(kind in ("cell", "row"), "working source")
        fmt, row = src["format"], src["row"]
        _need(fmt in ("csv", "tsv", "json") and type(row) is int and 1 <= row <= sample.MAX_ROWS, "row location")
        fields = {"column", "value"} if kind == "cell" else {"source", "target"}
        _keys(src, {"kind", "format", "row"} | fields)
        cells = [src] if kind == "cell" else [src["source"], src["target"]]
        for cell in cells:
            if kind == "row":
                _keys(cell, {"column", "value"})
            _sample_cell(cell["column"], cell["value"], fmt)
            _need(
                cell["value"] is not None and (not isinstance(cell["value"], str) or cell["value"].strip()),
                "mapped cell",
            )
        a = cells[0]["column"]
        b = cells[-1]["column"] if kind == "row" else ""
        _need(a != b, "mapped columns")
        g = sample._Graph()
        sample._sample_graph(
            g,
            {"rows": [{c["column"]: c["value"] for c in cells}], "format": fmt},
            {"source": a, "target": b, "label": rec["label"]},
        )
        _need((kind == "row") == (rec["kind"] == "sample-link"), "working source kind")
    original = g.nodes.get(rec["id"], g.edges.get(rec["id"]))
    _need(
        original is not None
        and rec.keys() == original.keys()
        and all(_equal(original[k], rec[k]) for k in original if k != "sources"),
        "working source identity",
    )


def _record(entry: dict) -> None:
    layer, kind, rec = entry["layer"], entry["kind"], entry["record"]
    keys = {"id", "origin", "label", "layer", "kind", "record"}
    _id(entry["id"])
    if layer == "sample":
        _keys(entry, keys | {"row", "format"})
        fmt, row = entry["format"], entry["row"]
        _need(
            kind == "raw" and type(row) is int and 1 <= row <= sample.MAX_ROWS and fmt in ("csv", "tsv", "json"),
            "raw row",
        )
        _need(
            entry["label"] == f"Sample row {row}" and isinstance(rec, dict) and len(rec) <= sample.MAX_COLUMNS,
            "raw record",
        )
        for key, value in rec.items():
            _sample_cell(key, value, fmt)
        return
    if layer in ("sst", "source-dialect"):
        keys.add("artifact")
        _artifact(entry["artifact"], vocab=False)
        _need((layer == "source-dialect") == ("format" in entry["artifact"]), "evidence layer")
        if layer == "source-dialect":
            schema = {"raw": dialect._Witness, "node": dialect._Node, "edge": dialect._Edge}[kind]
            _need(_equal(rec, schema.model_validate(rec).model_dump(by_alias=True)), "dialect record")
            if kind != "raw":
                keys.add("witness_ids")
                _unique(rec["witness_ids"])
                _need(len(rec["witness_ids"]) == len(_list(entry["witness_ids"])), "native witness bindings")
        else:
            _sst_record(rec, kind)
    else:
        _need(layer == "working" and kind in ("node", "edge"), "working evidence layer")
        keys.add("witness_ids")
        _keys(rec, {"id", "kind", "label", "sources"} | ({"from", "to"} if kind == "edge" else set()))
        _need(bool(_list(rec["sources"])), "working sources")
        _need(any(s["kind"] != "citation" for s in rec["sources"]), "working source observations")
        for src in rec["sources"]:
            _working_source(src, rec)
    if kind == "edge":
        keys.add("endpoints")
        ends = entry["endpoints"]
        _keys(ends, {"from", "to"})
        for side, end in ends.items():
            _keys(end, {"id", "name", "type"} | ({"uncertain"} if "uncertain" in end else set()))
            _need(
                end["id"] == rec[side] and isinstance(end["name"], str) and isinstance(end["type"], str),
                "edge endpoint",
            )
            _need("uncertain" not in end or (layer == "sst" and end["uncertain"] is True), "endpoint uncertainty")
        label = f"{ends['from']['name']} - {rec.get('relation', rec.get('semantic_label', rec.get('label')))} - {ends['to']['name']}"
    else:
        label = rec.get("name", rec.get("label"))
    _keys(entry, keys)
    _need(label == entry["label"], "evidence label")
    if "witness_ids" in entry:
        links = _list(entry["witness_ids"])
        _unique(links)
        for ident in links:
            _id(ident)


def _sst_record(rec: dict, kind: str) -> None:
    _need(kind in ("node", "edge"), "SST record")
    common = {"id"} | (rec.keys() & {"uncertain", "grounding"})
    ontology_preview._text(rec["id"], 256)
    _need("uncertain" not in rec or rec["uncertain"] is True, "SST uncertainty")
    if "grounding" in rec:
        _need(_equal(ontology_preview._grounding(rec["grounding"]), rec["grounding"]), "SST grounding")
    if kind == "node":
        _keys(rec, common | {"name", "sst_type"})
        ontology_preview._text(rec["name"])
        _need(
            rec["sst_type"] in ("e", "t", "c") or (rec["sst_type"] == "?" and rec.get("uncertain") is True),
            "SST node type",
        )
    else:
        _keys(rec, common | {"from", "to", "edge_type", "direction", "semantic_label"})
        ontology_preview._text(rec["from"], 256)
        ontology_preview._text(rec["to"], 256)
        ontology_preview._text(rec["semantic_label"])
        directions = {"ST0": ("symmetric",), "ST1": ("forward", "reverse"), "ST2": ("forward",), "ST3": ("forward",)}
        _need(rec["direction"] in directions[rec["edge_type"]], "SST edge type/direction")


def _group(e: dict) -> str:
    return _LOCAL if e["origin"]["kind"] == _LOCAL else e["origin"]["id"]


def _witnesses(entry: dict, available: dict[str, dict], complete: bool, raw: dict | None = None) -> None:
    if "witness_ids" not in entry:
        return
    rec = entry["record"]
    is_dialect = entry["layer"] == "source-dialect"
    rows = {}
    if not is_dialect:
        for s in rec["sources"]:
            if s["kind"] in ("cell", "row"):
                rows.setdefault(s["row"], []).append(s)
    native = rec["witness_ids"] if is_dialect else list(rows)
    links = entry["witness_ids"]
    _need(len(native) == len(links), "witness links")
    for expected, ident in zip(native, links, strict=True):
        witness = available.get(ident)
        if raw is not None:
            address = (_group(entry), "source-dialect" if is_dialect else "sample", expected)
            _need(address not in raw or raw[address] == ident, "sealed witness binding")
        if witness is None and not complete:
            continue  # A sealed selection retains scoped witness IDs, not an implicit copy of every witness.
        if witness is None:
            raise KnowledgeCreationError("Unresolved witness in portable notebook. Open an intact notebook file.")
        _need(witness["kind"] == "raw" and _group(witness) == _group(entry), "unresolved witness")
        if is_dialect:
            _need(
                witness["layer"] == "source-dialect"
                and _equal(witness["artifact"], entry["artifact"])
                and witness["record"]["id"] == expected,
                "native witness identity",
            )
        else:
            _need(witness["layer"] == "sample" and witness["row"] == expected, "working row witness")
            for src in rows[expected]:
                cells = [src] if src["kind"] == "cell" else [src["source"], src["target"]]
                _need(
                    witness["format"] == src["format"]
                    and all(_equal(witness["record"].get(c["column"]), c["value"]) for c in cells),
                    "mapped witness value",
                )


def _note(note: dict, derivation: dict | None) -> None:
    fields = {"kind", "text", "selection", "rule", "required_inputs", "counterexample"}
    _keys(
        note,
        fields
        | {
            "id",
            "status",
            "evidence",
            "created_revision",
            "evidence_revision",
            "reviewed_revision",
            "created_in",
            "reviewed_in",
            "coverage",
            "target_domain",
        },
    )
    _id(note["id"])
    _lineage(note["created_in"])
    _revision(note["created_revision"])
    _revision(note["evidence_revision"])
    _need(note["evidence_revision"] + 1 == note["created_revision"], "note creation revision")
    if (target := note["target_domain"]) is not None:
        _need(dialogue.validated_answer("domain", target) == target, "note target")
    args = {k: note[k] for k in fields if note[k] is not None}
    args["required_inputs"] = [
        {k: v for k, v in i.items() if k != "match_result"} for i in _list(note["required_inputs"], 12)
    ]
    args = inputs.validate("save_evidence_note", {**_WRITE, **args, "expected_revision": note["evidence_revision"]})
    sealed = _list(note["evidence"], 12)
    _need(note["selection"] == [e["id"] for e in sealed], "sealed note selection")
    # Replay the deterministic note rules against its own sealed records, never against today's graph.
    simulated: dict = {
        "answers": {"domain": target},
        "derivation": derivation,
        "evidence_catalog": sealed,
        "evidence_notes": [],
    }
    evidence.save_note(simulated, args, note["created_in"], note["created_revision"])
    expected = simulated["evidence_notes"][0]
    _need(
        all(_equal(expected[k], note[k]) for k in ("coverage", "required_inputs")),
        "sealed criterion result or coverage",
    )
    if note["status"] == "pending":
        _need(note["reviewed_revision"] is None and note["reviewed_in"] is None, "pending note review")
    else:
        _need(note["status"] in ("accepted", "rejected"), "note decision")
        _lineage(note["reviewed_in"])
        _revision(note["reviewed_revision"])
        _need(
            note["reviewed_revision"] > 0
            and (note["created_in"] != note["reviewed_in"] or note["created_revision"] < note["reviewed_revision"]),
            "note review revision",
        )


def _catalog(state: dict, carried: dict | None, archive: dict[str, dict], historical: bool = False) -> None:
    derivation = state["derivation"]
    _derivation(derivation)
    notes = _list(state["evidence_notes"], evidence.MAX_NOTES)
    entries = _list(state["evidence_catalog"])
    _unique([n["id"] for n in notes])
    _unique([e["id"] for e in entries])
    for note in notes:
        _note(note, derivation)
    for entry in [*entries, *(e for n in notes for e in n["evidence"])]:
        _origin(entry, derivation)
        if entry["id"] in archive:
            _need(_equal(archive[entry["id"]], entry), "conflicting sealed evidence identity")
        else:
            _record(entry)
            archive[entry["id"]] = entry
    # Catalogs are complete, unlike a note's selection. Reproject with the saved identities, including
    # continuously present versions inherited from a fork. A pin's selected model is NOT its carried model.
    projected = dict(state)
    # A pin freezes catalog entries even if the curator excluded the model input.
    # Validate those records and bindings as archived; today's model cannot replay them.
    replayable = (
        [e for e in entries if e["origin"]["kind"] == "checkpoint" or e["layer"] not in {"sst", "source-dialect"}]
        if historical
        else entries
    )
    projected["evidence_catalog"] = replayable
    evidence.refresh("portable-check", state["revision"], projected, state["graph"], checkpoints.preview(carried))
    _need(_equal(projected["evidence_catalog"], replayable), "catalog projection")
    _bindings(entries, complete=True)
    for note in notes:
        _bindings(note["evidence"], complete=False)
    if derivation and (info := derivation["source"]["artifact"]):
        source = [e for e in entries if _group(e) == derivation["source"]["id"] and "artifact" in e]
        records = {
            key: [e["record"] for e in source if e["kind"] == kind]
            for key, kind in (("nodes", "node"), ("edges", "edge"), ("witnesses", "raw"))
        }
        if info["format"] == "source-dialect/v1":
            preview = {k: v for k, v in info.items() if k != "fingerprint"} | records | {"unresolved": []}
            _need(evidence._digest(preview) == info["fingerprint"], "source dialect fingerprint")
        else:
            _need(
                info["node_types"] == sorted({n["sst_type"] for n in records["nodes"]})
                and info["relationship_types"] == sorted({e["edge_type"] for e in records["edges"]}),
                "pinned SST vocabulary",
            )


def _bindings(entries: list[dict], complete: bool) -> None:
    current = {e["id"]: e for e in entries}
    nodes = {}
    native_ids = set()
    raw = {}
    for entry in entries:
        group = (_group(entry), entry["layer"])
        key = (*group, entry["row"] if entry["layer"] == "sample" else entry["record"]["id"])
        _need(key not in native_ids, "duplicate native record")
        native_ids.add(key)
        if entry["kind"] == "raw":
            raw[key] = entry["id"]
        if entry["kind"] == "node":
            rec = entry["record"]
            nodes[key] = {
                "id": rec["id"],
                "name": entry["label"],
                "type": rec.get("kind", rec.get("type", rec.get("sst_type"))),
                **({"uncertain": True} if "uncertain" in rec else {}),
            }
    for e in entries:
        _witnesses(e, current, complete, raw)
        if e["kind"] == "edge":
            for endpoint in e["endpoints"].values():
                node = nodes.get((_group(e), e["layer"], endpoint["id"]))
                _need((not complete and node is None) or _equal(endpoint, node), "native endpoint identity")


def _history(older: dict, newer: dict) -> None:
    # Forks do not copy pins. Snapshots *in this file* share the same append-only review history.
    _need(_equal(older.get("derivation"), newer.get("derivation")), "derivation history")
    _need(older["gaps"] == newer["gaps"][: len(older["gaps"])], "source gap history")
    for field in ("proposals", "evidence_notes"):
        before, after = older.get(field, []), newer.get(field, [])
        _need(len(before) <= len(after), "review history")
        for left, right in zip(before, after[: len(before)], strict=True):
            _need(left["id"] == right["id"], "review history identity")
            if field == "proposals":
                # Both content hashes were checked. Edits may retract support, not erase a decision.
                _need(left["status"] == "pending" or left["status"] == right["status"], "proposal decision history")
                if left["status"] == "accepted":
                    _need(_equal(left["accepted_value"], right["accepted_value"]), "accepted answer history")
            else:
                mutable = {"status", "reviewed_in", "reviewed_revision"} if left["status"] == "pending" else set()
                _need(all(_equal(left[k], right[k]) for k in left.keys() - mutable), "sealed note history")


def _validate(document: dict) -> None:
    _keys(document, {"format", "head", "pins"})
    _need(document["format"] == "sst-notebook/v1", "format or version")
    head = document["head"]
    _keys(head, {"snapshot", "model"})
    pins = _list(document["pins"], checkpoints.MAX_PINS)
    summaries = [p["checkpoint"] for p in pins]
    carried, state = head["model"], head["snapshot"]
    _keys(state, _SNAPSHOT | set(evidence.FIELDS))
    store._bounded({**state, "checkpoints": summaries, "carried_model": checkpoints.preview(carried)})
    _model(carried)
    archive: dict[str, dict] = {}
    _projection(state)
    _catalog(state, carried, archive)
    previous_revision = -1
    size = 0
    for p in pins:
        _keys(p, {"checkpoint", "snapshot", "model"})
        pin, frozen, model = p["checkpoint"], p["snapshot"], p["model"]
        _summary(pin)
        _need(
            previous_revision < pin["revision"] < state["revision"] and pin["revision"] == frozen["revision"],
            "checkpoint revision sequence",
        )
        previous_revision = pin["revision"]
        _need(pin["has_model"] is (model is not None), "checkpoint model presence")
        size += len(json.dumps({"snapshot": frozen, "model": model}, ensure_ascii=True, separators=(",", ":")))
        _need(size <= checkpoints.MAX_PIN_BYTES, "checkpoint storage budget")
        store._bounded(frozen)
        _model(model)
        _keys(frozen, _SNAPSHOT | (set(evidence.FIELDS) if set(evidence.FIELDS).intersection(frozen) else set()))
        _projection(frozen)
        if "evidence_catalog" in frozen:
            _catalog(frozen, None, archive, historical=True)
        store._bounded(checkpoints.read(pin, frozen, model))
    history = [p["snapshot"] for p in pins] + [state]
    for older, newer in pairwise(history):
        _history(older, newer)
    _unique([p["id"] for p in summaries])
    _unique([p["name"].casefold() for p in summaries])
    for entry in archive.values():
        _witnesses(entry, archive, complete=False)


def validate(document: dict) -> None:
    """Reject inconsistent saved data. Validation does not redact, migrate or replace any part of the document."""
    try:
        _validate(document)
    except (
        AttributeError,
        IndexError,
        KeyError,
        TypeError,
        ValueError,
        OverflowError,
        RecursionError,
        ValidationError,
    ):
        # Neither parser exceptions nor schema dumps should echo input, even when the invalid data is a key.
        raise KnowledgeCreationError("Invalid portable notebook data. Open an intact sst-notebook/v1 file.") from None
