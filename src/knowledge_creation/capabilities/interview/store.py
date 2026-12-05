"""A private SQLite document per resume key. Revision checks and projections share one transaction."""

from contextlib import closing
import json
import os
from pathlib import Path
import secrets
import sqlite3
import stat
from typing import Any

from knowledge_creation.capabilities.interview import dialogue, inputs, review, sample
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


def _view(ident: str, rev: int, doc: dict, graph: dict, diff: dict) -> dict:
    from knowledge_creation.capabilities.interview import intelligence

    return {
        "domain_id": ident,
        "revision": rev,
        **doc,
        "question": dialogue.question(doc["answers"]),
        "graph": graph,
        "diff": diff,
        "intelligence": intelligence.configuration(),
    }


def _execute(op: str, args: dict[str, Any]) -> dict:
    root = _home()
    creating = op == "create_interview"
    if creating:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not root.exists():
        raise KnowledgeCreationError("Interview not found. Check the private resume key and server.")
    _private(root, directory=True)
    ident = secrets.token_hex(16) if creating else args["domain_id"]
    path = root / f"{ident}.sqlite3"
    if creating:
        # Reserve a new private file; never open a pre-existing document to create a domain.
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    elif not path.exists():
        raise KnowledgeCreationError("Interview not found. Check the private resume key and server.")
    _private(path, directory=False)
    writing = op.startswith("save_") or creating
    uri = path.as_uri() + ("?mode=rw" if writing else "?mode=ro")
    with closing(sqlite3.connect(uri, timeout=5, uri=True)) as db, db:
        if writing:
            db.execute("BEGIN IMMEDIATE")
        if creating:
            db.execute("CREATE TABLE interview (revision INTEGER NOT NULL, document TEXT NOT NULL, diff TEXT NOT NULL)")
            doc = {**dialogue.empty(), "proposals": [], "gaps": []}
            graph = sample.graph(doc)
            diff = sample.diff(graph, graph)
            db.execute("INSERT INTO interview VALUES(0,?,?)", (json.dumps(doc), json.dumps(diff)))
            return _view(ident, 0, doc, graph, diff)
        row = db.execute("SELECT revision, document, diff FROM interview").fetchone()
        if row is None:
            raise KnowledgeCreationError("Interview is incomplete on disk. Restore its backup or create a new one.")
        rev, raw, previous_diff = row
        doc = json.loads(raw)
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
        if "expected_revision" in args and args["expected_revision"] != rev:
            raise KnowledgeCreationError(
                f"Revision conflict: current revision is {rev}. Read the interview and review your edit before saving again."
            )
        if op == "reason_evidence":
            proposals = {p["id"]: p for p in doc["proposals"]}
            if any(i not in proposals for i in args["proposal_ids"]):
                raise KnowledgeCreationError(
                    "Select current proposals from this interview before requesting reasoning."
                )
            return {"selected": [proposals[i] for i in args["proposal_ids"]]}
        old = sample.graph(doc)
        if op == "read_interview":
            return _view(ident, rev, doc, old, json.loads(previous_diff))
        if op == "save_answer":
            old_value = doc["answers"].get(args["key"])
            dialogue.save_answer(doc["answers"], args["key"], args["value"])
            review.track_edit(doc, args["key"], old_value)
        elif op == "save_seed":
            if not review.queue(doc, args["seed"]):
                return _view(ident, rev, doc, old, json.loads(previous_diff))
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
        graph = sample.graph(doc)
        diff = sample.diff(old, graph)
        view = _view(ident, rev + 1, doc, graph, diff)
        # Provenance can repeat a value many times. Reject before commit, not in the wire adapter after a save.
        if len(json.dumps(view, ensure_ascii=True)) > VIEW_BUDGET:
            raise KnowledgeCreationError(
                "Use a smaller sample or shorter answers. The projected evidence exceeds the view limit; this revision was not saved."
            )
        db.execute("UPDATE interview SET revision=?, document=?, diff=?", (rev + 1, json.dumps(doc), json.dumps(diff)))
        return view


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
