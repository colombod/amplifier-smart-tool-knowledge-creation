"""Bounded notebook transfers shared by independent local stdio processes."""

import base64
from collections.abc import Generator
from contextlib import contextmanager
import hashlib
from importlib import import_module
import os
from pathlib import Path
import re
import secrets
import sys
import time
from typing import NamedTuple

from pydantic import Field

from knowledge_creation.capabilities.interview import inputs, store
from knowledge_creation.schemas import KnowledgeCreationError

CHUNK_BYTES = 72 * 1024
MAX_BYTES = 128 * 1024 * 1024
MAX_SLOTS = 8
MAX_STAGED_BYTES = 2 * MAX_BYTES
IDLE_SECONDS = 15 * 60
_CODEC = "knowledge_creation.capabilities.interview.notebook"
_NAME = re.compile(r"(open-[0-9a-f]{32}|export-[0-9a-f]{64})\.([1-9][0-9]{0,8})\.part")


class Export(inputs.Write):
    offset: int = Field(ge=0, lt=MAX_BYTES, multiple_of=CHUNK_BYTES)


class Begin(inputs.Input):
    total_bytes: int = Field(ge=1, le=MAX_BYTES)


class Handle(inputs.Input):
    transfer_id: inputs.ProposalID


class Chunk(Handle):
    offset: int = Field(ge=0, lt=MAX_BYTES)
    chunk: str = Field(min_length=4, max_length=CHUNK_BYTES // 3 * 4)


_OPERATIONS = {
    "export_notebook_chunk": Export,
    "open_notebook_begin": Begin,
    "open_notebook_chunk": Chunk,
    "open_notebook_finish": Handle,
    "open_notebook_cancel": Handle,
}


def schemas() -> dict[str, dict]:
    return {name: model.model_json_schema() for name, model in _OPERATIONS.items()}


class Slot(NamedTuple):
    path: Path
    total: int
    size: int


@contextmanager
def _staging() -> Generator[tuple[Path, dict[str, Slot]]]:
    root = store._home()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    store._private(root, directory=True)
    directory = root / ".notebook-transfers"
    directory.mkdir(mode=0o700, exist_ok=True)
    store._private(directory, directory=True)
    lock_path = directory / "lock"
    try:
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        store._private(lock_path, directory=False)
        fd = os.open(lock_path, os.O_RDWR | getattr(os, "O_NOFOLLOW", 0))
    # Never unlink the lock: two processes must not lock different inodes. Closing releases it even on process exit.
    with os.fdopen(fd, "r+b") as lock:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        cutoff = time.time() - IDLE_SECONDS
        slots: dict[str, Slot] = {}
        for path in directory.iterdir():
            if path == lock_path:
                continue
            store._private(path, directory=False)
            match = _NAME.fullmatch(path.name)
            if not match:
                raise KnowledgeCreationError("Unexpected staging file. Check the private transfer directory.")
            key, total = match[1], int(match[2])
            info = path.stat()
            if info.st_mtime <= cutoff or (key.startswith("export-") and info.st_size != total):
                path.unlink()
            elif not info.st_size <= total <= MAX_BYTES or key in slots:
                raise KnowledgeCreationError("Inconsistent staging files. Check the private transfer directory.")
            else:
                slots[key] = Slot(path, total, info.st_size)
        yield directory, slots


def _reserve(directory: Path, slots: dict[str, Slot], key: str, total: int, data: bytes = b"") -> Slot:
    if key in slots:
        raise KnowledgeCreationError("Transfer handle collision. Start a new open.")
    if len(slots) >= MAX_SLOTS or sum(slot.total for slot in slots.values()) + total > MAX_STAGED_BYTES:
        raise KnowledgeCreationError(
            "Private staging is full. Cancel an unfinished open or retry after transfers expire."
        )
    path = directory / f"{key}.{total}.part"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return Slot(path, total, len(data))


def _response(data: bytes, offset: int, total: int) -> dict:
    return {"chunk": base64.b64encode(data).decode("ascii"), "next_offset": offset + len(data), "total_bytes": total}


def _export(domain_id: str, expected_revision: int, offset: int) -> dict:
    key = "export-" + hashlib.sha256(f"{domain_id}:{expected_revision}".encode("ascii")).hexdigest()
    # Only offset zero starts a download. Always check the live revision through the codec, even on a cache hit.
    data = import_module(_CODEC).export_notebook(domain_id, expected_revision) if offset == 0 else None
    if data is not None and not 0 < len(data) <= MAX_BYTES:
        raise KnowledgeCreationError("Notebook file is empty or exceeds 128 MiB. Export a smaller notebook.")
    with _staging() as (directory, slots):
        slot = slots.get(key)
        if slot is None:
            if data is None:
                raise KnowledgeCreationError("Download expired or not started. Restart the download from offset zero.")
            if len(data) <= CHUNK_BYTES:
                return _response(data, 0, len(data))
            slot = _reserve(directory, slots, key, len(data), data)
        if offset >= slot.total:
            raise KnowledgeCreationError("Download offset is outside the notebook. Use the returned next offset.")
        # Same-revision readers have no private download handle; one reaching EOF must not invalidate the others.
        with slot.path.open("rb") as file:
            file.seek(offset)
            piece = file.read(CHUNK_BYTES)
        slot.path.touch()
        return _response(piece, offset, slot.total)


def _open(operation: str, args: dict) -> dict:
    with _staging() as (directory, slots):
        if operation == "open_notebook_begin":
            ident = secrets.token_hex(16)
            _reserve(directory, slots, "open-" + ident, args["total_bytes"])
            return {"transfer_id": ident}
        slot = slots.get("open-" + args["transfer_id"])
        if slot is None:
            raise KnowledgeCreationError("Open transfer is unknown, expired or already consumed. Start a new open.")
        if operation == "open_notebook_cancel":
            slot.path.unlink()
            return {"cancelled": True}
        if operation == "open_notebook_chunk":
            if args["offset"] != slot.size:
                raise KnowledgeCreationError("Wrong upload offset. Use the returned next offset.")
            try:
                piece = base64.b64decode(args["chunk"], validate=True)
            except ValueError:
                raise KnowledgeCreationError("Invalid chunk. Send standard base64 for the selected bytes.") from None
            end = slot.size + len(piece)
            if not piece or end > slot.total:
                raise KnowledgeCreationError("Chunk exceeds the declared file size. Check the selected file.")
            try:
                with slot.path.open("ab") as file:
                    file.write(piece)
            except BaseException:
                slot.path.unlink(missing_ok=True)
                raise
            return {"next_offset": end}
        try:
            if slot.size != slot.total:
                raise KnowledgeCreationError("Notebook upload is incomplete. Start a new open with the complete file.")
            data = slot.path.read_bytes()
        finally:
            slot.path.unlink()
    # Consume before decoding/creating. Even two simultaneous finishes can invoke the atomic codec only once.
    return import_module(_CODEC).open_notebook(data)


def call(operation: str, args: dict) -> dict:
    model = _OPERATIONS.get(operation)
    if model is None:
        raise KnowledgeCreationError("Unknown notebook transfer operation. Check the input schemas.")
    valid = inputs._validated(model, args, operation)
    try:
        if operation == "export_notebook_chunk":
            return _export(**valid)
        return _open(operation, valid)
    except OSError as exc:
        raise KnowledgeCreationError(
            "Notebook transfer storage unavailable. Check the private directory and free space."
        ) from exc
