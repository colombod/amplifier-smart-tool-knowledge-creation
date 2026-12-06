"""Exercise the transport independently of the notebook format or MCP adapter."""

import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from unittest.mock import patch

import pytest

from knowledge_creation.capabilities.interview import notebook_transfer as transfer
from knowledge_creation.schemas import KnowledgeCreationError

BEGIN, CHUNK = "open_notebook_begin", "open_notebook_chunk"
FINISH, CANCEL, EXPORT = "open_notebook_finish", "open_notebook_cancel", "export_notebook_chunk"
DOMAIN = "a" * 32
PAYLOAD = bytes(range(256)) * 601


class Codec:
    def __init__(self, revision: int):
        self.revision = revision

    def export_notebook(self, domain_id: str, expected_revision: int) -> bytes:
        if domain_id != DOMAIN or expected_revision != self.revision:
            raise KnowledgeCreationError("Revision conflict")
        return PAYLOAD

    def open_notebook(self, data: bytes) -> dict:
        if data != PAYLOAD:
            raise KnowledgeCreationError("Invalid notebook")
        return {"domain_id": secrets.token_hex(16), "revision": 2, "sha256": hashlib.sha256(data).hexdigest()}


def _fresh(operation: str, args: dict, revision: int = 2) -> dict:
    completed = subprocess.run(
        [sys.executable, __file__],
        input=json.dumps([operation, args, revision]),
        text=True,
        capture_output=True,
        timeout=20,
        check=True,
    )
    return json.loads(completed.stdout)


if __name__ == "__main__":
    op, arguments, rev = json.load(sys.stdin)
    with patch.object(transfer, "import_module", return_value=Codec(rev)):
        try:
            json.dump(transfer.call(op, arguments), sys.stdout)
        except KnowledgeCreationError as error:
            json.dump({"error": str(error)}, sys.stdout)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "notebooks"
    monkeypatch.setenv("KNOWLEDGE_CREATION_HOME", str(root))
    return root


def test_interleaved_downloads_and_opens_each_call_in_a_new_process(home: Path) -> None:
    source = {"domain_id": DOMAIN, "expected_revision": 2}
    first = _fresh(EXPORT, {**source, "offset": 0})
    assert first == _fresh(EXPORT, {**source, "offset": 0})
    assert first["total_bytes"] == len(PAYLOAD)
    assert first["next_offset"] == 72 * 1024
    assert "Revision conflict" in _fresh(EXPORT, {**source, "offset": 0}, revision=3)["error"]
    opens = [_fresh(BEGIN, {"total_bytes": len(PAYLOAD)}) for _ in range(2)]
    assert opens[0] != opens[1]
    offset, response = 0, first
    while True:
        end = response["next_offset"]
        assert base64.b64decode(response["chunk"]) == PAYLOAD[offset:end]
        for handle in opens:
            assert _fresh(CHUNK, {**handle, "chunk": response["chunk"], "offset": offset}) == {"next_offset": end}
        if end == len(PAYLOAD):
            break
        offset = end
        # A later edit cannot mix snapshots. Offset reads never call the now-stale codec.
        response = _fresh(EXPORT, {**source, "offset": offset}, revision=3)
    assert _fresh(EXPORT, {**source, "offset": offset}, revision=3) == response
    with ThreadPoolExecutor(2) as workers:
        first_race = list(workers.map(lambda _: _fresh(FINISH, opens[0]), range(2)))
    assert sum("error" in result for result in first_race) == 1
    view = next(result for result in first_race if "domain_id" in result)
    other = _fresh(FINISH, opens[1])
    assert view["sha256"] == other["sha256"] == hashlib.sha256(PAYLOAD).hexdigest()
    assert view["domain_id"] != other["domain_id"]
    assert not list(home.rglob("open-*.part"))


def test_schemas_are_strict_bounded_and_have_no_storage_effect(home: Path) -> None:
    names = {
        BEGIN: {"total_bytes"},
        CHUNK: {"transfer_id", "offset", "chunk"},
        EXPORT: {"domain_id", "expected_revision", "offset"},
    }
    schemas = transfer.schemas()
    for name, fields in (names | {FINISH: {"transfer_id"}, CANCEL: {"transfer_id"}}).items():
        schema = schemas[name]
        assert set(schema["required"]) == fields
        assert schema["additionalProperties"] is False
    assert set(schemas) == {*names, FINISH, CANCEL}
    for op, args in [
        (BEGIN, {"total_bytes": 128 * 1024**2 + 1}),
        (BEGIN, {"total_bytes": 0}),
        (BEGIN, {"total_bytes": True}),
        (BEGIN, {"total_bytes": 1, "path": "other"}),
        (CHUNK, {"transfer_id": DOMAIN, "chunk": "AAAA" * (24 * 1024 + 1), "offset": 0}),
        (EXPORT, {"domain_id": DOMAIN, "offset": 1, "expected_revision": 0}),
        (FINISH, {"transfer_id": "../other"}),
    ]:
        with pytest.raises(KnowledgeCreationError, match="Invalid"):
            transfer.call(op, args)
    assert not home.exists()


def test_bad_chunks_do_not_advance_and_failed_finish_is_consumed(home: Path) -> None:
    handle = transfer.call(BEGIN, {"total_bytes": 2})
    for text, offset in [("!!!!", 0), ("test", 0), ("eA==", 1), ("", 0), ("\u00e9" * 4, 0)]:
        with pytest.raises(KnowledgeCreationError):
            transfer.call(CHUNK, {**handle, "chunk": text, "offset": offset})
    assert transfer.call(CHUNK, {**handle, "chunk": "eA==", "offset": 0}) == {"next_offset": 1}
    with pytest.raises(KnowledgeCreationError, match="offset"):
        transfer.call(CHUNK, {**handle, "chunk": "eA==", "offset": 0})
    with pytest.raises(KnowledgeCreationError, match="incomplete"):
        transfer.call(FINISH, handle)
    with pytest.raises(KnowledgeCreationError, match="consumed"):
        transfer.call(FINISH, handle)
    handle = transfer.call(BEGIN, {"total_bytes": 1})
    transfer.call(CHUNK, {**handle, "chunk": "eA==", "offset": 0})
    with (
        patch.object(transfer, "import_module", return_value=Codec(2)),
        pytest.raises(KnowledgeCreationError, match="Invalid notebook"),
    ):
        transfer.call(FINISH, handle)
    assert not list(home.rglob("*.part"))


def test_capacity_reserves_declared_bytes_and_expires_private_slots(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(transfer, "MAX_SLOTS", 2)
    monkeypatch.setattr(transfer, "MAX_STAGED_BYTES", 10)
    first = transfer.call(BEGIN, {"total_bytes": 8})
    with pytest.raises(KnowledgeCreationError, match="full"):
        transfer.call(BEGIN, {"total_bytes": 3})
    second = transfer.call(BEGIN, {"total_bytes": 1})
    with pytest.raises(KnowledgeCreationError, match="full"):
        transfer.call(BEGIN, {"total_bytes": 1})
    transfer.call(CHUNK, {**first, "chunk": "eA==", "offset": 0})
    if os.name != "nt":
        assert all(path.stat().st_mode & 0o077 == 0 for path in [home, *home.rglob("*")])
    part = next(home.rglob(f"*{first['transfer_id']}*.part"))
    os.utime(part, (1, 1))
    with pytest.raises(KnowledgeCreationError, match="expired"):
        transfer.call(FINISH, first)
    assert not part.exists()
    replacement = transfer.call(BEGIN, {"total_bytes": 8})
    for handle in (second, replacement):
        assert transfer.call(CANCEL, handle) == {"cancelled": True}
        with pytest.raises(KnowledgeCreationError, match="unknown"):
            transfer.call(CANCEL, handle)
    assert not list(home.rglob("*.part"))


def test_handle_collision_does_not_truncate_existing_upload(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transfer.secrets, "token_hex", lambda _: DOMAIN)
    handle = transfer.call(BEGIN, {"total_bytes": 6})
    transfer.call(CHUNK, {**handle, "offset": 0, "chunk": "YWJj"})
    with pytest.raises(KnowledgeCreationError, match="collision"):
        transfer.call(BEGIN, {"total_bytes": 5})
    assert transfer.call(CHUNK, {**handle, "offset": 3, "chunk": "ZGVm"}) == {"next_offset": 6}
    assert next(home.rglob("*.part")).read_bytes() == b"abcdef"
    transfer.call(CANCEL, handle)


def test_expired_snapshot_requires_restart_and_cannot_be_opened_as_upload(home: Path) -> None:
    source = {"domain_id": DOMAIN, "expected_revision": 2}
    with patch.object(transfer, "import_module", return_value=Codec(2)):
        transfer.call(EXPORT, {**source, "offset": 0})
    with pytest.raises(KnowledgeCreationError, match="offset"):
        transfer.call(EXPORT, {**source, "offset": 3 * transfer.CHUNK_BYTES})
    with pytest.raises(KnowledgeCreationError, match="unknown"):
        transfer.call(FINISH, {"transfer_id": DOMAIN})
    snapshot = next(home.rglob("export-*.part"))
    os.utime(snapshot, (1, 1))
    with pytest.raises(KnowledgeCreationError, match="expired"):
        transfer.call(EXPORT, {**source, "offset": transfer.CHUNK_BYTES})
    assert not snapshot.exists()


def test_configured_stores_do_not_share_handles(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    handle = transfer.call(BEGIN, {"total_bytes": 1})
    with monkeypatch.context() as changed:
        changed.setenv("KNOWLEDGE_CREATION_HOME", str(home / "other"))
        with pytest.raises(KnowledgeCreationError, match="unknown"):
            transfer.call(CANCEL, handle)
    assert transfer.call(CANCEL, handle) == {"cancelled": True}
