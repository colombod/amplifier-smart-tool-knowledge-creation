"""Check concrete native witness identity independently of the source dialect parser."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3

import pytest

from knowledge_creation import lib
from knowledge_creation.capabilities.interview import checkpoints, evidence, store
from knowledge_creation.schemas import KnowledgeCreationError


@pytest.fixture
def home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    path = tmp_path / "notebooks"
    monkeypatch.setenv("KNOWLEDGE_CREATION_HOME", str(path))
    return path


def save(view: dict, op: str, **fields: object) -> dict:
    return lib.interview(op, {"domain_id": view["domain_id"], "expected_revision": view["revision"], **fields})


def read(view: dict, op: str = "read_interview") -> dict:
    return lib.interview(op, {"domain_id": view["domain_id"]})


def test_dialect_witness_and_endpoint_ids_stay_in_their_own_pin_and_type_system() -> None:
    model = {
        "format": "source-dialect/v1",
        "name": "Parcel ledger",
        "version": "1",
        "node_types": ["Parcel", "Window"],
        "relationship_types": ["checked at"],
        "witnesses": [{"id": "w", "label": "Scan", "fields": {"received": False}}],
        "nodes": [
            {"id": "a", "name": "PX3", "type": "Parcel", "fields": {}, "witness_ids": ["w"]},
            {"id": "b", "name": "Returns", "type": "Window", "fields": {}, "witness_ids": None},
        ],
        "edges": [{"id": "ab", "from": "a", "to": "b", "relation": "checked at", "fields": {}, "witness_ids": ["w"]}],
    }
    frozen = {"graph": {"nodes": [], "edges": []}, "sample": None}
    pin = {"name": "Before returns", "id": "7" * 32, "revision": 3}
    entries = evidence.derive("notebook:first", pin, frozen, model)
    raw, left, right, link = entries
    assert [e["kind"] for e in entries] == ["raw", "node", "node", "edge"]
    assert all(e["origin"] == {"kind": "checkpoint", **pin} and e["layer"] == "source-dialect" for e in entries)
    assert [e["record"] for e in entries] == [*model["witnesses"], *model["nodes"], *model["edges"]]
    assert left["witness_ids"] == link["witness_ids"] == [raw["id"]]
    assert right["witness_ids"] is None
    assert link["record"]["witness_ids"] == ["w"]
    assert link["endpoints"] == {
        "from": {"id": "a", "name": "PX3", "type": "Parcel"},
        "to": {"id": "b", "name": "Returns", "type": "Window"},
    }
    assert evidence.derive("notebook:first", pin, frozen, model) == entries
    for other in (
        evidence.derive("notebook:second", pin, frozen, model),
        evidence.derive("notebook:first", {**pin, "id": "8" * 32}, frozen, model),
    ):
        assert {e["id"] for e in entries}.isdisjoint(e["id"] for e in other)
        assert other[-1]["witness_ids"] == [other[0]["id"]]


def test_declared_vocabulary_without_instances_survives_a_derived_pin_and_fork(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    artifact = {
        "format": "source-dialect/v1",
        "name": "Parcel ledger",
        "version": "1",
        "node_types": ["Window"],
        "relationship_types": ["checked at"],
        "nodes": [],
        "edges": [],
        "witnesses": [],
        "example": False,
        "unresolved": [],
    }
    # Supply the exact validated reader boundary; this test exercises storage rather than parsing.
    with monkeypatch.context() as m:
        m.setattr(checkpoints, "select_model", lambda *_: {"input": {"text": "fixture"}, "preview": artifact})
        v = save(
            lib.interview("create_interview", {}), "save_checkpoint", name="No instances", model={"text": "fixture"}
        )
    d = save(v, "derive_interview", checkpoint_id=v["checkpoints"][0]["id"], target_domain="Returns")
    vocabulary = d["derivation"]["source"]["artifact"]
    keys = ("format", "name", "version", "node_types", "relationship_types")
    assert {k: vocabulary[k] for k in keys} == {k: artifact[k] for k in keys}
    assert not any(e["layer"] == "source-dialect" for e in d["evidence_catalog"])
    d = save(d, "save_checkpoint", name="Review target")
    fork = save(d, "fork_checkpoint", checkpoint_id=d["checkpoints"][0]["id"])
    assert read(fork)["derivation"]["source"]["artifact"] == vocabulary


def test_exact_matches_are_typed_cited_and_persist_without_promoting_a_claim(home: Path) -> None:
    start = lib.interview("create_interview", {})
    v = save(
        start,
        "save_sample",
        format="json",
        text='[{"value":false,"unknown":null,"fields":"native column"},{"value":true}]',
    )
    a, b = [e["id"] for e in v["evidence_catalog"]]
    criterion = {"evidence_id": a, "field": "value", "equals": False}
    required = {
        "name": "Receipt",
        "detail": "The receipt flag on this row.",
        "status": "witnessed",
        "evidence_ids": [a],
    }
    note = {"kind": "answer", "text": "The flag is false in this row.", "selection": [a, b]}
    for bad in (
        {"equals": 0},
        {"equals": "false"},
        {"field": "absent", "equals": None},
        {"evidence_id": b},
        {"equals": 2**54},
        {"equals": {"value": False}},
        {"equals": []},
        {"equals": float("inf")},
    ):
        with pytest.raises(KnowledgeCreationError):
            save(v, "save_evidence_note", **note, required_inputs=[{**required, "match": {**criterion, **bad}}])
        assert read(v) == v
    v = save(
        v,
        "save_evidence_note",
        **note,
        required_inputs=[
            {**required, "match": criterion},
            {**required, "name": "Positive flag", "status": "contradicted", "match": {**criterion, "equals": True}},
            {**required, "name": "Final flag", "status": "missing", "match": {**criterion, "field": "absent"}},
            {**required, "name": "Curator description"},
            {**required, "name": "Existing null", "match": {**criterion, "field": "unknown", "equals": None}},
            {**required, "name": "Fields column", "match": {**criterion, "field": "fields", "equals": "native column"}},
        ],
    )
    original = v["evidence_notes"][0]
    assert [i["match_result"] for i in original["required_inputs"]] == [
        "matched",
        "mismatched",
        "unavailable",
        None,
        "matched",
        "matched",
    ]
    assert original["coverage"] == "partial"
    v = save(v, "save_evidence_review", note_id=original["id"], decision="accept")
    accepted = read(v, "export_evidence")["evidence_notes"][0]
    assert accepted["status"] == "accepted"
    assert accepted["required_inputs"] == original["required_inputs"]
    assert accepted["coverage"] == "partial"
    assert v["answers"] == {}
    v = save(v, "save_checkpoint", name="Mixed witness results")
    fork = save(v, "fork_checkpoint", checkpoint_id=v["checkpoints"][0]["id"])
    rebased = fork["evidence_notes"][0]
    assert rebased["id"] != accepted["id"]
    assert rebased["required_inputs"][0]["match"]["evidence_id"] == rebased["selection"][0] != a
    assert rebased["reviewed_revision"] == accepted["reviewed_revision"]
    assert rebased["reviewed_in"] == accepted["reviewed_in"]


def test_legacy_read_is_nonmutating_and_old_catalog_can_be_cited_after_resume(home: Path) -> None:
    home.mkdir(mode=0o700)
    ident = "2" * 32
    path = home / (ident + ".sqlite3")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE interview (revision INTEGER NOT NULL, document TEXT NOT NULL, diff TEXT NOT NULL)")
        db.execute(
            "INSERT INTO interview VALUES(9,?,?)",
            (
                json.dumps({"answers": {"domain": "Filed receipts"}, "sample": None, "mapping": None}),
                json.dumps({"added": [], "removed": [], "changed": []}),
            ),
        )
    path.chmod(0o600)
    before = path.read_bytes()
    old = read({"domain_id": ident})
    assert old["derivation"] is None
    assert old["evidence_notes"] == []
    assert read(old, "export_evidence")["evidence_notes"] == []
    assert path.read_bytes() == before
    item = old["evidence_catalog"][0]
    v = save(old, "save_checkpoint", name="Before review")
    assert read(v)["evidence_catalog"] == [item]
    v = save(v, "save_evidence_note", kind="comment", text="Source label", selection=[item["id"]])
    assert v["evidence_notes"][0]["evidence"] == [item]
    assert old["domain_id"] not in json.dumps(v["evidence_notes"])


def test_oversize_evidence_rolls_back_on_save_and_leaves_no_child_on_failed_derivation(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    v = save(lib.interview("create_interview", {}), "save_sample", format="csv", text="part,colour\nA,red")
    v = save(v, "save_checkpoint", name="Saved source")
    before = set(home.iterdir())
    with monkeypatch.context() as patch:
        patch.setattr(store, "VIEW_BUDGET", 100)
        with pytest.raises(KnowledgeCreationError, match="view limit"):
            save(v, "derive_interview", target_domain="New target", checkpoint_id=v["checkpoints"][0]["id"])
        with pytest.raises(KnowledgeCreationError, match="view limit"):
            save(v, "save_evidence_note", kind="comment", text="Row", selection=[v["evidence_catalog"][0]["id"]])
    assert set(home.iterdir()) == before
    assert read(v) == v
