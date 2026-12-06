"""Immutable, notebook-local pins. Snapshot data never includes live configuration or a resume key."""

from datetime import UTC, datetime
import json
import secrets
import sqlite3

from knowledge_creation.capabilities.interview import dialect, dialogue, evidence, ontology_preview, sample
from knowledge_creation.schemas import KnowledgeCreationError

MAX_PINS = 16
MAX_PIN_BYTES = 8 * 1024 * 1024
DOCUMENT_FIELDS = ("answers", "sample", "mapping", "proposals", "gaps")


def document(data: dict) -> dict:
    return {key: data[key] for key in (*DOCUMENT_FIELDS, *evidence.FIELDS) if key in data}


def snapshot(revision: int, doc: dict, graph: dict, diff: dict) -> dict:
    return {
        **document(doc),
        "revision": revision,
        "question": dialogue.question(doc["answers"]),
        "graph": graph,
        "diff": diff,
    }


def table_exists(db: sqlite3.Connection, name: str) -> bool:
    return db.execute("SELECT 1 FROM main.sqlite_schema WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _summary(ident: str, name: str, revision: int, has_model: int, captured_at: str | None) -> dict:
    return {"id": ident, "name": name, "revision": revision, "has_model": bool(has_model), "captured_at": captured_at}


def _has_capture_time(db: sqlite3.Connection) -> bool:
    return any(column[1] == "captured_at" for column in db.execute("PRAGMA table_info(checkpoint)"))


def summaries(db: sqlite3.Connection) -> list[dict]:
    if not table_exists(db, "checkpoint"):
        return []
    clock = "captured_at" if _has_capture_time(db) else "NULL"
    return [
        _summary(*row)
        for row in db.execute(f"SELECT id, name, revision, has_model, {clock} FROM checkpoint ORDER BY revision")
    ]


def select_model(selection: dict | None, carried: dict | None) -> dict | None:
    """Capture the explicit input and its validated display; omission always means no model."""
    if selection is None:
        return None
    if set(selection) == {"carried"} and selection["carried"] is True:
        if carried is None:
            raise KnowledgeCreationError(
                "No model was carried into this notebook. Supply a model or omit the model selector."
            )
        # Only the server's previously validated input is eligible. The caller cannot submit a projected graph.
        return carried
    if "dialect_text" in selection:
        return {"input": selection, "preview": dialect.preview(selection["dialect_text"])}
    return {"input": selection, "preview": ontology_preview.preview(selection)}


def _prepare_table(db: sqlite3.Connection) -> None:
    # Legacy databases are upgraded only inside the pin's write transaction, never by a read.
    db.execute(
        "CREATE TABLE IF NOT EXISTS checkpoint (id TEXT PRIMARY KEY, name TEXT NOT NULL, revision INTEGER UNIQUE NOT NULL, "
        "has_model INTEGER NOT NULL, captured_at TEXT, payload TEXT NOT NULL)"
    )
    if not _has_capture_time(db):
        # The prerelease format had no server clock. Leave those immutable pins undated.
        db.execute("ALTER TABLE checkpoint ADD COLUMN captured_at TEXT")


def _store_pin(db: sqlite3.Connection, pin: dict, payload: str) -> None:
    db.execute(
        "INSERT INTO checkpoint (id, name, revision, has_model, captured_at, payload) "
        "VALUES(:id, :name, :revision, :has_model, :captured_at, :payload)",
        {**pin, "payload": payload},
    )


def payload(state: dict, model: dict | None) -> str:
    return json.dumps({"snapshot": state, "model": model}, ensure_ascii=True, separators=(",", ":"))


def restore(db: sqlite3.Connection, pins: list[dict]) -> None:
    """Write validated immutable pins without regenerating their identities or dates."""
    if pins:
        _prepare_table(db)
        for p in pins:
            _store_pin(db, p["checkpoint"], payload(p["snapshot"], p["model"]))


def insert(db: sqlite3.Connection, name: str, state: dict, model: dict | None, pins: list[dict]) -> dict:
    if any(pin["name"].casefold() == name.casefold() for pin in pins):
        raise KnowledgeCreationError("Choose a different checkpoint name. A checkpoint with that name already exists.")
    if len(pins) >= MAX_PINS:
        raise KnowledgeCreationError(
            f"This notebook reached its limit of {MAX_PINS} checkpoints. Continue in a new notebook."
        )
    _prepare_table(db)
    data = payload(state, model)
    used = db.execute("SELECT COALESCE(SUM(length(payload)),0) FROM checkpoint").fetchone()[0]
    if used + len(data) > MAX_PIN_BYTES:
        raise KnowledgeCreationError(
            "This pin exceeds the notebook's checkpoint storage limit. Use a smaller model or continue in a new notebook."
        )
    pin = _summary(secrets.token_hex(16), name, state["revision"], model is not None, datetime.now(UTC).isoformat())
    _store_pin(db, pin, data)
    return pin


def load(db: sqlite3.Connection, ident: str) -> tuple[dict, dict, dict | None]:
    row = None
    if table_exists(db, "checkpoint"):
        clock = "captured_at" if _has_capture_time(db) else "NULL"
        row = db.execute(
            f"SELECT id, name, revision, has_model, {clock}, payload FROM checkpoint WHERE id=?", (ident,)
        ).fetchone()
    if row is None:
        raise KnowledgeCreationError("Checkpoint not found in this notebook. Select one of its saved checkpoints.")
    payload = json.loads(row[5])
    return _summary(*row[:5]), payload["snapshot"], payload["model"]


def preview(model: dict | None) -> dict | None:
    return model["preview"] if model is not None else None


def reflection(state: dict, model: dict | None, item_id: str | None = None) -> dict:
    """Ground a selection in the checkpoint, never in the current head or a provider's analysis."""
    graph = state["graph"]
    artifact = preview(model)
    answers, proposals = state["answers"], state["proposals"]
    counts = {
        "working_nodes": len(graph["nodes"]),
        "working_edges": len(graph["edges"]),
        "model_nodes": len(artifact["nodes"]) if artifact else 0,
        "model_edges": len(artifact["edges"]) if artifact else 0,
        "model_unresolved": len(artifact["unresolved"]) if artifact else 0,
        "sample_rows": len(state["sample"]["rows"]) if state["sample"] else 0,
        "source_gaps": len(state["gaps"]),
        **{status: sum(p["status"] == status for p in proposals) for status in ("accepted", "rejected", "pending")},
    }
    items = [
        {"layer": layer, "kind": kind, "item": item}
        for layer, records in (("working", graph), ("model", artifact))
        if records is not None and item_id is not None
        for kind in ("node", "edge")
        for item in records[kind + "s"]
        if item["id"] == item_id
    ]
    if item_id is not None and not items:
        raise KnowledgeCreationError(
            "Item not found at this checkpoint. Select an ID from its working graph or pinned model."
        )
    return {
        "counts": counts,
        "unanswered": [k for k in dialogue.KINDS if k not in answers],
        "explicit_gaps": [k for k in dialogue.KINDS if k in answers and not answers[k]],
        "items": items,
        "limits": [
            "Working graph items record answers, hints and mapped sample observations, not verified SST classifications.",
            "Pending and rejected proposals are not accepted answers. Accepting an excerpt does not verify its claims.",
            (
                "Definitions describe possible behavior. A mapped row shows values in the supplied sample, not proof "
                "that a workflow actually ran. This reflection did not observe a run or fetch an external source."
            ),
            (
                "Source dialect types, relationships and witness bindings are supplied records, not target classifications."
                if artifact and artifact.get("format") == "source-dialect/v1"
                else "Model types and grounding are claims in the supplied artifact, not an approval."
                if artifact and not artifact["example"]
                else "The included model is a synthetic example, not evidence about this notebook."
                if artifact
                else "No SST model was included in this checkpoint."
            ),
        ],
    }


def read(pin: dict, state: dict, model: dict | None) -> dict:
    return {"checkpoint": pin, "snapshot": state, "model": preview(model), "reflection": reflection(state, model)}


def _record_diff(before: list[dict], after: list[dict]) -> dict:
    left, right = ({row["id"]: row for row in rows} for rows in (before, after))
    return {
        "added": [right[i] for i in sorted(right.keys() - left.keys())],
        "removed": [left[i] for i in sorted(left.keys() - right.keys())],
        "changed": [
            {
                "id": i,
                "before": left[i],
                "after": right[i],
                "fields": sorted(k for k in left[i].keys() | right[i].keys() if left[i].get(k) != right[i].get(k)),
            }
            for i in sorted(left.keys() & right.keys())
            if left[i] != right[i]
        ],
    }


def _model_comparison(before: dict | None, after: dict | None, to_pin: bool) -> dict:
    missing = []
    if before is None:
        missing.append("The source checkpoint has no pinned SST model.")
    if after is None:
        missing.append(
            "The target checkpoint has no pinned SST model."
            if to_pin
            else "No model was selected for the current revision."
        )
    if before is None or after is None:
        return {"status": "not_comparable", "note": " ".join(missing), "nodes": None, "edges": None}
    if before.get("format") != after.get("format") or (
        before.get("format") == "source-dialect/v1" and before["name"] != after["name"]
    ):
        return {
            "status": "not_comparable",
            "note": "Different source model formats or dialects. Shared identifiers do not establish shared semantics.",
            "nodes": None,
            "edges": None,
        }
    if before.get("format") == "source-dialect/v1":
        return {
            "status": "compared",
            "note": f"Supplied {before['name']} source instances by ID. Comparison does not verify the source claims.",
            "nodes": _record_diff(before["nodes"], after["nodes"]),
            "edges": _record_diff(before["edges"], after["edges"]),
            "witnesses": _record_diff(before["witnesses"], after["witnesses"]),
            "vocabulary_changed": any(before[k] != after[k] for k in ("node_types", "relationship_types")),
        }
    source = "synthetic example" if before["example"] else "supplied artifact"
    target = "synthetic example" if after["example"] else "supplied artifact"
    return {
        "status": "compared",
        "note": f"Projected SST nodes and edges by ID, from {source} to {target}. These are definitions, not observed runs.",
        "nodes": _record_diff(before["nodes"], after["nodes"]),
        "edges": _record_diff(before["edges"], after["edges"]),
    }


def compare(
    source: tuple[dict, dict, dict | None], rev: int, target_pin: dict | None, target: dict, target_model: dict | None
) -> dict:
    pin, state, model = source
    changed = [f"answers.{k}" for k in dialogue.KINDS if state["answers"].get(k) != target["answers"].get(k)]
    changed += [k for k in ("sample", "mapping", "proposals", "gaps") if state[k] != target[k]]
    changed += [
        k
        for k, default in (("derivation", None), ("evidence_notes", []))
        if state.get(k, default) != target.get(k, default)
    ]
    diff = sample.diff(state["graph"], target["graph"])
    left, right = (
        {item["id"]: item for group in ("nodes", "edges") for item in g[group]}
        for g in (state["graph"], target["graph"])
    )
    return {
        "checkpoint": pin,
        "current_revision": rev,
        "target_checkpoint": target_pin,
        "diff": diff,
        "working_changes": [
            {"id": i, "before": left[i], "after": right[i]} for i in (r["id"] for r in diff["changed"])
        ],
        "changed_fields": changed,
        "model_comparison": _model_comparison(preview(model), preview(target_model), target_pin is not None),
    }
