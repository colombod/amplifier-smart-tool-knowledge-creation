"""A private SQLite document per resume key. Revision checks and projections share one transaction."""

from contextlib import closing
import json
import os
from pathlib import Path
import secrets
import sqlite3
import stat
import tempfile
from typing import Any

from knowledge_creation.capabilities.interview import checkpoints, dialogue, evidence, inputs, review, sample
from knowledge_creation.schemas import KnowledgeCreationError

RECIPE = "@knowledge-designer:recipes/domain-discovery.yaml"
# Leave room for the MCP response envelope and request id inside the host's 2 MB limit.
VIEW_BUDGET = 1_600_000


def _home() -> Path:
    configured = os.environ.get("KNOWLEDGE_CREATION_HOME")
    if configured is not None:
        root = Path(configured).expanduser()
        if not root.is_absolute():
            raise KnowledgeCreationError("Set KNOWLEDGE_CREATION_HOME to an absolute private directory.")
    elif os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "knowledge-creation"
    else:
        root = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "knowledge-creation"
    return root.absolute()


def _private(path: Path, directory: bool) -> None:
    mode = path.lstat().st_mode
    correct_type = stat.S_ISDIR(mode) if directory else stat.S_ISREG(mode)
    if not correct_type or (os.name != "nt" and mode & 0o077):
        raise KnowledgeCreationError("Use a private, non-symlink state directory (0700) with private files (0600).")


def _bounded(result: dict) -> dict:
    # Reject before committing, including the *read* of a proposed pin, not just its much smaller summary.
    if len(json.dumps(result, ensure_ascii=True)) > VIEW_BUDGET:
        raise KnowledgeCreationError(
            "Use a smaller model, sample or shorter answers. The projected evidence exceeds the view limit; no change was saved."
        )
    return result


def _view(ident: str, state: dict, pins: list[dict], carried: dict | None) -> dict:
    from knowledge_creation.capabilities.interview import intelligence

    return {
        "domain_id": ident,
        **state,
        "checkpoints": pins,
        "carried_model": checkpoints.preview(carried),
        "intelligence": intelligence.configuration(),
    }


def _new_database(path: Path, state: dict, pins: list[dict], carried: dict | None) -> None:
    # Publish only a closed, committed database. A collision must never overwrite another notebook.
    with tempfile.NamedTemporaryFile(dir=path.parents[0], suffix=".tmp", delete_on_close=False) as scratch:
        scratch.close()
        staged = Path(scratch.name)
        _private(staged, directory=False)
        with closing(sqlite3.connect(staged.as_uri() + "?mode=rw", timeout=5, uri=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE interview (revision INTEGER NOT NULL, document TEXT NOT NULL, diff TEXT NOT NULL, graph TEXT NOT NULL, carried_model TEXT)"
            )
            db.execute(
                "INSERT INTO interview VALUES(?,?,?,?,?)",
                (
                    state["revision"],
                    json.dumps(checkpoints.document(state)),
                    json.dumps(state["diff"]),
                    json.dumps(state["graph"]),
                    json.dumps(carried) if carried is not None else None,
                ),
            )
            checkpoints.restore(db, pins)
        if os.name == "nt":
            # Windows rename is exclusive; POSIX rename could replace an existing notebook.
            staged.rename(path)
        else:
            path.hardlink_to(staged)


def _create(
    root: Path, doc: dict, graph: dict, carried: dict | None, source: tuple[dict, dict, dict | None] | None = None
) -> dict:
    ident = secrets.token_hex(16)
    owner = evidence.scope(ident)
    if source is not None:
        pin, frozen, model = source
        artifact = checkpoints.preview(model)
        doc["derivation"] = {
            "target_domain": doc["answers"]["domain"],
            "source": {**pin, "artifact": evidence.artifact_info(artifact)},
        }
        doc["evidence_catalog"] = evidence.derive(owner, pin, frozen, artifact)
    else:
        evidence.rekey_fork(owner, doc)
    evidence.defaults(owner, 0, doc, graph, checkpoints.preview(carried))
    evidence.refresh(owner, 0, doc, graph, checkpoints.preview(carried))
    path = root / f"{ident}.sqlite3"
    diff = sample.diff(graph, graph)
    state = checkpoints.snapshot(0, doc, graph, diff)
    result = _bounded(_view(ident, state, [], carried))
    _new_database(path, state, [], carried)
    return result


def _save_document(op: str, args: dict, doc: dict) -> bool:
    if op == "save_answer":
        old_value = doc["answers"].get(args["key"])
        dialogue.save_answer(doc["answers"], args["key"], args["value"])
        review.track_edit(doc, args["key"], old_value)
    elif op == "save_seed":
        return review.queue(doc, args["seed"])
    elif op == "save_decision":
        review.decide(doc, args)
    elif op == "save_sample":
        doc["sample"] = sample.parse_sample(args["text"], args["format"])
        doc["mapping"] = None
    elif op == "save_mapping":
        if doc["sample"] is None:
            raise KnowledgeCreationError("Save a sample before choosing its mapping.")
        doc["mapping"] = sample.validate_mapping(doc["sample"], args["source"], args["target"], args["label"])
    else:
        raise KnowledgeCreationError("Unsupported write operation.")
    return True


def _existing(db: sqlite3.Connection, root: Path, op: str, args: dict) -> dict:
    if op in {"read_checkpoint", "reflect_checkpoint"}:
        pin, frozen, model = checkpoints.load(db, args["checkpoint_id"])
        if op == "read_checkpoint":
            return _bounded(checkpoints.read(pin, frozen, model))
        return _bounded({"checkpoint": pin, "reflection": checkpoints.reflection(frozen, model, args.get("item_id"))})

    row = db.execute("SELECT * FROM interview").fetchone()
    if row is None:
        raise KnowledgeCreationError("Interview is incomplete on disk. Restore its backup or create a new one.")
    rev = row["revision"]
    if "expected_revision" in args and args["expected_revision"] != rev:
        raise KnowledgeCreationError(
            f"Revision conflict: current revision is {rev}. Read the interview and review your edit before saving again."
        )
    if op in {"fork_checkpoint", "derive_interview"}:
        pin, frozen, model = checkpoints.load(db, args["checkpoint_id"])
        if op == "fork_checkpoint":
            return _create(root, checkpoints.document(frozen), frozen["graph"], model)
        target: dict = {**dialogue.empty(), "proposals": [], "gaps": []}
        dialogue.save_answer(target["answers"], "domain", args["target_domain"])
        return _create(root, target, sample.graph(target), None, (pin, frozen, model))

    doc = json.loads(row["document"])
    doc.setdefault("proposals", [])
    doc.setdefault("gaps", [])
    if op == "inspect_source":
        return doc["answers"]
    if op == "export_handoff":
        return {
            "handoff_note": dialogue.handoff(doc["answers"]),
            "recipe_path": RECIPE,
            "output_dir": "discovery",
            "revision": rev,
        }
    if op == "export_evidence":
        return _bounded(evidence.export(doc, rev))
    if op == "reason_evidence":
        proposals = {p["id"]: p for p in doc["proposals"]}
        if any(i not in proposals for i in args["proposal_ids"]):
            raise KnowledgeCreationError("Select current proposals from this interview before requesting reasoning.")
        return {"selected": [proposals[i] for i in args["proposal_ids"]]}

    # 0.2 databases have only revision, document and diff. Reads must not initialize or migrate them.
    columns = row.keys()
    old = json.loads(row["graph"]) if "graph" in columns else sample.graph(doc)
    carried = (
        json.loads(row["carried_model"]) if "carried_model" in columns and row["carried_model"] is not None else None
    )
    if op == "compare_checkpoint":
        source = checkpoints.load(db, args["checkpoint_id"])
        if "other_checkpoint_id" in args:
            target_pin, target, target_model = checkpoints.load(db, args["other_checkpoint_id"])
        else:
            target_pin, target = None, {**doc, "graph": old}
            target_model = checkpoints.select_model(args.get("model"), carried)
        return _bounded(checkpoints.compare(source, rev, target_pin, target, target_model))
    ident, pins = args["domain_id"], checkpoints.summaries(db)
    owner = evidence.scope(ident)
    evidence.defaults(owner, rev, doc, old, checkpoints.preview(carried))
    previous = json.loads(row["diff"])
    if op == "export_notebook":
        entries = []
        for pin in pins:
            _, frozen, model = checkpoints.load(db, pin["id"])
            entries.append({"checkpoint": pin, "snapshot": frozen, "model": model})
        return {"head": {"snapshot": checkpoints.snapshot(rev, doc, old, previous), "model": carried}, "pins": entries}
    if op == "read_interview":
        return _bounded(_view(ident, checkpoints.snapshot(rev, doc, old, previous), pins, carried))
    if op == "save_notebook_model":
        carried = checkpoints.select_model(args["model"], None)
        graph = old
        evidence.refresh(owner, rev + 1, doc, graph, checkpoints.preview(carried))
        if "carried_model" not in columns:
            db.execute("ALTER TABLE interview ADD COLUMN carried_model TEXT")
        db.execute("UPDATE interview SET carried_model=?", (json.dumps(carried),))
    elif op == "save_checkpoint":
        model = checkpoints.select_model(args.get("model"), carried)
        frozen = checkpoints.snapshot(rev, doc, old, previous)
        # Plain notebooks need only the existing snapshot: its saved graph and rows already carry the source.
        if not (doc["derivation"] or doc["evidence_notes"]):
            for key in evidence.FIELDS:
                frozen.pop(key)
        pin = checkpoints.insert(db, args["name"], frozen, model, pins)
        _bounded(checkpoints.read(pin, frozen, model))
        graph, pins = old, [*pins, pin]
    elif op == "save_evidence_note":
        evidence.save_note(doc, args, owner, rev + 1)
        graph = old
    elif op == "save_evidence_review":
        evidence.review_note(doc, args, owner, rev + 1)
        graph = old
    elif not _save_document(op, args, doc):
        return _view(ident, checkpoints.snapshot(rev, doc, old, previous), pins, carried)
    else:
        graph = sample.graph(doc)
        evidence.refresh(owner, rev + 1, doc, graph, checkpoints.preview(carried), replaced_sample=op == "save_sample")
    diff = sample.diff(old, graph)
    result = _bounded(_view(ident, checkpoints.snapshot(rev + 1, doc, graph, diff), pins, carried))
    if "graph" in columns:
        db.execute(
            "UPDATE interview SET revision=?, document=?, diff=?, graph=?",
            (rev + 1, json.dumps(doc), json.dumps(diff), json.dumps(graph)),
        )
    else:
        db.execute("UPDATE interview SET revision=?, document=?, diff=?", (rev + 1, json.dumps(doc), json.dumps(diff)))
    return result


def _execute(op: str, args: dict[str, Any]) -> dict:
    root = _home()
    if op == "create_interview":
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        _private(root, directory=True)
        doc = {**dialogue.empty(), "proposals": [], "gaps": []}
        return _create(root, doc, sample.graph(doc), None)
    if not root.exists():
        raise KnowledgeCreationError("Interview not found. Check the private resume key and server.")
    _private(root, directory=True)
    path = root / (args["domain_id"] + ".sqlite3")
    if not path.exists():
        raise KnowledgeCreationError("Interview not found. Check the private resume key and server.")
    _private(path, directory=False)
    # A fork or derivation leaves the source untouched, but must serialize the revision check with competing writers
    # until the destination commits (also in WAL mode). A plain read transaction is insufficient for this.
    lock = op.startswith("save_") or op in {"fork_checkpoint", "derive_interview"}
    uri = path.as_uri() + ("?mode=rw" if lock else "?mode=ro")
    with closing(sqlite3.connect(uri, timeout=5, uri=True)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE" if lock else "BEGIN")
        return _existing(db, root, op, args)


def interview(operation: str, arguments: dict[str, Any]) -> dict:
    args = inputs.validate(operation, arguments)
    try:
        snapshot = _execute(operation, args)
    except (sqlite3.Error, OSError, json.JSONDecodeError) as exc:
        raise KnowledgeCreationError(
            "Interview storage unavailable. Check the private directory, space and file integrity, then retry the read."
        ) from exc
    # Finish the read transaction before invoking an inspector or provider adapter.
    if operation == "inspect_source":
        from knowledge_creation.capabilities.interview import source_assistant

        return source_assistant.inspect_source({k: v for k, v in args.items() if k != "domain_id"}, snapshot)
    if operation == "reason_evidence":
        from knowledge_creation.capabilities.interview import intelligence

        return intelligence.reason(args, snapshot["selected"])
    return snapshot
