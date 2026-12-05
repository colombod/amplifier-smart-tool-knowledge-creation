"""Exercise evidence curation and derivation through the public interview library."""

from copy import deepcopy
import json
from pathlib import Path
from typing import Any

import pytest

from knowledge_creation import lib
from knowledge_creation.schemas import KnowledgeCreationError

ROWS = [
    {"packet": "Pea", "shelf": "North", "trace": "mapped-row", "count": 2},
    {"packet": "", "shelf": "", "trace": "unmapped-row", "count": 0},
]
MODEL = {
    "text": json.dumps(
        {
            "nodes": [
                {"id": "seal", "name": "Seal packet", "sst_type": "e"},
                {"id": "packet", "name": "Packet", "sst_type": "t"},
            ],
            "edges": [
                {
                    "id": "uses-packet",
                    "from": "seal",
                    "to": "packet",
                    "semantic_label": "uses",
                    "edge_type": "ST2",
                }
            ],
        }
    )
}
TARGET = "Custody review"
NOTE_FIELDS = {
    "id",
    "kind",
    "text",
    "selection",
    "evidence",
    "rule",
    "required_inputs",
    "counterexample",
    "status",
    "coverage",
    "created_revision",
    "reviewed_revision",
}


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    directory = tmp_path / "private"
    monkeypatch.setenv("KNOWLEDGE_CREATION_HOME", str(directory))
    return directory


def guarded(view: dict, operation: str, **args: Any) -> dict:
    return lib.interview(operation, {"domain_id": view["domain_id"], "expected_revision": view["revision"], **args})


def read(view: dict) -> dict:
    return lib.interview("read_interview", {"domain_id": view["domain_id"]})


def export(view: dict) -> dict:
    return lib.interview("export_evidence", {"domain_id": view["domain_id"]})


def pin_args(view: dict) -> dict:
    return {"domain_id": view["domain_id"], "checkpoint_id": view["checkpoints"][-1]["id"]}


def derive(view: dict) -> dict:
    return guarded(view, "derive_interview", checkpoint_id=view["checkpoints"][-1]["id"], target_domain=TARGET)


def catalog_ids(view: dict) -> set[str]:
    return {entry["id"] for entry in view["evidence_catalog"]}


def raw_rows(view: dict, origin: str = "notebook") -> list[dict]:
    return [
        entry
        for entry in view["evidence_catalog"]
        if entry["kind"] == "raw" and entry["layer"] == "sample" and entry["origin"]["kind"] == origin
    ]


def note_args(entry: dict, kind: str = "comment", text: str = "Inspect this evidence.") -> dict:
    return {"kind": kind, "text": text, "selection": [entry["id"]]}


def answer_args(entry: dict) -> dict:
    return {
        **note_args(entry, kind="answer", text="The supplied row records a packet location."),
        "rule": "A populated packet and shelf records a reported location, not a completed transfer.",
        "required_inputs": [
            {
                "name": "Reported location",
                "status": "witnessed",
                "evidence_ids": [entry["id"]],
                "detail": "The selected row names Pea and North.",
            }
        ],
        "counterexample": "An empty packet or shelf does not establish a reported location.",
    }


def storage(home: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in home.iterdir()}


def pinned_source(mapped: bool = True) -> dict:
    view = guarded(lib.interview("create_interview", {}), "save_answer", key="domain", value="Seed exchange")
    view = guarded(view, "save_answer", key="intent", value="Track the source notebook only.")
    view = guarded(
        view,
        "save_seed",
        seed={
            "proposals": [
                {
                    "key": "scope_in",
                    "value": ["Source-only pending proposal"],
                    "citations": [{"kind": "file", "locator": "scope.txt", "excerpt": "Review source custody."}],
                }
            ],
            "gaps": ["Source-only gap"],
        },
    )
    view = guarded(view, "save_sample", format="json", text=json.dumps(ROWS))
    if mapped:
        view = guarded(view, "save_mapping", source="packet", target="shelf", label="reported on")
    return guarded(view, "save_checkpoint", name="Source evidence", model=MODEL)


@pytest.fixture
def source(home: Path) -> dict:
    return pinned_source()


def test_evidence_schema_discovery_does_not_open_storage(home: Path) -> None:
    schemas = lib.interview_schemas()
    for operation, required in (
        ("derive_interview", {"domain_id", "expected_revision", "checkpoint_id", "target_domain"}),
        ("save_evidence_note", {"domain_id", "expected_revision", "kind", "text", "selection"}),
        ("save_evidence_review", {"domain_id", "expected_revision", "note_id", "decision"}),
        ("export_evidence", {"domain_id"}),
    ):
        assert set(schemas[operation]["required"]) == required
        assert schemas[operation]["additionalProperties"] is False
    assert not home.exists()


@pytest.mark.parametrize("mapped", [False, True])
def test_derive_starts_fresh_from_named_pin_and_preserves_raw_working_and_typed_sst(home: Path, mapped: bool) -> None:
    source = pinned_source(mapped=mapped)
    pin = source["checkpoints"][-1]
    frozen = lib.interview("read_checkpoint", pin_args(source))
    later = guarded(source, "save_answer", key="intent", value="Later source-only change")
    later = guarded(later, "save_sample", format="csv", text="later,value\nnot,in-pin")
    derived = derive(later)
    assert source["derivation"] is None
    assert derived["domain_id"] != source["domain_id"]
    assert derived["revision"] == 0
    assert derived["answers"] == {"domain": TARGET}
    assert derived["sample"] is None
    assert derived["mapping"] is None
    assert derived["proposals"] == derived["gaps"] == derived["checkpoints"] == derived["evidence_notes"] == []
    assert derived["derivation"]["target_domain"] == TARGET
    origin_pin = derived["derivation"]["source"]
    assert {k: origin_pin[k] for k in pin} == pin
    assert origin_pin["artifact"]["format"] == "sst"
    assert origin_pin["artifact"]["node_types"] == ["e", "t"]
    assert origin_pin["artifact"]["relationship_types"] == ["ST2"]
    assert derived == read(derived)
    assert read(later) == later
    assert lib.interview("read_checkpoint", pin_args(source)) == frozen
    assert len(list(home.iterdir())) == 2

    catalog = derived["evidence_catalog"]
    assert len(catalog_ids(derived)) == len(catalog)
    pinned = [entry for entry in catalog if entry["origin"]["kind"] == "checkpoint"]
    assert all(entry["origin"]["id"] == pin["id"] for entry in pinned)
    assert [entry["record"] for entry in raw_rows(derived, "checkpoint")] == ROWS
    assert all({"id", "kind", "layer", "label", "record", "origin"} <= entry.keys() for entry in catalog)
    for kind in ("node", "edge"):
        assert [e["record"] for e in pinned if e["layer"] == "working" and e["kind"] == kind] == frozen["snapshot"][
            "graph"
        ][kind + "s"]
        assert [e["record"] for e in pinned if e["layer"] == "sst" and e["kind"] == kind] == frozen["model"][kind + "s"]
    edge = next(e for e in pinned if e["layer"] == "sst" and e["kind"] == "edge")
    for endpoint, expected in (
        ("from", {"id": "seal", "name": "Seal packet", "type": "e"}),
        ("to", {"id": "packet", "name": "Packet", "type": "t"}),
    ):
        assert {key: edge["endpoints"][endpoint][key] for key in expected} == expected
    mapped_edges = [e for e in pinned if e["layer"] == "working" and e["kind"] == "edge"]
    assert len(mapped_edges) == int(mapped)
    if mapped:
        row = raw_rows(derived, "checkpoint")[0]
        assert mapped_edges[0]["witness_ids"] == [row["id"]]
    assert "in-pin" not in json.dumps(catalog)
    assert source["domain_id"] not in json.dumps(derived)
    assert derived["domain_id"] not in json.dumps(export(derived))


def test_stale_writes_foreign_evidence_note_and_checkpoint_ids_are_transactional(home: Path, source: dict) -> None:
    derived = derive(source)
    foreign = derive(source)
    entry = raw_rows(derived, "checkpoint")[0]
    drafted = guarded(derived, "save_evidence_note", **note_args(entry))
    foreign = guarded(foreign, "save_evidence_note", **note_args(raw_rows(foreign, "checkpoint")[0]))
    before = storage(home)
    for view, operation, args in (
        (derived, "save_evidence_note", note_args(entry)),
        (derived, "save_evidence_review", {"note_id": drafted["evidence_notes"][0]["id"], "decision": "accept"}),
        (source, "derive_interview", {"checkpoint_id": source["checkpoints"][-1]["id"], "target_domain": TARGET}),
    ):
        revision = view["revision"] - 1 if operation == "derive_interview" else view["revision"]
        with pytest.raises(KnowledgeCreationError, match=r"[Rr]evision"):
            guarded(view, operation, expected_revision=revision, **args)
        assert storage(home) == before
    for operation, args in (
        ("save_evidence_note", note_args(raw_rows(foreign, "checkpoint")[0])),
        ("save_evidence_review", {"note_id": foreign["evidence_notes"][0]["id"], "decision": "accept"}),
        ("derive_interview", {"checkpoint_id": source["checkpoints"][-1]["id"], "target_domain": TARGET}),
    ):
        with pytest.raises(KnowledgeCreationError) as failure:
            guarded(drafted, operation, **args)
        assert drafted["domain_id"] not in str(failure.value)
        assert foreign["domain_id"] not in str(failure.value)
        assert storage(home) == before
    assert read(drafted) == drafted
    assert read(source) == source
    assert read(foreign) == foreign


@pytest.mark.parametrize("origin", ["notebook", "checkpoint"])
def test_notes_freeze_selection_and_ids_stay_stable_through_save_and_review(source: dict, origin: str) -> None:
    initial = derive(source) if origin == "checkpoint" else source
    catalog = deepcopy(initial["evidence_catalog"])
    entry = raw_rows(initial, origin)[0]
    drafted = guarded(initial, "save_evidence_note", **note_args(entry))
    note = drafted["evidence_notes"][-1]
    assert note.keys() >= NOTE_FIELDS
    assert note["kind"] == "comment"
    assert note["text"] == "Inspect this evidence."
    assert note["selection"] == [entry["id"]]
    assert note["evidence"] == [entry]
    assert note["rule"] is note["counterexample"] is note["reviewed_revision"] is None
    assert note["required_inputs"] == []
    assert note["status"] == "pending"
    assert note["coverage"] == "not_assessed"
    assert note["created_revision"] == drafted["revision"]
    assert drafted["revision"] == initial["revision"] + 1
    reviewed = guarded(drafted, "save_evidence_review", note_id=note["id"], decision="accept")
    accepted = reviewed["evidence_notes"][-1]
    assert accepted["status"] == "accepted"
    assert accepted["reviewed_revision"] == reviewed["revision"]
    assert accepted["created_revision"] == note["created_revision"]
    assert accepted["evidence"] == note["evidence"]
    assert initial["evidence_notes"] == []
    assert drafted["evidence_notes"][-1] == note
    assert drafted["evidence_catalog"] == reviewed["evidence_catalog"] == catalog
    assert read(reviewed) == reviewed


def test_sample_replacement_and_reversion_never_rebind_pending_or_accepted_notes(home: Path, source: dict) -> None:
    old_raw = raw_rows(source)
    old_ids = catalog_ids(source)
    view = guarded(source, "save_evidence_note", **note_args(old_raw[0], text="Accepted archive"))
    accepted_id = view["evidence_notes"][-1]["id"]
    view = guarded(view, "save_evidence_review", note_id=accepted_id, decision="accept")
    archived = deepcopy(view["evidence_notes"][-1])
    view = guarded(view, "save_evidence_note", **note_args(old_raw[0], text="Pending old row"))
    pending_id = view["evidence_notes"][-1]["id"]
    changed_rows = [{**row, "trace": "replacement"} for row in ROWS]
    replaced = guarded(view, "save_sample", format="json", text=json.dumps(changed_rows))
    replacement_ids = {entry["id"] for entry in raw_rows(replaced)}
    assert replacement_ids.isdisjoint(e["id"] for e in old_raw)
    reverted = guarded(replaced, "save_sample", format="json", text=json.dumps(ROWS))
    reverted = guarded(reverted, "save_mapping", source="packet", target="shelf", label="reported on")
    reverted_rows = raw_rows(reverted)
    assert [entry["record"] for entry in reverted_rows] == ROWS
    assert {entry["id"] for entry in reverted_rows}.isdisjoint(old_ids | replacement_ids)
    for kind in ("node", "edge"):
        before = {e["id"] for e in source["evidence_catalog"] if e["kind"] == kind and e.get("witness_ids")}
        after = {e["id"] for e in reverted["evidence_catalog"] if e["kind"] == kind and e.get("witness_ids")}
        assert before
        assert after
        assert before.isdisjoint(after)
    before = storage(home)
    with pytest.raises(KnowledgeCreationError):
        guarded(reverted, "save_evidence_review", note_id=pending_id, decision="accept")
    with pytest.raises(KnowledgeCreationError):
        guarded(reverted, "save_evidence_note", **note_args(old_raw[0]))
    assert storage(home) == before
    assert reverted["evidence_notes"][0] == archived
    assert export(reverted)["evidence_notes"] == [archived]
    rejected = guarded(reverted, "save_evidence_review", note_id=pending_id, decision="reject")
    assert rejected["evidence_notes"][-1]["status"] == "rejected"
    assert rejected["evidence_notes"][-1]["evidence"] == [old_raw[0]]
    assert export(rejected)["evidence_notes"] == [archived]


@pytest.mark.parametrize("gap_status", ["missing", "ambiguous", "contradicted"])
def test_partial_derived_answer_can_be_reviewed_without_promoting_coverage_or_answers(
    source: dict, gap_status: str
) -> None:
    derived = derive(source)
    args = answer_args(raw_rows(derived, "checkpoint")[0])
    args["required_inputs"].append(
        {
            "name": "Completed transfer",
            "status": gap_status,
            "evidence_ids": [],
            "detail": "The selected evidence does not establish a completed transfer.",
        }
    )
    drafted = guarded(derived, "save_evidence_note", **args)
    note = drafted["evidence_notes"][-1]
    assert note["kind"] == "answer"
    assert note["rule"] == args["rule"]
    assert note["counterexample"] == args["counterexample"]
    assert note["coverage"] == "partial"
    assert note["status"] == "pending"
    for actual, required in zip(note["required_inputs"], args["required_inputs"], strict=True):
        assert {key: actual[key] for key in required} == required
    reviewed = guarded(drafted, "save_evidence_review", note_id=note["id"], decision="accept")
    assert reviewed["evidence_notes"][-1]["coverage"] == "partial"
    assert reviewed["evidence_notes"][-1]["status"] == "accepted"
    assert reviewed["answers"] == derived["answers"]
    assert reviewed["graph"] == derived["graph"]


def test_witnessed_derived_answer_keeps_concrete_selected_records(source: dict) -> None:
    derived = derive(source)
    entry = raw_rows(derived, "checkpoint")[0]
    drafted = guarded(derived, "save_evidence_note", **answer_args(entry))
    note = drafted["evidence_notes"][-1]
    assert note["coverage"] == "witnessed"
    assert note["required_inputs"][0]["evidence_ids"] == note["selection"] == [entry["id"]]
    assert note["evidence"] == [entry]
    assert note["status"] == "pending"
    assert export(drafted)["evidence_notes"] == []


def test_derived_answer_requires_pinned_selection_rule_inputs_detail_and_counterexample(
    home: Path, source: dict
) -> None:
    derived = derive(source)
    entry = raw_rows(derived, "checkpoint")[0]
    valid = answer_args(entry)
    invalid = [
        {key: value for key, value in valid.items() if key != missing}
        for missing in ("rule", "required_inputs", "counterexample")
    ]
    invalid.append({**valid, "required_inputs": []})
    local = next(e for e in derived["evidence_catalog"] if e["origin"]["kind"] == "notebook")
    invalid.append(answer_args(local))
    for field, value in (("detail", ""), ("detail", " "), ("evidence_ids", [])):
        args = deepcopy(valid)
        args["required_inputs"][0][field] = value
        invalid.append(args)
    unselected = raw_rows(derived, "checkpoint")[1]
    args = deepcopy(valid)
    args["required_inputs"][0]["evidence_ids"] = [unselected["id"]]
    invalid.append(args)
    before = storage(home)
    for args in invalid:
        with pytest.raises(KnowledgeCreationError):
            guarded(derived, "save_evidence_note", **args)
        assert read(derived) == derived
        assert storage(home) == before


def test_viewing_pins_models_exports_or_resume_never_promotes_notes_or_source_answers(home: Path, source: dict) -> None:
    derived = derive(source)
    derived = guarded(derived, "save_evidence_note", **answer_args(raw_rows(derived, "checkpoint")[0]))
    derived = guarded(derived, "save_checkpoint", name="Pending review")
    before = storage(home)
    for _ in range(2):
        assert read(derived) == derived
        assert read(source) == source
        lib.interview("read_checkpoint", pin_args(source))
        lib.interview("reflect_checkpoint", pin_args(source))
        lib.interview("read_checkpoint", pin_args(derived))
        guarded(source, "compare_checkpoint", checkpoint_id=source["checkpoints"][-1]["id"])
        lib.interview("preview_ontology", MODEL)
        assert export(derived)["evidence_notes"] == []
        assert lib.interview("export_handoff", {"domain_id": derived["domain_id"]})["handoff_note"]["intent"] == ""
        assert storage(home) == before
    assert derived["evidence_notes"][-1]["status"] == "pending"


def test_pin_resume_and_fork_preserve_frozen_provenance_and_allow_independent_review(home: Path, source: dict) -> None:
    derived = derive(source)
    entry = raw_rows(derived, "checkpoint")[0]
    derived = guarded(derived, "save_evidence_note", **{**answer_args(entry), "text": "First pending"})
    edge = next(e for e in derived["evidence_catalog"] if e["layer"] == "sst" and e["kind"] == "edge")
    derived = guarded(derived, "save_evidence_note", **note_args(edge, kind="question", text="Second pending"))
    pinned = guarded(derived, "save_checkpoint", name="Before curator decisions")
    frozen = lib.interview("read_checkpoint", pin_args(pinned))
    assert frozen["snapshot"]["derivation"] == derived["derivation"]
    assert frozen["snapshot"]["evidence_notes"] == derived["evidence_notes"]
    live = guarded(read(pinned), "save_evidence_review", note_id=pinned["evidence_notes"][0]["id"], decision="accept")
    fork = guarded(live, "fork_checkpoint", checkpoint_id=pinned["checkpoints"][-1]["id"])
    assert fork["revision"] == 0
    assert fork["derivation"] == pinned["derivation"]
    assert catalog_ids(fork).isdisjoint(catalog_ids(pinned))
    for inherited, original in zip(fork["evidence_notes"], derived["evidence_notes"], strict=True):
        for field in (
            "kind",
            "text",
            "rule",
            "counterexample",
            "status",
            "coverage",
            "created_revision",
            "reviewed_revision",
        ):
            assert inherited[field] == original[field]
        assert inherited["selection"] == [e["id"] for e in inherited["evidence"]]
        assert set(inherited["selection"]) <= catalog_ids(fork)
        for transferred, required in zip(inherited["required_inputs"], original["required_inputs"], strict=True):
            assert set(transferred["evidence_ids"]) <= set(inherited["selection"])
            for field in ("name", "status", "detail"):
                assert transferred[field] == required[field]
        assert [
            {key: value for key, value in e.items() if key not in {"id", "witness_ids"}} for e in inherited["evidence"]
        ] == [
            {key: value for key, value in e.items() if key not in {"id", "witness_ids"}} for e in original["evidence"]
        ]
    fork = guarded(read(fork), "save_evidence_review", note_id=fork["evidence_notes"][0]["id"], decision="reject")
    fork = guarded(fork, "save_evidence_review", note_id=fork["evidence_notes"][1]["id"], decision="accept")
    assert [n["status"] for n in read(live)["evidence_notes"]] == ["accepted", "pending"]
    assert [n["status"] for n in read(fork)["evidence_notes"]] == ["rejected", "accepted"]
    assert [n["text"] for n in export(live)["evidence_notes"]] == ["First pending"]
    assert [n["text"] for n in export(fork)["evidence_notes"]] == ["Second pending"]
    assert lib.interview("read_checkpoint", pin_args(pinned)) == frozen
    assert read(source) == source
    assert len(list(home.iterdir())) == 3


def test_export_is_accepted_only_selective_raw_preserving_and_key_private_with_exact_legacy_handoff(
    home: Path, source: dict
) -> None:
    derived = derive(source)
    entry, unselected = raw_rows(derived, "checkpoint")
    view = guarded(derived, "save_evidence_note", **note_args(entry, text="Include only this row"))
    view = guarded(view, "save_evidence_review", note_id=view["evidence_notes"][-1]["id"], decision="accept")
    accepted = deepcopy(view["evidence_notes"][-1])
    view = guarded(view, "save_evidence_note", **note_args(unselected, text="Unreviewed exclusion"))
    view = guarded(view, "save_evidence_note", **note_args(unselected, text="Rejected exclusion"))
    view = guarded(view, "save_evidence_review", note_id=view["evidence_notes"][-1]["id"], decision="reject")
    before = storage(home)
    result = export(view)
    assert result == {
        "format": "interview-evidence/v1",
        "revision": view["revision"],
        "derivation": derived["derivation"],
        "evidence_notes": [accepted],
    }
    assert result["evidence_notes"][0]["evidence"] == [entry]
    assert result["evidence_notes"][0]["evidence"][0]["record"] == ROWS[0]
    assert "unmapped-row" not in json.dumps(result)
    assert unselected["id"] not in json.dumps(result)
    assert all(key not in json.dumps(result) for key in (source["domain_id"], view["domain_id"]))
    handoff = lib.interview("export_handoff", {"domain_id": view["domain_id"]})
    assert handoff == {
        "handoff_note": {
            "domain": TARGET,
            "intent": "",
            "scope_in": [],
            "scope_out": [],
            "focal_points": [],
            "principles": [],
            "stage2_notes": [],
            "relationships": [],
        },
        "recipe_path": "@knowledge-designer:recipes/domain-discovery.yaml",
        "output_dir": "discovery",
        "revision": view["revision"],
    }
    assert all(
        value not in json.dumps(handoff)
        for value in (source["domain_id"], view["domain_id"], entry["id"], "mapped-row", "Include only this row")
    )
    assert storage(home) == before
    assert read(view) == view


def test_invalid_note_review_derivation_and_schema_limits_have_no_effect(home: Path, source: dict) -> None:
    derived = derive(source)
    entry = raw_rows(derived, "checkpoint")[0]
    properties = lib.interview_schemas()["save_evidence_note"]["properties"]
    valid = note_args(entry)
    invalid = [
        {**valid, "kind": "fact"},
        {**valid, "text": ""},
        {**valid, "text": " "},
        {**valid, "text": "x" * (properties["text"]["maxLength"] + 1)},
        {**valid, "selection": []},
        {**valid, "selection": [entry["id"], entry["id"]]},
        {**valid, "selection": [entry["id"]] * (properties["selection"]["maxItems"] + 1)},
        {
            **valid,
            "required_inputs": [
                {**answer_args(entry)["required_inputs"][0], "name": f"Input {index}"}
                for index in range(properties["required_inputs"]["maxItems"] + 1)
            ],
        },
        {**valid, "status": "accepted"},
        {**valid, "evidence": [entry]},
        {**valid, "expected_revision": True},
        {**valid, "path": "not-a-storage-selector"},
    ]
    before = storage(home)
    for args in invalid:
        with pytest.raises(KnowledgeCreationError):
            guarded(derived, "save_evidence_note", **args)
        assert storage(home) == before
    for args in (
        {"note_id": "0" * 32, "decision": "accept"},
        {"note_id": "0" * 32, "decision": "approve"},
    ):
        with pytest.raises(KnowledgeCreationError):
            guarded(derived, "save_evidence_review", **args)
        assert storage(home) == before
    for args in (
        {"target_domain": ""},
        {"target_domain": " "},
        {
            "target_domain": "x"
            * (lib.interview_schemas()["derive_interview"]["properties"]["target_domain"]["maxLength"] + 1)
        },
        {"target_domain": TARGET, "domain_id": "0" * 32},
        {"target_domain": TARGET, "checkpoint_id": "0" * 32},
        {"target_domain": TARGET, "sample": ROWS},
    ):
        with pytest.raises(KnowledgeCreationError):
            guarded(source, "derive_interview", **{"checkpoint_id": source["checkpoints"][-1]["id"], **args})
        assert storage(home) == before
    assert read(derived) == derived
    assert read(source) == source
