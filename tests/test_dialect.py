"""Exercise non-SST dialects at the public library boundary. Source types are never inferred."""

from copy import deepcopy
import json

import pytest

from knowledge_creation import lib
from knowledge_creation.capabilities.interview import criterion
from knowledge_creation.schemas import KnowledgeCreationError

SOURCE: dict = {
    "format": "source-dialect/v1",
    "name": "Library circulation",
    "version": "2025-01",
    "node_types": ["Loan", "Return", "Reservation"],
    "relationship_types": ["CLOSED_BY"],
    "witnesses": [{"id": "log9", "label": "Register 9", "fields": {"time": 9, "condition": "good"}}],
    "nodes": [
        {"id": "l1", "name": "Loan 1", "type": "Loan", "fields": {"copy": "0021"}},
        {"id": "r2", "name": "Return 2", "type": "Return", "witness_ids": ["log9"]},
    ],
    "edges": [{"id": "closure", "from": "l1", "to": "r2", "relation": "CLOSED_BY", "witness_ids": ["log9"]}],
}


def test_pin_inspect_compare_and_fork_native_dialect(monkeypatch, tmp_path):
    monkeypatch.setenv("KNOWLEDGE_CREATION_HOME", str(tmp_path / "private"))
    source = lib.interview("create_interview", {})
    ident = {"domain_id": source["domain_id"]}
    model = {"dialect_text": json.dumps(SOURCE)}
    saved = lib.interview("save_checkpoint", {**ident, "expected_revision": 0, "name": "Ledger 1", "model": model})
    at_pin = {**ident, "checkpoint_id": saved["checkpoints"][0]["id"]}
    pinned = lib.interview("read_checkpoint", at_pin)
    assert pinned["model"]["relationship_types"] == ["CLOSED_BY"]
    assert pinned["model"]["node_types"][-1] == "Reservation"  # vocabulary without an instance
    assert pinned["model"]["nodes"][0]["fields"]["copy"] == "0021"
    edge = pinned["model"]["edges"][0]
    assert (edge["from"], edge["relation"], edge["to"], edge["witness_ids"]) == ("l1", "CLOSED_BY", "r2", ["log9"])
    assert "edge_type" not in edge
    modified = deepcopy(SOURCE)
    modified["witnesses"][0]["fields"]["condition"] = "damaged"
    compare = {**at_pin, "expected_revision": 1}
    changed = lib.interview("compare_checkpoint", {**compare, "model": {"dialect_text": json.dumps(modified)}})
    assert changed["model_comparison"]["witnesses"]["changed"][0]["id"] == "log9"
    other = lib.interview("compare_checkpoint", {**compare, "model": {"example": True}})
    assert other["model_comparison"]["status"] == "not_comparable"
    fork = lib.interview("fork_checkpoint", compare)
    assert fork["carried_model"] == pinned["model"]


@pytest.mark.parametrize(
    ("item", "field", "value"),
    [
        ("edges", "to", "absent"),
        ("nodes", "type", "absent"),
        ("edges", "relation", "absent"),
        ("edges", "witness_ids", ["absent"]),
        ("nodes", "id", "log9"),
        ("nodes", "fields", {"bad": {"nested": "value"}}),
        ("witnesses", "fields", {"n": 10**30}),
    ],
)
def test_bad_dialect_never_pins(monkeypatch, tmp_path, item, field, value):
    monkeypatch.setenv("KNOWLEDGE_CREATION_HOME", str(tmp_path / "private"))
    ident = {"domain_id": lib.interview("create_interview", {})["domain_id"]}
    bad = deepcopy(SOURCE)
    bad[item][0][field] = value
    with pytest.raises(KnowledgeCreationError):
        lib.interview(
            "save_checkpoint",
            {**ident, "expected_revision": 0, "name": "Invalid", "model": {"dialect_text": json.dumps(bad)}},
        )
    view = lib.interview("read_interview", ident)
    assert view["revision"] == 0
    assert not view["checkpoints"]


@pytest.mark.parametrize(
    ("field", "expected", "result"),
    [
        ("code", 0, "matched"),
        ("code", False, "mismatched"),
        ("code", "0", "mismatched"),
        ("outcome", None, "matched"),
        ("missing", None, "unavailable"),
        ("message", "ok", "mismatched"),
    ],
)
def test_explicit_local_criterion_compares_values_not_truthiness(field, expected, result):
    row = {
        "layer": "source-dialect",
        "kind": "raw",
        "record": {"fields": {"code": 0, "outcome": None, "message": "returned error"}},
    }
    request = {"match": {"evidence_id": "r", "field": field, "equals": expected}}
    assert criterion.evaluate(request, {"r": row}) == result
    assert criterion.evaluate(request, {"other": row}) == "unavailable"


def test_sample_has_no_reserved_field_names():
    row = {"kind": "raw", "layer": "sample", "record": {"fields": "A", "temperature": 0}}
    for name, value in row["record"].items():
        assert (
            criterion.evaluate({"match": {"evidence_id": "r", "field": name, "equals": value}}, {"r": row}) == "matched"
        )
