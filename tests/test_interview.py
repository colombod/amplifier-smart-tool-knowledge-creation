from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

import pytest

from knowledge_creation import lib
from knowledge_creation.schemas import KnowledgeCreationError


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "private"
    monkeypatch.setenv("KNOWLEDGE_CREATION_HOME", str(root))
    return root


def test_create_edit_resume_and_export(home: Path) -> None:
    view = lib.interview("create_interview", {})
    domain = {"domain_id": view["domain_id"]}
    assert view["revision"] == 0
    assert view["question"]["key"] == "domain"
    assert view["graph"] == {"nodes": [], "edges": []}
    first = lib.interview("save_answer", {**domain, "expected_revision": 0, "key": "domain", "value": "Seed exchange"})
    assert first["revision"] == 1
    assert first["diff"]["added"]
    second = lib.interview("save_answer", {**domain, "expected_revision": 1, "key": "domain", "value": "Seed library"})
    assert lib.interview("read_interview", domain) == second
    note = lib.interview("export_handoff", domain)
    assert note["handoff_note"] == {
        "domain": "Seed library",
        "intent": "",
        "scope_in": [],
        "scope_out": [],
        "focal_points": [],
        "principles": [],
        "stage2_notes": [],
        "relationships": [],
    }
    assert note["recipe_path"] == "@knowledge-designer:recipes/domain-discovery.yaml"
    assert "sample" not in note["handoff_note"]
    with pytest.raises(KnowledgeCreationError, match="revision"):
        lib.interview("save_answer", {**domain, "key": "intent", "value": "stale", "expected_revision": 0})
    with pytest.raises(KnowledgeCreationError):
        lib.interview("save_answer", {**domain, "key": "intent", "value": "secret" * 200, "expected_revision": 2})
    assert lib.interview("read_interview", domain) == second


def test_isolation_validation_and_atomic_writers(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    domain = {"domain_id": lib.interview("create_interview", {})["domain_id"]}
    other = {"domain_id": lib.interview("create_interview", {})["domain_id"]}

    def write(label: str) -> str:
        try:
            lib.interview("save_answer", {**domain, "key": "domain", "value": label, "expected_revision": 0})
            return "saved"
        except KnowledgeCreationError as exc:
            return "conflict" if "revision" in str(exc) else str(exc)

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(write, ("Blue", "Green"))) == ["conflict", "saved"]
    assert lib.interview("read_interview", other)["answers"] == {}
    assert lib.interview("read_interview", domain)["revision"] == 1
    for args in ({"domain_id": "../outside"}, {**domain, "path": "anywhere"}, {"domain_id": "0" * 32}):
        with pytest.raises(KnowledgeCreationError):
            lib.interview("read_interview", args)
    monkeypatch.setenv("KNOWLEDGE_CREATION_HOME", str(home / "another"))
    with pytest.raises(KnowledgeCreationError, match="not found"):
        lib.interview("read_interview", domain)


def test_saved_sample_projection_is_replaced_atomically(home: Path) -> None:
    domain = {"domain_id": lib.interview("create_interview", {})["domain_id"]}

    def save_sample(text: str, rev: int) -> dict:
        return lib.interview("save_sample", {**domain, "expected_revision": rev, "text": text, "format": "json"})

    save_sample(json.dumps([{"tray": "A", "slot": "1"}]), 0)
    mapped = lib.interview(
        "save_mapping", {**domain, "expected_revision": 1, "source": "tray", "target": "slot", "label": "occupies"}
    )
    assert mapped["graph"]["edges"][0]["sources"]
    with pytest.raises(KnowledgeCreationError):
        save_sample("[bad json", 2)
    assert lib.interview("read_interview", domain) == mapped
    after = save_sample('[{"box":"B", "site":"W"}]', 2)
    assert after["mapping"] is None
    assert not after["graph"]["edges"]
    assert after["diff"]["removed"]


def test_oversize_projection_rolls_back_before_commit(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from knowledge_creation.capabilities.interview import store

    initial = lib.interview("create_interview", {})
    domain = {"domain_id": initial["domain_id"]}
    monkeypatch.setattr(store, "VIEW_BUDGET", 600)
    with pytest.raises(KnowledgeCreationError, match="smaller"):
        lib.interview("save_answer", {**domain, "expected_revision": 0, "key": "domain", "value": "T" * 128})
    assert lib.interview("read_interview", domain) == initial


def test_schema_discovery_has_no_state_side_effects(home: Path) -> None:
    schemas = lib.interview_schemas()
    assert schemas["save_answer"]["additionalProperties"] is False
    assert set(schemas["save_answer"]["required"]) == {"domain_id", "expected_revision", "key", "value"}
    assert not home.exists()
