"""Portable snapshots must survive a change of private store, not just a JSON parse."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from typing import Any

import pytest

from knowledge_creation import lib
from knowledge_creation.capabilities.interview import checkpoints, notebook, store
from knowledge_creation.schemas import KnowledgeCreationError


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "originals"
    monkeypatch.setenv("KNOWLEDGE_CREATION_HOME", str(path))
    return path


def save(view: dict, op: str, **fields: Any) -> dict:
    return lib.interview(op, {"domain_id": view["domain_id"], "expected_revision": view["revision"], **fields})


def read(view: dict, op: str = "read_interview", **fields: Any) -> dict:
    return lib.interview(op, {"domain_id": view["domain_id"], **fields})


def pin_views(view: dict) -> list[dict]:
    return [read(view, "read_checkpoint", checkpoint_id=pin["id"]) for pin in view["checkpoints"]]


def test_scratch_notebook_opens_twice_in_another_store(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KNOWLEDGE_CREATION_OPENAI_MODEL", "gpt-4o-mini")
    monkeypatch.setenv("KNOWLEDGE_CREATION_OPENAI_KEY", "synthetic-noncredential")
    view = lib.interview("create_interview", {})
    view = save(view, "save_answer", key="domain", value="Caf\u00e9 deposits")
    view = save(view, "save_checkpoint", name="Interview only")
    view = save(view, "save_sample", format="json", text='[{"z":null,"a":false},{"a":0,"z":"cup"}]')
    view = save(view, "save_mapping", source="a", target="z", label="assigned")
    view = save(view, "save_checkpoint", name="With samples", model={"example": True})
    view = save(view, "save_answer", key="intent", value="Account for refunds")
    assert view["diff"]["added"]
    pins = pin_views(view)
    handoff = read(view, "export_handoff")
    original_path = home / (view["domain_id"] + ".sqlite3")
    before = original_path.read_bytes()
    data = notebook.export_notebook(view["domain_id"], expected_revision=view["revision"])
    assert original_path.read_bytes() == before
    assert data == notebook.export_notebook(view["domain_id"])
    for hidden in (view["domain_id"], str(home), "synthetic-noncredential", "gpt-4o-mini", '"intelligence"'):
        assert hidden.encode() not in data
    assert b"Caf\xc3\xa9" in data
    assert b"\n  " in data
    assert data.endswith(b"\n")
    obj = json.loads(data)
    assert obj["format"] == "sst-notebook/v1"
    assert "evidence_catalog" not in obj["pins"][0]["snapshot"]
    assert [p["checkpoint"] for p in obj["pins"]] == view["checkpoints"]

    destination = home.parents[0] / "opened"
    monkeypatch.setenv("KNOWLEDGE_CREATION_HOME", str(destination))
    monkeypatch.delenv("KNOWLEDGE_CREATION_OPENAI_KEY")
    opened, other = (notebook.open_notebook(data) for _ in range(2))
    assert len({view["domain_id"], opened["domain_id"], other["domain_id"]}) == 3
    for v in (opened, other):
        assert v == read(v)
        assert v["intelligence"] != view["intelligence"]
        assert {**v, "domain_id": view["domain_id"], "intelligence": view["intelligence"]} == view
        assert pin_views(v) == pins
        assert notebook.export_notebook(v["domain_id"]) == data
        assert read(v, "export_handoff") == handoff
    edited = save(opened, "save_answer", key="domain", value="Different subject")
    edited = save(edited, "save_checkpoint", name="Third pin")
    assert len(edited["checkpoints"]) == 3
    assert read(other) == other
    with pytest.raises(KnowledgeCreationError, match="Revision conflict"):
        notebook.export_notebook(edited["domain_id"], expected_revision=view["revision"])
    assert original_path.read_bytes() == before
    if os.name != "nt":
        assert destination.stat().st_mode & 0o077 == 0
        assert all(path.stat().st_mode & 0o077 == 0 for path in destination.iterdir())


def test_derived_review_and_raw_carried_model_survive(home: Path) -> None:
    view = save(lib.interview("create_interview", {}), "save_sample", format="csv", text="slot,label\nA,open")
    selection = {"text": '{"comment":"original bytes","nodes":[{"id":"s","name":"Slot","sst_type":"t"}],"edges":[]}'}
    view = save(view, "save_checkpoint", name="Source", model=selection)
    derived = save(view, "derive_interview", checkpoint_id=view["checkpoints"][0]["id"], target_domain="Renewals")
    row = next(e for e in derived["evidence_catalog"] if e["kind"] == "raw")
    derived = save(derived, "save_evidence_note", kind="question", selection=[row["id"]], text="When did it open?")
    derived = save(derived, "save_evidence_review", note_id=derived["evidence_notes"][0]["id"], decision="accept")
    derived = save(derived, "save_checkpoint", name="Reviewed", model=selection)
    fork = save(derived, "fork_checkpoint", checkpoint_id=derived["checkpoints"][0]["id"])
    assert fork["carried_model"]
    fork = save(fork, "save_checkpoint", name="Carried", model={"carried": True})
    for original in (derived, fork):
        data = notebook.export_notebook(original["domain_id"])
        assert all(v["domain_id"].encode() not in data for v in (view, derived, fork))
        obj = json.loads(data)
        assert obj["pins"][0]["model"]["input"] == selection
        if original is fork:
            assert obj["head"]["model"]["input"] == selection
        opened = notebook.open_notebook(data)
        assert {**opened, "domain_id": original["domain_id"]} == original
        assert opened["evidence_notes"][0]["evidence"] == original["evidence_notes"][0]["evidence"]
        assert read(opened, "export_evidence") == read(original, "export_evidence")
        assert pin_views(opened) == pin_views(original)
        assert notebook.export_notebook(opened["domain_id"]) == data
        assert (
            save(opened, "save_answer", key="domain", value="Alternate target")["evidence_notes"]
            == original["evidence_notes"]
        )
        assert read(original) == original


def test_legacy_head_and_undated_pin_export_read_only(home: Path) -> None:
    ident = "d" * 32
    home.mkdir(mode=0o700)
    path = home / (ident + ".sqlite3")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE interview(revision INTEGER, document TEXT, diff TEXT)")
        db.execute(
            "INSERT INTO interview VALUES(1,?,?)",
            (
                json.dumps({"answers": {"domain": "Older book"}, "sample": None, "mapping": None}),
                json.dumps({"added": [], "removed": [], "changed": []}),
            ),
        )
    path.chmod(0o600)
    original = path.read_bytes()
    data = notebook.export_notebook(ident)
    assert path.read_bytes() == original
    assert {**notebook.open_notebook(data), "domain_id": ident} == read({"domain_id": ident})
    v = save(read({"domain_id": ident}), "save_checkpoint", name="Before clocks")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("ALTER TABLE checkpoint DROP COLUMN captured_at")
    before = path.read_bytes()
    portable = notebook.export_notebook(ident)
    old = notebook.open_notebook(portable)
    assert old["checkpoints"][0]["captured_at"] is None
    assert pin_views(old) == pin_views(v)
    assert notebook.export_notebook(old["domain_id"]) == portable
    saved = save(old, "save_checkpoint", name="After clocks")
    assert saved["checkpoints"][0]["captured_at"] is None
    assert saved["checkpoints"][1]["captured_at"] is not None
    assert path.read_bytes() == before


def test_large_history_with_only_its_actual_quota_available(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cell = "\u6c34" * 80
    paste = "left,right\n" + "\n".join(f"{i}{cell},{i}{cell}" for i in range(30))
    view = save(lib.interview("create_interview", {}), "save_sample", format="csv", text=paste)
    view = save(view, "save_mapping", source="left", target="right", label="Held by")
    ids = [e["id"] for e in view["evidence_catalog"] if e["kind"] == "edge"][:12]
    for i in range(4):
        view = save(view, "save_evidence_note", kind="comment", text=f"Question {i}", selection=ids)
    for i in range(15):
        view = save(view, "save_checkpoint", name=f"Pin {i}")
    path = home / (view["domain_id"] + ".sqlite3")
    with closing(sqlite3.connect(path)) as db:
        used = db.execute("SELECT SUM(length(payload)) FROM checkpoint").fetchone()[0]
    assert int(7.7 * 1024 * 1024) < used <= checkpoints.MAX_PIN_BYTES
    monkeypatch.setattr(checkpoints, "MAX_PIN_BYTES", used)
    data = notebook.export_notebook(view["domain_id"])
    opened = notebook.open_notebook(data)
    assert {**opened, "domain_id": view["domain_id"]} == view
    assert notebook.export_notebook(opened["domain_id"]) == data
    with pytest.raises(KnowledgeCreationError, match="storage limit"):
        save(opened, "save_checkpoint", name="Cannot fit")
    assert read(opened) == opened


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"", "Invalid"),
        (b"\xff", "Invalid"),
        (b"[]", "Invalid"),
        ('{"format":"sst-notebook/v1"}'.encode("utf-16"), "Invalid"),
        (b'{"format":"sst-notebook/v15"}', "Unsupported"),
        (b'{"format":"sst-notebook/v1","pins":[],"head":{},"extra":true}', "Invalid"),
        (b'{"format":"sst-notebook/v1","head":{"model":null,"snapshot":{"v":1,"v":2}},"pins":[]}', "Duplicate"),
        (b'{"format":"sst-notebook/v1","head":{"model":null,"snapshot":{"v":"\\uD800"}},"pins":[]}', "Invalid"),
        (b'{"invalid":Infinity}', "finite"),
        (b'{"invalid":1e500}', "finite"),
        (b'{"invalid":1e-500}', "high-precision"),
        (b'{"invalid":0.100000000000000001}', "high-precision"),
        (b'{"invalid":NaN}', "finite"),
        (b"[" * 65 + b"]" * 65, "nesting"),
        (b'{"values":[' + b"1," * 16_384 + b"0]}", "collection"),
        (b'{"format":"sst-notebook/v1"} trailing', "Invalid"),
    ],
)
def test_bad_bytes_have_no_storage_effect(home: Path, data: bytes, message: str) -> None:
    with pytest.raises(KnowledgeCreationError, match=message):
        notebook.open_notebook(data)
    assert not home.exists()


def test_size_and_revision_preflight(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(KnowledgeCreationError, match="Invalid"):
        notebook.export_notebook("../" + "a" * 29)
    with pytest.raises(KnowledgeCreationError, match="Invalid"):
        notebook.export_notebook("a" * 32, expected_revision=True)
    assert not home.exists()
    v = lib.interview("create_interview", {})
    data = notebook.export_notebook(v["domain_id"], expected_revision=0)
    monkeypatch.setattr(notebook, "MAX_NOTEBOOK_BYTES", len(data) - 1)
    with pytest.raises(KnowledgeCreationError, match="size limit"):
        notebook.open_notebook(data)
    with pytest.raises(KnowledgeCreationError, match="size limit"):
        notebook.export_notebook(v["domain_id"])
    assert read(v) == v


def test_collision_and_failed_second_pin_leave_original_untouched(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    view = save(lib.interview("create_interview", {}), "save_checkpoint", name="One")
    view = save(view, "save_checkpoint", name="Two")
    data = notebook.export_notebook(view["domain_id"])
    path = home / (view["domain_id"] + ".sqlite3")
    before = path.read_bytes()
    with monkeypatch.context() as m:
        m.setattr(notebook.secrets, "token_hex", lambda _: view["domain_id"])
        with pytest.raises(KnowledgeCreationError, match="storage unavailable"):
            notebook.open_notebook(data)
    with monkeypatch.context() as m:
        real_store = checkpoints._store_pin

        def fail_second(db: sqlite3.Connection, pin: dict, payload: str) -> None:
            assert list(home.glob("*.sqlite3")) == [path]
            if pin["name"] == "Two":
                assert db.execute("SELECT count(*) FROM checkpoint").fetchone() == (1,)
                raise sqlite3.OperationalError("simulated full disk")
            real_store(db, pin, payload)

        m.setattr(checkpoints, "_store_pin", fail_second)
        with pytest.raises(KnowledgeCreationError, match="storage unavailable"):
            notebook.open_notebook(data)
    assert list(home.iterdir()) == [path]
    assert path.read_bytes() == before
    assert read(view) == view


def test_open_bounds_destination_runtime_view_before_writing(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    view = lib.interview("create_interview", {})
    data = notebook.export_notebook(view["domain_id"])
    monkeypatch.setattr(store, "VIEW_BUDGET", len(json.dumps(view, ensure_ascii=True)) - 1)
    with pytest.raises(KnowledgeCreationError, match="view limit"):
        notebook.open_notebook(data)
    assert len(list(home.iterdir())) == 1
