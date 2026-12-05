"""Exercise checkpoint semantics at the public library boundary, including pre-checkpoint databases."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import sqlite3
from typing import Any

import pytest

from knowledge_creation import lib
from knowledge_creation.capabilities.interview import checkpoints, store
from knowledge_creation.schemas import KnowledgeCreationError

EMPTY_DIFF = {"added": [], "removed": [], "changed": []}
STATE_KEYS = {"revision", "answers", "sample", "mapping", "question", "proposals", "gaps", "graph", "diff"}


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "private"
    monkeypatch.setenv("KNOWLEDGE_CREATION_HOME", str(directory))
    return directory


def guarded(view: dict, op: str, **args: Any) -> dict:
    return lib.interview(op, {"domain_id": view["domain_id"], "expected_revision": view["revision"], **args})


def read(view: dict) -> dict:
    return lib.interview("read_interview", {"domain_id": view["domain_id"]})


def pin_args(view: dict, index: int = -1) -> dict:
    return {"domain_id": view["domain_id"], "checkpoint_id": view["checkpoints"][index]["id"]}


def pin_row(home: Path, view: dict) -> tuple:
    path = home / f"{view['domain_id']}.sqlite3"
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        return db.execute(
            "SELECT captured_at, payload FROM checkpoint WHERE id=?", (view["checkpoints"][0]["id"],)
        ).fetchone()


def draft(key: str, value: str) -> dict:
    return {
        "key": key,
        "value": value,
        "citations": [{"kind": "file", "locator": "workflow.yaml", "excerpt": f"The specification proposes {value}."}],
    }


def test_execution_record_is_evidence_only_after_supplied_and_mapped(home: Path) -> None:
    view = lib.interview("create_interview", {})
    view = guarded(view, "save_seed", seed={"proposals": [draft("domain", "Sort packets")]})
    view = guarded(view, "save_decision", proposal_id=view["proposals"][0]["id"], decision="accept")
    planned = guarded(view, "save_checkpoint", name="Procedure only")
    a = planned["checkpoints"][0]["id"]
    view = guarded(planned, "save_sample", format="csv", text="observed_run,activity\nrun-004,Sort packets\n")
    assert view["graph"] == planned["graph"]  # Neither the definition nor an unmapped paste invents an event.
    view = guarded(view, "save_mapping", source="observed_run", target="activity", label="reported activity")
    observed = guarded(view, "save_checkpoint", name="One reported run")
    detail = guarded(
        observed, "compare_checkpoint", checkpoint_id=a, other_checkpoint_id=observed["checkpoints"][1]["id"]
    )
    assert {r["kind"] for r in detail["diff"]["added"]} == {"sample-link", "sample-value"}
    report = view["graph"]["edges"][0]
    assert report["sources"][0]["source"] == {"column": "observed_run", "value": "run-004"}
    earlier = lib.interview("read_checkpoint", {"domain_id": view["domain_id"], "checkpoint_id": a})
    assert "run-004" not in json.dumps(earlier)
    assert earlier["snapshot"]["graph"]["edges"] == []


def test_undated_prerelease_pin_survives_read_and_later_pin(home: Path) -> None:
    view = lib.interview("create_interview", {})
    saved = guarded(view, "save_checkpoint", name="Undated pin")
    dbfile = home / (view["domain_id"] + ".sqlite3")
    with closing(sqlite3.connect(dbfile)) as db, db:
        db.execute("ALTER TABLE checkpoint DROP COLUMN captured_at")
    original = dbfile.read_bytes()
    old = read(saved)["checkpoints"][0]
    assert old["captured_at"] is None
    at = pin_args(saved)
    frozen = lib.interview("read_checkpoint", at)
    assert frozen["checkpoint"] == old
    assert dbfile.read_bytes() == original
    dated = guarded(saved, "save_checkpoint", name="Dated pin")
    assert dated["checkpoints"][0] == old
    assert datetime.fromisoformat(dated["checkpoints"][1]["captured_at"]).utcoffset() == timedelta(0)
    assert lib.interview("read_checkpoint", at) == frozen


def test_checkpoint_freezes_original_data_provenance_graph_model_and_time(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    view = lib.interview("create_interview", {})
    view = guarded(
        view,
        "save_seed",
        seed={
            "proposals": [draft("domain", "Archive"), draft("intent", "Index"), draft("intent", "Discard")],
            "gaps": ["No execution log supplied."],
        },
    )
    accepted, pending, rejected = (p["id"] for p in view["proposals"])
    view = guarded(view, "save_decision", proposal_id=accepted, decision="accept")
    view = guarded(view, "save_decision", proposal_id=rejected, decision="reject")
    view = guarded(view, "save_answer", key="intent", value="")
    view = guarded(view, "save_sample", format="tsv", text="unit\tstatus\nU1\tqueued\n")
    view = guarded(view, "save_mapping", source="unit", target="status", label="has status")
    model = {"text": '{"note":"raw input marker","nodes":[{"id":"enqueue","sst_type":"e"}],"edges":[]}'}
    start = datetime.now(UTC)
    saved = guarded(view, "save_checkpoint", name="Before edits", model=model)
    pin = saved["checkpoints"][0]
    captured = datetime.fromisoformat(pin["captured_at"])
    assert start <= captured <= datetime.now(UTC)
    assert captured.utcoffset() == timedelta(0)
    assert saved["revision"] == view["revision"] + 1
    assert pin["revision"] == view["revision"]
    assert saved["diff"] == EMPTY_DIFF
    assert pin["has_model"] is True
    at = pin_args(saved)
    frozen = lib.interview("read_checkpoint", at)
    assert frozen["checkpoint"] == pin
    assert frozen["snapshot"] == {k: view[k] for k in STATE_KEYS}
    assert frozen["model"] == lib.interview("preview_ontology", model)
    assert view["domain_id"] not in json.dumps(frozen)
    timestamp, payload = pin_row(home, saved)
    assert timestamp == pin["captured_at"]
    assert json.loads(payload) == {
        "snapshot": frozen["snapshot"],
        "model": {"input": model, "preview": frozen["model"]},
    }
    assert view["domain_id"] not in payload
    assert "intelligence" not in payload

    before_reflection = lib.interview("reflect_checkpoint", at)["reflection"]
    assert before_reflection == frozen["reflection"]
    counts = before_reflection["counts"]
    assert [counts[k] for k in ("accepted", "pending", "rejected", "sample_rows", "source_gaps")] == [1, 1, 1, 1, 1]
    assert before_reflection["explicit_gaps"] == ["intent"]
    assert "stage2_notes" in before_reflection["unanswered"]
    limits = " ".join(before_reflection["limits"])
    assert "mapped row" in limits
    assert "did not observe a run" in limits
    assert "Definitions" in limits
    nodes = view["graph"]["nodes"]
    domain = next(n for n in nodes if n["kind"] == "interview-answer")
    citation = next(s for s in domain["sources"] if s["kind"] == "citation")
    assert citation["proposal_id"] == accepted
    assert citation["excerpt"] == "The specification proposes Archive."
    assert {"Index", "Discard"}.isdisjoint(n["label"] for n in nodes)
    edge = view["graph"]["edges"][0]
    assert edge["sources"] == [
        {
            "kind": "row",
            "format": "tsv",
            "row": 1,
            "source": {"column": "unit", "value": "U1"},
            "target": {"column": "status", "value": "queued"},
        }
    ]
    for layer, kind, item in (
        ("working", "node", domain),
        ("working", "edge", edge),
        ("model", "node", frozen["model"]["nodes"][0]),
    ):
        reflection = lib.interview("reflect_checkpoint", {**at, "item_id": item["id"]})["reflection"]
        assert reflection["items"] == [{"layer": layer, "kind": kind, "item": item}]

    head = guarded(saved, "save_answer", key="domain", value="Later material")
    head = guarded(head, "save_decision", proposal_id=pending, decision="accept")
    head = guarded(head, "save_sample", format="csv", text="a,b\nnew,value")
    head = guarded(head, "save_seed", seed={"proposals": [], "gaps": ["Later gap"]})
    assert read(head)["checkpoints"] == [pin]
    comparison = guarded(head, "compare_checkpoint", checkpoint_id=pin["id"])
    assert comparison["changed_fields"] == [
        "answers.domain",
        "answers.intent",
        "sample",
        "mapping",
        "proposals",
        "gaps",
    ]
    assert all(comparison["diff"].values())
    assert pin_row(home, saved) == (timestamp, payload)
    with monkeypatch.context() as m:
        # Catch accidental re-projection from live state, even when the current code would happen to agree.
        m.setattr(checkpoints.ontology_preview, "preview", lambda *_: pytest.fail("re-parsed frozen model"))
        m.setattr(checkpoints.sample, "graph", lambda *_: pytest.fail("rebuilt frozen evidence"))
        assert lib.interview("read_checkpoint", at) == frozen
        assert lib.interview("reflect_checkpoint", at)["reflection"] == before_reflection
        later = next(n["id"] for n in head["graph"]["nodes"] if n["label"] == "Index")
        with pytest.raises(KnowledgeCreationError, match="not found"):
            lib.interview("reflect_checkpoint", {**at, "item_id": later})
    assert read(head) == head


def model_pair() -> tuple[dict, dict]:
    one: dict[str, list[dict]] = {
        "nodes": [
            {
                "id": "a",
                "name": "Start",
                "sst_type": "e",
                "grounding": {"sources": [{"ref": "spec", "quote": "Original."}]},
            },
            {"id": "b", "name": "Stop", "sst_type": "e"},
            {"id": "switched", "sst_type": "t"},
        ],
        "edges": [
            {
                "id": "link",
                "from": "a",
                "to": "b",
                "semantic_label": "precedes",
                "edge_type": "ST1",
                "grounding": {"tier": "unverified"},
            },
            {"id": "old", "from": "a", "to": "switched", "semantic_label": "uses", "edge_type": "ST2"},
        ],
    }
    two = deepcopy(one)
    two["nodes"][0]["grounding"]["sources"][0]["quote"] = "Revised."
    two["nodes"][2] = {"id": "new", "name": "Approver", "sst_type": "?-t"}
    two["edges"][0]["grounding"] = {"tier": "direct_evidence", "rationale": "Quoted by the artifact."}
    two["edges"][1].update(id="switched", to="new")
    two["nodes"].reverse()
    return {"text": json.dumps(one)}, {"text": json.dumps(two)}


def test_model_diffs_report_full_records_by_class_and_target_content_not_head(home: Path) -> None:
    one, two = model_pair()
    view = lib.interview("create_interview", {})
    view = guarded(view, "save_checkpoint", name="Original", model=one)
    view = guarded(view, "save_answer", key="domain", value="Revised domain")
    view = guarded(view, "save_checkpoint", name="Revised", model=two)
    head = guarded(view, "save_answer", key="intent", value="Head only")
    first, second = head["checkpoints"]
    baseline = {"checkpoint_id": first["id"]}
    compared = guarded(head, "compare_checkpoint", **baseline, other_checkpoint_id=second["id"])
    assert compared["checkpoint"] == first
    assert compared["target_checkpoint"] == second
    assert compared["current_revision"] == head["revision"]
    assert compared["current_revision"] != second["revision"]
    assert compared["changed_fields"] == ["answers.domain"]
    assert [n["label"] for n in compared["diff"]["added"]] == ["Revised domain"]
    changes = compared["model_comparison"]
    assert changes["status"] == "compared"
    assert changes["note"]
    projections = [lib.interview("preview_ontology", m) for m in (one, two)]
    for kind, added, removed, changed in (("nodes", "new", "switched", "a"), ("edges", "switched", "old", "link")):
        left, right = ({i["id"]: i for i in m[kind]} for m in projections)
        assert changes[kind] == {
            "added": [right[added]],
            "removed": [left[removed]],
            "changed": [{"id": changed, "before": left[changed], "after": right[changed], "fields": ["grounding"]}],
        }
    current = guarded(head, "compare_checkpoint", **baseline, model=two)
    assert current["target_checkpoint"] is None
    assert current["model_comparison"] == changes
    assert current["changed_fields"] == ["answers.domain", "answers.intent"]
    assert {n["label"] for n in current["diff"]["added"]} == {"Revised domain", "Head only"}
    reversed_pins = guarded(head, "compare_checkpoint", checkpoint_id=second["id"], other_checkpoint_id=first["id"])
    for kind in ("nodes", "edges"):
        reverse = reversed_pins["model_comparison"][kind]
        assert reverse["removed"] == changes[kind]["added"]
        assert reverse["added"] == changes[kind]["removed"]
        assert reverse["changed"][0]["before"] == changes[kind]["changed"][0]["after"]
    assert read(head) == head


def test_explicit_model_selection_not_assumed_even_with_carried_model(home: Path) -> None:
    view = guarded(lib.interview("create_interview", {}), "save_checkpoint", name="Example", model={"example": True})
    fork = guarded(view, "fork_checkpoint", checkpoint_id=view["checkpoints"][0]["id"])
    with_model = guarded(fork, "save_checkpoint", name="Carried", model={"carried": True})
    both = guarded(with_model, "save_checkpoint", name="None")
    with_pin, without_pin = both["checkpoints"]
    assert lib.interview("read_checkpoint", pin_args(both))["model"] is None
    for source, selector, expected_note in (
        (with_pin, {}, "current revision"),
        (with_pin, {"other_checkpoint_id": without_pin["id"]}, "target checkpoint"),
        (without_pin, {"other_checkpoint_id": with_pin["id"]}, "source checkpoint"),
        (without_pin, {"model": {"example": True}}, "source checkpoint"),
    ):
        result = guarded(both, "compare_checkpoint", checkpoint_id=source["id"], **selector)["model_comparison"]
        assert result["status"] == "not_comparable"
        assert expected_note in result["note"]
        assert result["nodes"] is None
        assert result["edges"] is None
    for selection in ({"carried": True}, {"example": True}):
        diff = guarded(both, "compare_checkpoint", checkpoint_id=with_pin["id"], model=selection)["model_comparison"]
        assert diff["status"] == "compared"
        assert diff["nodes"] == diff["edges"] == EMPTY_DIFF
    for selection in (
        {"other_checkpoint_id": with_pin["id"]},
        {"other_checkpoint_id": without_pin["id"], "model": {"example": True}},
        {"model": None},
        {"model": {"example": 1}},
        {"model": {"example": True, "carried": True}},
        {"model": {"nodes": [], "edges": []}},
        {"other_checkpoint_id": None},
        {"model": {"text": "not a model"}},
    ):
        with pytest.raises(KnowledgeCreationError):
            guarded(both, "compare_checkpoint", checkpoint_id=with_pin["id"], **selection)
    for op, args in (
        ("save_checkpoint", {"name": "Absent"}),
        ("compare_checkpoint", {"checkpoint_id": view["checkpoints"][0]["id"]}),
    ):
        with pytest.raises(KnowledgeCreationError, match="carried"):
            guarded(view, op, model={"carried": True}, **args)
    assert read(both) == both
    assert read(view) == view


def test_resumed_fork_owns_state_while_ids_and_handoff_stay_private(home: Path) -> None:
    view = guarded(
        lib.interview("create_interview", {}),
        "save_seed",
        seed={"proposals": [draft("domain", "Pending domain")], "gaps": ["Describe custody."]},
    )
    view = guarded(view, "save_sample", format="csv", text="group,code\nPrivateGroup,PrivateCode")
    view = guarded(view, "save_mapping", source="group", target="code", label="assigns")
    view = guarded(view, "save_checkpoint", name="Branch point", model={"example": True})
    source_id = view["checkpoints"][0]["id"]
    frozen = lib.interview("read_checkpoint", pin_args(view))
    original = guarded(view, "save_answer", key="domain", value="Original only")
    fork = guarded(original, "fork_checkpoint", checkpoint_id=source_id)
    assert fork == read(fork)
    assert fork["domain_id"] != original["domain_id"]
    assert fork["revision"] == 0
    assert fork["checkpoints"] == []
    assert fork["diff"] == EMPTY_DIFF
    assert fork["carried_model"] == frozen["model"]
    assert fork["carried_model"]["example"] is True
    for field in STATE_KEYS - {"revision", "diff"}:
        assert fork[field] == frozen["snapshot"][field]
    assert original["domain_id"] not in json.dumps(fork)
    assert source_id not in json.dumps(fork)
    fork = guarded(read(fork), "save_decision", proposal_id=fork["proposals"][0]["id"], decision="accept")
    fork = guarded(fork, "save_checkpoint", name="Independent")
    assert read(fork) == fork
    assert read(original) == original
    assert lib.interview("read_checkpoint", pin_args(original)) == frozen
    for other, foreign in ((fork, source_id), (original, fork["checkpoints"][0]["id"])):
        for op in ("read_checkpoint", "reflect_checkpoint", "fork_checkpoint", "compare_checkpoint"):
            args = {"domain_id": other["domain_id"], "checkpoint_id": foreign}
            if op in ("fork_checkpoint", "compare_checkpoint"):
                args.update(expected_revision=other["revision"])
            with pytest.raises(KnowledgeCreationError, match="not found") as failure:
                lib.interview(op, args)
            assert foreign not in str(failure.value)
            assert other["domain_id"] not in str(failure.value)
        with pytest.raises(KnowledgeCreationError, match="not found"):
            guarded(
                other, "compare_checkpoint", checkpoint_id=other["checkpoints"][0]["id"], other_checkpoint_id=foreign
            )
    for notebook, domain in ((original, "Original only"), (fork, "Pending domain")):
        result = lib.interview("export_handoff", {"domain_id": notebook["domain_id"]})
        assert set(result) == {"handoff_note", "recipe_path", "output_dir", "revision"}
        assert result["handoff_note"] == {
            "domain": domain,
            "intent": "",
            "scope_in": [],
            "scope_out": [],
            "focal_points": [],
            "principles": [],
            "stage2_notes": [],
            "relationships": [],
        }
        assert notebook["domain_id"] not in json.dumps(result)
    assert len(list(home.iterdir())) == 2
    if os.name != "nt":
        assert home.stat().st_mode & 0o077 == 0
        assert all(p.stat().st_mode & 0o077 == 0 for p in home.iterdir())


@pytest.mark.parametrize("version", ["0.1", "0.2"])
def test_existing_three_column_databases_upgrade_only_on_successful_pin(home: Path, version: str) -> None:
    home.mkdir(mode=0o700)
    ident = "1" * 32
    path = home / f"{ident}.sqlite3"
    doc: dict = {"answers": {"domain": "Original"}, "sample": None, "mapping": None}
    if version == "0.2":
        doc.update(
            proposals=[{**draft("intent", "Legacy"), "id": "2" * 32, "status": "pending"}],
            gaps=["Describe legacy source."],
        )
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE interview (revision INTEGER NOT NULL, document TEXT NOT NULL, diff TEXT NOT NULL)")
        db.execute("INSERT INTO interview VALUES(7,?,?)", (json.dumps(doc), json.dumps(EMPTY_DIFF)))
    path.chmod(0o600)
    original_bytes = path.read_bytes()
    v = read({"domain_id": ident})
    assert v["revision"] == 7
    assert v["answers"] == doc["answers"]
    assert v["proposals"] == doc.get("proposals", [])
    assert v["gaps"] == doc.get("gaps", [])
    assert v["checkpoints"] == []
    assert v["carried_model"] is None
    with pytest.raises(KnowledgeCreationError, match="not found"):
        lib.interview("read_checkpoint", {"domain_id": ident, "checkpoint_id": "0" * 32})
    with pytest.raises(KnowledgeCreationError, match="Revision conflict"):
        guarded(v, "save_checkpoint", expected_revision=6, name="Stale")
    assert path.read_bytes() == original_bytes
    saved = guarded(v, "save_checkpoint", name="Migrated")
    assert saved["revision"] == 8
    assert saved["checkpoints"][0]["revision"] == 7
    frozen = lib.interview("read_checkpoint", pin_args(saved))["snapshot"]
    assert frozen == {k: v[k] for k in STATE_KEYS}
    latest = guarded(saved, "save_answer", key="domain", value="After migration")
    assert read(latest) == latest
    assert latest["revision"] == 9
    assert read(guarded(latest, "fork_checkpoint", checkpoint_id=saved["checkpoints"][0]["id"]))["graph"] == v["graph"]


def test_no_files_on_read_or_discovery_and_guarded_failures_have_no_effect(home: Path) -> None:
    schema = lib.interview_schemas()["compare_checkpoint"]
    assert set(schema["required"]) == {"checkpoint_id", "expected_revision", "domain_id"}
    assert {"model", "other_checkpoint_id"} <= schema["properties"].keys()
    assert schema["additionalProperties"] is False
    for op in ("read_checkpoint", "reflect_checkpoint", "compare_checkpoint", "fork_checkpoint"):
        args: dict = {"domain_id": "8" * 32, "checkpoint_id": "9" * 32}
        if op in ("compare_checkpoint", "fork_checkpoint"):
            args["expected_revision"] = 0
        with pytest.raises(KnowledgeCreationError, match="not found"):
            lib.interview(op, args)
        assert not home.exists()
    initial = lib.interview("create_interview", {})
    saved = guarded(initial, "save_checkpoint", name="Unique")
    for op in ("save_checkpoint", "compare_checkpoint", "fork_checkpoint"):
        args = {"name": "Stale"} if op == "save_checkpoint" else {"checkpoint_id": saved["checkpoints"][0]["id"]}
        with pytest.raises(KnowledgeCreationError, match="Revision conflict"):
            guarded(initial, op, **args)
    for args in (
        {"name": "unique"},
        {"name": " "},
        {"name": "x\ny"},
        {"name": "x" * 81},
        {"name": "X", "captured_at": "caller-set"},
    ):
        with pytest.raises(KnowledgeCreationError):
            guarded(saved, "save_checkpoint", **args)
    assert len(list(home.iterdir())) == 1
    assert read(saved) == saved


def test_pin_quotas_and_read_size_are_checked_before_committing(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    initial = lib.interview("create_interview", {})
    # The example is in the eventual pin read, not in the live summary returned by save.
    monkeypatch.setattr(store, "VIEW_BUDGET", 2600)
    with pytest.raises(KnowledgeCreationError, match="view limit"):
        guarded(initial, "save_checkpoint", name="Too large to return", model={"example": True})
    assert read(initial) == initial
    plain = guarded(initial, "save_checkpoint", name="Plain")
    with monkeypatch.context() as m:
        used = len(pin_row(home, plain)[1])
        m.setattr(checkpoints, "MAX_PIN_BYTES", used + 1)
        with pytest.raises(KnowledgeCreationError, match="storage limit"):
            guarded(plain, "save_checkpoint", name="Too large to store")
    with monkeypatch.context() as m:
        m.setattr(checkpoints, "MAX_PINS", 1)
        with pytest.raises(KnowledgeCreationError, match="limit of 1"):
            guarded(plain, "save_checkpoint", name="Too many")
    assert read(plain) == plain


def test_fork_file_collision_preserves_existing_notebook(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    saved = guarded(lib.interview("create_interview", {}), "save_checkpoint", name="Pin")
    other = guarded(lib.interview("create_interview", {}), "save_answer", key="domain", value="Do not replace")
    monkeypatch.setattr(store.secrets, "token_hex", lambda *_: other["domain_id"])
    with pytest.raises(KnowledgeCreationError, match="storage unavailable"):
        guarded(saved, "fork_checkpoint", checkpoint_id=saved["checkpoints"][0]["id"])
    assert read(other) == other
    assert read(saved) == saved


def test_competing_pin_writes_capture_exactly_one_revision(home: Path) -> None:
    initial = lib.interview("create_interview", {})

    def pin(name: str) -> str:
        try:
            return guarded(initial, "save_checkpoint", name=name)["checkpoints"][0]["name"]
        except KnowledgeCreationError as exc:
            return "conflict" if "Revision conflict" in str(exc) else str(exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(pin, ("Earlier", "Later")))
    saved = read(initial)
    assert len(saved["checkpoints"]) == 1
    assert saved["revision"] == 1
    assert set(results) == {"conflict", saved["checkpoints"][0]["name"]}
    assert saved["checkpoints"][0]["revision"] == 0
