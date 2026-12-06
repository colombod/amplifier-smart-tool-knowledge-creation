"""Read exact stored shapes from disposable 0.5 notebooks, independently of the portable codec."""

from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
import sqlite3

import pytest

from knowledge_creation import lib
from knowledge_creation.capabilities.interview import checkpoints, portable_validation, store
from knowledge_creation.schemas import KnowledgeCreationError

validate = portable_validation.validate
DIALECT = {
    "dialect_text": json.dumps(
        {
            "format": "source-dialect/v1",
            "name": "Library",
            "version": "1",
            "node_types": ["Book", "Shelf", "Undeclared instance"],
            "relationship_types": ["stored at"],
            "witnesses": [
                {"id": "register", "label": "Observation", "fields": {"provider": False}},
                {"id": "other", "label": "Different observation"},
            ],
            "nodes": [
                {"id": "book", "name": "Dictionary", "type": "Book"},
                {"id": "shelf", "name": "A", "type": "Shelf"},
            ],
            "edges": [
                {"id": "location", "from": "book", "to": "shelf", "relation": "stored at", "witness_ids": ["register"]}
            ],
        }
    )
}


@pytest.fixture
def home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    root = tmp_path / "notebooks"
    monkeypatch.setenv("KNOWLEDGE_CREATION_HOME", str(root))
    return root


def save(view: dict, op: str, **args: object) -> dict:
    return lib.interview(op, {"domain_id": view["domain_id"], "expected_revision": view["revision"], **args})


def envelope(home: Path, view: dict) -> dict:
    # Read only this test's generated database. Do not use the importer to manufacture its own oracle.
    with closing(sqlite3.connect((home / f"{view['domain_id']}.sqlite3").as_uri() + "?mode=ro", uri=True)) as db:
        rev, doc, diff, graph, model = db.execute("SELECT * FROM interview").fetchone()
        state = json.loads(doc) | {
            "revision": rev,
            "diff": json.loads(diff),
            "graph": json.loads(graph),
            "question": view["question"],
        }
        pins = [
            {
                "checkpoint": p,
                **json.loads(db.execute("SELECT payload FROM checkpoint WHERE id=?", (p["id"],)).fetchone()[0]),
            }
            for p in view["checkpoints"]
        ]
        return {
            "format": "sst-notebook/v1",
            "head": {"snapshot": state, "model": json.loads(model) if model else None},
            "pins": pins,
        }


def sample_pin() -> dict:
    v = lib.interview("create_interview", {})
    v = save(
        v,
        "save_sample",
        text='[{"domain_id":"sample column", "shelf":"A", "provider":false},{"domain_id":0,"shelf":"B"}]',
        format="json",
    )
    v = save(v, "save_mapping", source="domain_id", target="shelf", label="recorded at")
    return save(v, "save_checkpoint", name="Source", model=DIALECT)


def test_plain_undated_pin_and_preserved_user_data(home: Path) -> None:
    v = sample_pin()
    data = envelope(home, v)
    pin = data["pins"][0]
    assert "evidence_catalog" not in pin["snapshot"]
    pin["checkpoint"]["captured_at"] = None
    before = deepcopy(data)
    assert validate(data) is None
    assert data == before
    assert pin["snapshot"]["sample"]["rows"][0]["domain_id"] == "sample column"
    assert pin["model"]["preview"]["witnesses"][0]["fields"] == {"provider": False}


@pytest.fixture
def archived(home: Path) -> dict:
    v = sample_pin()
    v = save(v, "fork_checkpoint", checkpoint_id=v["checkpoints"][0]["id"])
    rows = [e for e in v["evidence_catalog"] if e["layer"] == "sample"]
    edges = [e for e in v["evidence_catalog"] if e["layer"] == "working" and e["kind"] == "edge"]
    first = rows[0]["id"]
    for decision in ("accept", "reject", None):
        v = save(
            v,
            "save_evidence_note",
            kind="answer",
            text="Reviewed row",
            selection=[first, edges[0]["id"]],
            required_inputs=[
                {
                    "name": "Reported flag",
                    "status": "witnessed",
                    "detail": "Present",
                    "evidence_ids": [first],
                    "match": {"evidence_id": first, "field": "provider", "equals": False},
                }
            ],
        )
        if decision:
            v = save(v, "save_evidence_review", note_id=v["evidence_notes"][-1]["id"], decision=decision)
    # This selection does not include the second edge's raw witness. Its ID survives, its row need not.
    v = save(v, "save_evidence_note", kind="comment", text="Other edge", selection=[edges[1]["id"]])
    v = save(v, "save_sample", text="replacement\nx", format="csv")
    return save(v, "save_checkpoint", name="Later model", model={"example": True})


def test_carried_model_is_independent_of_pin_and_archived_decisions_survive_fork(home: Path, archived: dict) -> None:
    data = envelope(home, archived)
    head, pin = data["head"], data["pins"][0]
    assert head["model"]["input"] == DIALECT
    assert pin["model"]["input"] == {"example": True}
    validate(data)
    v = save(archived, "fork_checkpoint", checkpoint_id=pin["checkpoint"]["id"])
    assert v["revision"] == 0 < v["evidence_notes"][1]["reviewed_revision"]
    assert [n["status"] for n in v["evidence_notes"]] == ["accepted", "rejected", "pending", "pending"]
    v = save(v, "save_evidence_review", note_id=v["evidence_notes"][2]["id"], decision="reject")
    assert v["evidence_notes"][2]["created_revision"] > v["evidence_notes"][2]["reviewed_revision"]
    validate(envelope(home, v))


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("format",), "sst-notebook/v2"),
        (("domain_id",), "not portable"),
        (("head", "intelligence"), {}),
        (("head", "snapshot", "path"), "ignored"),
        (("head", "snapshot", "evidence_catalog", 0, "runtime"), {}),
        (("head", "snapshot", "revision"), True),
        (("pins", 0, "checkpoint", "has_model"), 1),
        (("pins", 0, "model", "preview", "example"), 1),
        (("head", "model", "preview", "witnesses", 0, "fields", "provider"), 0),
        (("pins", 0, "checkpoint", "revision"), 1),
        (("pins", 0, "checkpoint", "captured_at"), "Jan 1"),
        (("head", "snapshot", "evidence_notes", 0, "required_inputs", 0, "match_result"), "unavailable"),
        (("head", "snapshot", "evidence_notes", 0, "coverage"), "partial"),
        (("head", "snapshot", "evidence_notes", 0, "reviewed_in"), None),
        (("head", "snapshot", "evidence_notes", 0, "status"), "rejected"),
        (("head", "snapshot", "evidence_notes", 0, "required_inputs", 0, "evidence_ids"), []),
        (("head", "snapshot", "question", "stage"), True),
    ],
)
def test_malformed_saved_shapes_and_typed_inconsistencies(
    home: Path, archived: dict, path: tuple, value: object
) -> None:
    data = envelope(home, archived)
    target = data
    for part in path[:-1]:
        target = target[part]
    target[path[-1]] = value
    with pytest.raises(KnowledgeCreationError):
        validate(data)


def test_archived_witness_must_bind_same_selected_raw_record(home: Path, archived: dict) -> None:
    data = envelope(home, archived)
    data["pins"] = []
    state = data["head"]["snapshot"]
    note = state["evidence_notes"][0]
    state["evidence_notes"] = [note]
    note["evidence"][1]["witness_ids"] = ["a" * 32]
    with pytest.raises(KnowledgeCreationError, match="witness"):
        validate(data)


def test_foreign_sealed_record_does_not_replace_a_version_with_the_same_id(home: Path, archived: dict) -> None:
    data = envelope(home, archived)
    data["head"]["snapshot"]["evidence_notes"][0]["evidence"][0]["record"]["shelf"] = "C"
    with pytest.raises(KnowledgeCreationError):
        validate(data)


def test_source_dialect_derivation_and_inherited_catalog(home: Path) -> None:
    source = sample_pin()
    d = save(source, "derive_interview", checkpoint_id=source["checkpoints"][0]["id"], target_domain="Target")
    edge = next(e for e in d["evidence_catalog"] if e["kind"] == "edge" and e["layer"] == "source-dialect")
    d = save(d, "save_evidence_note", kind="question", text="Is this placement current?", selection=[edge["id"]])
    d = save(d, "save_checkpoint", name="Target snapshot")
    data = envelope(home, d)
    validate(data)
    d2 = save(d, "derive_interview", checkpoint_id=d["checkpoints"][0]["id"], target_domain="Another target")
    validate(envelope(home, d2))
    data["pins"] = []
    state = data["head"]["snapshot"]
    c = state["evidence_catalog"]
    other = next(e for e in c if e["layer"] == "source-dialect" and e["record"]["id"] == "other")
    for e in [*c, *state["evidence_notes"][0]["evidence"]]:
        if e["id"] == edge["id"]:
            e["witness_ids"] = [other["id"]]
    with pytest.raises(KnowledgeCreationError, match="witness"):
        validate(data)


def test_accepted_proposal_cannot_support_later_manual_answer(home: Path) -> None:
    v = lib.interview("create_interview", {})
    proposals = [
        {
            "key": "domain",
            "value": v,
            "citations": [{"kind": "file", "locator": "shelf.txt", "excerpt": "Names in the catalog."}],
        }
        for v in ("Library", "Depot", "Store")
    ]
    v = save(v, "save_seed", seed={"proposals": proposals})
    v = save(v, "save_decision", proposal_id=v["proposals"][0]["id"], decision="accept")
    v = save(v, "save_decision", proposal_id=v["proposals"][1]["id"], decision="reject")
    v = save(v, "save_answer", key="domain", value="Park")
    data = envelope(home, v)
    validate(data)
    p = data["head"]["snapshot"]["proposals"][0]
    assert p["supported_indices"] == []
    p["supported_indices"] = [0]
    with pytest.raises(KnowledgeCreationError, match="citation support"):
        validate(data)


def test_store_budgets_are_applied_without_modification(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    v = sample_pin()
    data = envelope(home, v)
    before = deepcopy(data)
    with monkeypatch.context() as m:
        m.setattr(checkpoints, "MAX_PIN_BYTES", 100)
        with pytest.raises(KnowledgeCreationError, match="storage budget"):
            validate(data)
    monkeypatch.setattr(store, "VIEW_BUDGET", 100)
    with pytest.raises(KnowledgeCreationError, match="view limit"):
        validate(data)
    assert data == before
