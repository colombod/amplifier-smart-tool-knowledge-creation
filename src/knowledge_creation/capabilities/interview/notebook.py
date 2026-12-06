"""Portable v1 JSON is saved notebook data, never an access key or a database image."""

from decimal import Decimal, InvalidOperation
import json
import math
import re
import secrets
import sqlite3
from typing import Any

from knowledge_creation.capabilities.interview import inputs, store
from knowledge_creation.schemas import KnowledgeCreationError

FORMAT = "sst-notebook/v1"
MAX_NOTEBOOK_BYTES = 128 * 1024 * 1024
_MARK = re.compile(r'[][{}",]')
_SURROGATE = re.compile(r"[\ud800-\udfff]")
_DECODER = json.JSONDecoder()
_INVALID = "Invalid notebook file. Open a complete UTF-8 SST notebook JSON export."
_STORAGE = "Notebook storage unavailable. Check the private directory, free space and file integrity."


def _check_structure(text: str) -> None:
    # Bound the decoder's allocations *before* building a tree. These ceilings leave room
    # for all 16 pins (8 MiB total) and the head; pretty-print whitespace costs no nodes.
    widths: list[int] = []
    pos = containers = commas = 0
    while token := _MARK.search(text, pos):
        mark, pos = token[0], token.end()
        if mark == '"':
            value, pos = _DECODER.raw_decode(text, token.start())
            if len(value) > 1024 * 1024 or _SURROGATE.search(value):
                raise KnowledgeCreationError(_INVALID)
        elif mark in "[{":
            widths.append(0)
            containers += 1
            if len(widths) > 64 or containers > 1_000_000:
                raise KnowledgeCreationError("Notebook structure exceeds the nesting or record limit.")
        elif mark in "]}":
            if not widths:
                raise KnowledgeCreationError(_INVALID)
            widths.pop()
        elif widths:
            widths[-1] += 1
            commas += 1
            if widths[-1] >= 16_384 or commas > 6_000_000:
                raise KnowledgeCreationError("Notebook collection exceeds the record limit.")


def _unique(pairs: list[tuple[str, Any]]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise KnowledgeCreationError("Duplicate notebook JSON field. Use a complete, unambiguous export.")
    return obj


def _finite(literal: str) -> float:
    if len(literal) > 256:
        raise KnowledgeCreationError("Quote long or high-precision numbers in their source data.")
    number = float(literal)
    if not math.isfinite(number):
        raise KnowledgeCreationError("Use only finite JSON numbers in the notebook.")
    try:
        if Decimal(literal) != Decimal(str(number)):
            raise KnowledgeCreationError("Quote high-precision numbers in their source data.")
    except InvalidOperation:
        raise KnowledgeCreationError(_INVALID) from None
    return number


def _decode(data: bytes) -> dict:
    if not isinstance(data, bytes):
        raise KnowledgeCreationError(_INVALID)
    if len(data) > MAX_NOTEBOOK_BYTES:
        raise KnowledgeCreationError("Notebook exceeds the portable file size limit.")
    try:
        text = data.decode("utf-8")
        _check_structure(text)
        obj = json.loads(text, object_pairs_hook=_unique, parse_float=_finite, parse_constant=_finite)
    except (ValueError, RecursionError):
        raise KnowledgeCreationError(_INVALID) from None
    if not isinstance(obj, dict) or "format" not in obj:
        raise KnowledgeCreationError(_INVALID)
    if obj["format"] != FORMAT:
        raise KnowledgeCreationError(f"Unsupported notebook format. Use a {FORMAT} export or update the tool.")
    if set(obj) != {"format", "head", "pins"} or not isinstance(obj["pins"], list):
        raise KnowledgeCreationError(_INVALID)
    if not isinstance(obj["head"], dict) or set(obj["head"]) != {"snapshot", "model"}:
        raise KnowledgeCreationError(_INVALID)
    if any(not isinstance(p, dict) or set(p) != {"checkpoint", "snapshot", "model"} for p in obj["pins"]):
        raise KnowledgeCreationError(_INVALID)
    return obj


def export_notebook(domain_id: str, expected_revision: int | None = None) -> bytes:
    """Read the head and every complete pin from one (optionally revision-guarded) transaction."""
    args: dict[str, Any] = {"domain_id": domain_id}
    if expected_revision is not None:
        args["expected_revision"] = expected_revision
    args = inputs._validated(inputs.Existing if expected_revision is None else inputs.Write, args, "export_notebook")
    try:
        document = {"format": FORMAT, **store._execute("export_notebook", args)}
        data = (json.dumps(document, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2) + "\n").encode()
    except (OSError, sqlite3.Error, ValueError, RecursionError, KeyError, TypeError):
        raise KnowledgeCreationError(_STORAGE) from None
    if len(data) > MAX_NOTEBOOK_BYTES:
        raise KnowledgeCreationError("Notebook exceeds the portable file size limit.")
    return data


def open_notebook(data: bytes) -> dict:
    """Validate without writing, then publish a new private, independently editable copy."""
    document = _decode(data)
    from knowledge_creation.capabilities.interview.portable_validation import validate

    validate(document)
    state, model = document["head"]["snapshot"], document["head"]["model"]
    pins = document["pins"]
    ident = secrets.token_hex(16)
    view = store._bounded(store._view(ident, state, [p["checkpoint"] for p in pins], model))
    try:
        root = store._home()
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        store._private(root, directory=True)
        store._new_database(root / f"{ident}.sqlite3", state, pins, model)
    except (OSError, sqlite3.Error):
        raise KnowledgeCreationError(_STORAGE) from None
    return view
