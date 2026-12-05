import json
from pathlib import Path

import pytest

from knowledge_creation import lib
from knowledge_creation.schemas import KnowledgeCreationError


def preview(text: str) -> dict:
    return lib.interview("preview_ontology", {"text": text})


def test_published_bundle_shape_and_data_boundary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "absent"
    monkeypatch.setenv("KNOWLEDGE_CREATION_HOME", str(root))
    grounding = {
        "tier": "direct_evidence",
        "rationale": "The guide names the tray.",
        "sources": [{"ref": "guide:8", "quote": "<em>The tray</em> holds seeds."}],
    }
    node = {"name": "Tray", "id": "tray", "sst_type": "t", "grounding": grounding}
    artifact = {
        "unified_model": {"nodes": [node], "edges": []},
        "verified_dot": "never render this",
        "divergence_register": [{"d_nn_id": "D-01", "status": "deferred", "claim_diagnostic": "Which tray?"}],
    }
    result = preview(json.dumps(artifact))
    assert result["example"] is False
    assert result["nodes"][0]["grounding"] == grounding
    assert "Which tray?" in str(result["unresolved"])
    assert "never render this" not in str(result)
    assert not root.exists()


def test_yaml_preserves_labels_and_declared_uncertainty() -> None:
    result = preview("nodes:\n- {id: on, name: Off, sst_type: '?-t'}\n- {id: x, sst_type: '?'}\nedges: []")
    assert result["nodes"][0] == {"id": "on", "name": "Off", "sst_type": "t", "uncertain": True}
    assert result["nodes"][1]["sst_type"] == "?"


@pytest.mark.parametrize(
    "text",
    [
        "digraph G {a->b}",
        "<html>model</html>",
        "nodes: &items []\nedges: *items",
        "nodes: !!seq []\nedges: []",
        "nodes: []\nnodes: []\nedges: []",
        "nodes: []\nedges: []\n---\n{}",
        "nested: " + "[" * 40 + "]" * 40,
        "notes: " + "abc " * 17000,
        "nodes: [{id: a, sst_type: t}, {id: a, sst_type: t}]\nedges: []",
        "nodes: []\nedges: [{id: m, edge_type: ST1, from: a, to: a, semantic_label: leads}]",
        "nodes: [{id: a, sst_type: unsupported}]\nedges: []",
    ],
)
def test_decline_invalid_model(text: str) -> None:
    with pytest.raises(KnowledgeCreationError):
        preview(text)


@pytest.mark.parametrize(
    "args", [{}, {"example": 1}, {"example": False}, {"text": "{}", "example": True}, {"path": "x"}]
)
def test_explicit_inputs_only(args: dict) -> None:
    with pytest.raises(KnowledgeCreationError):
        lib.interview("preview_ontology", args)


def test_synthetic_reference_is_separate_and_typed() -> None:
    example = lib.interview("preview_ontology", {"example": True})
    assert example["example"] is True
    assert {n["sst_type"] for n in example["nodes"]} == {"e", "t", "c", "?"}
    assert {e["edge_type"] for e in example["edges"]} == {"ST0", "ST1", "ST2", "ST3"}
    assert any(e["direction"] == "reverse" for e in example["edges"])
    assert all("grounding" in e for e in example["edges"])
