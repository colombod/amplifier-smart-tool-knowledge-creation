"""Exercise the file behavior through public surfaces, not database fixtures."""

import base64
import json
from pathlib import Path

from click.testing import CliRunner
import pytest

from knowledge_creation import lib
from knowledge_creation.cli import app
from knowledge_creation.schemas import KnowledgeCreationError


def test_packaged_example_through_cli_twice(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    file = lib.skill_directory() / "capabilities/interview/examples/library-returns.sst-notebook.json"
    original = file.read_bytes()
    runner = CliRunner()
    copies = []
    for name in ("b", "c"):
        monkeypatch.setenv("KNOWLEDGE_CREATION_HOME", str(tmp_path / name))
        opened = runner.invoke(app, ["interview", "open_notebook", "--file", str(file)])
        assert opened.exit_code == 0, opened.output
        view = json.loads(opened.stdout)
        copies.append(view)
        key = {"domain_id": view["domain_id"]}
        assert len(view["checkpoints"]) == 2
        assert [n["status"] for n in view["evidence_notes"]] == ["accepted", "rejected", "pending"]
        assert [n["status"] for n in lib.interview("export_evidence", key)["evidence_notes"]] == ["accepted"]
        pin, other = view["checkpoints"]
        diff = lib.interview(
            "compare_checkpoint",
            {
                **key,
                "expected_revision": view["revision"],
                "checkpoint_id": pin["id"],
                "other_checkpoint_id": other["id"],
            },
        )
        assert diff["model_comparison"]["edges"]["changed"]
        dest = tmp_path / f"{name}.sst-notebook.json"
        args = ["interview", "export_notebook", "--file", str(dest)]
        result = runner.invoke(app, args, input=json.dumps(key))
        assert result.exit_code == 0, result.output
        assert "plaintext" in result.stderr
        assert json.loads(result.stdout)["bytes_written"] == len(original)
        assert dest.read_bytes() == original
        if name == "b":
            lib.interview(
                "save_answer",
                {**key, "expected_revision": view["revision"], "key": "domain", "value": "Private branch"},
            )
            assert lib.export_notebook(view["domain_id"]) != original
            assert runner.invoke(app, args, input=json.dumps(key)).exit_code != 0
            assert dest.read_bytes() == original
    assert copies[0]["domain_id"] != copies[1]["domain_id"]
    assert file.read_bytes() == original


def test_saved_loaded_model_does_not_rewrite_pin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KNOWLEDGE_CREATION_HOME", str(tmp_path / "private"))
    view = lib.interview("create_interview", {})
    key = {"domain_id": view["domain_id"]}
    view = lib.interview("save_checkpoint", {**key, "expected_revision": 0, "name": "No artifact"})
    args = {**key, "expected_revision": 1, "model": {"example": True}}
    updated = lib.interview("save_notebook_model", args)
    assert updated["revision"] == 2
    assert updated["carried_model"]["example"]
    assert lib.interview("read_interview", key)["carried_model"] == updated["carried_model"]
    assert lib.interview("read_checkpoint", {**key, "checkpoint_id": view["checkpoints"][0]["id"]})["model"] is None
    with pytest.raises(KnowledgeCreationError, match="conflict"):
        lib.interview("save_notebook_model", args)


def test_historical_catalog_survives_head_model_replacement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KNOWLEDGE_CREATION_HOME", str(tmp_path / "private"))
    file = lib.skill_directory() / "capabilities/interview/examples/library-returns.sst-notebook.json"
    old = lib.open_notebook(file.read_bytes())
    updated = lib.interview(
        "save_notebook_model",
        {"domain_id": old["domain_id"], "expected_revision": old["revision"], "model": {"example": True}},
    )
    encoded = lib.export_notebook(updated["domain_id"])
    copy = lib.open_notebook(encoded)
    assert copy["carried_model"]["example"]
    assert copy["checkpoints"] == old["checkpoints"]
    assert lib.export_notebook(copy["domain_id"]) == encoded


def test_large_real_notebook_fits_chunk_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KNOWLEDGE_CREATION_HOME", str(tmp_path / "source"))
    view = lib.interview("create_interview", {})
    key = {"domain_id": view["domain_id"]}
    # Long valid rows, including non-ASCII characters; mapped graphs repeat the citations in the saved pins.
    rows = [{"left": str(i) + "x" * 208, "right": str(i) + "z" * 208} for i in range(30)]
    rows[0]["left"] = "café"
    lib.interview("save_sample", {**key, "expected_revision": 0, "format": "json", "text": json.dumps(rows)})
    lib.interview(
        "save_mapping", {**key, "expected_revision": 1, "source": "left", "target": "right", "label": "observed"}
    )
    for i in range(16):
        view = lib.interview("save_checkpoint", {**key, "expected_revision": i + 2, "name": f"Version {i + 1}"})
    expected = lib.export_notebook(view["domain_id"])
    assert len(expected) > 2_000_000
    offset, parts = 0, []
    while offset < len(expected):
        out = lib.interview("export_notebook_chunk", {**key, "expected_revision": view["revision"], "offset": offset})
        raw = base64.b64decode(out["chunk"], validate=True)
        assert 0 < len(raw) <= 72 * 1024
        assert out["total_bytes"] == len(expected)
        parts.append(out["chunk"])
        assert out["next_offset"] == offset + len(raw)
        offset = out["next_offset"]
    assert b"".join(base64.b64decode(part) for part in parts) == expected
    monkeypatch.setenv("KNOWLEDGE_CREATION_HOME", str(tmp_path / "opened"))
    handle = lib.interview("open_notebook_begin", {"total_bytes": len(expected)})["transfer_id"]
    offset = 0
    for part in parts:
        args = {"transfer_id": handle, "offset": offset, "chunk": part}
        assert len(json.dumps(args)) < 128 * 1024
        offset = lib.interview("open_notebook_chunk", args)["next_offset"]
    new = lib.interview("open_notebook_finish", {"transfer_id": handle})
    assert offset == len(expected)
    assert new["checkpoints"] == view["checkpoints"]
    assert lib.export_notebook(new["domain_id"]) == expected
