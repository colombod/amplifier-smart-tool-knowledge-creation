"""Validate a supplied source graph without translating its vocabulary into target or SST types."""

import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from knowledge_creation.schemas import KnowledgeCreationError

LIMIT = 65536
Name = Annotated[str, StringConstraints(min_length=1, max_length=256, pattern=r"\S")]
Scalar = (
    Annotated[str, Field(max_length=1024)]
    | bool
    | Annotated[int, Field(ge=-(2**53 - 1), le=2**53 - 1)]
    | Annotated[float, Field(allow_inf_nan=False, ge=-(2**53 - 1), le=2**53 - 1)]
    | None
)


class _Data(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class _Record(_Data):
    id: Name
    fields: dict[Name, Scalar] = Field(default_factory=dict, max_length=32)


class _Witness(_Record):
    label: Name


class _Grounded(_Record):
    witness_ids: list[Name] = Field(default_factory=list, max_length=32)


class _Node(_Grounded):
    name: Name
    type: Name


class _Edge(_Grounded):
    from_: Name = Field(alias="from")
    to: Name
    relation: Name


class _Dialect(_Data):
    format: Literal["source-dialect/v1"]
    name: Name
    version: Name
    node_types: list[Name] = Field(max_length=120)
    relationship_types: list[Name] = Field(max_length=240)
    witnesses: list[_Witness] = Field(default_factory=list, max_length=120)
    nodes: list[_Node] = Field(max_length=120)
    edges: list[_Edge] = Field(max_length=240)


def _unique(values: list[str], description: str) -> set[str]:
    result = set(values)
    if len(values) != len(result):
        raise KnowledgeCreationError(f"Use distinct {description} in the supplied dialect.")
    return result


def _mapping(pairs: list[tuple[str, object]]) -> dict:
    _unique([key for key, _ in pairs], "JSON keys")
    return dict(pairs)


def preview(text: str) -> dict:
    """Return bounded, validated JSON records, including the vocabulary even when a type has no instances."""
    try:
        if len(text.encode("utf-8")) > LIMIT:
            raise KnowledgeCreationError("Supply at most 64 KiB of UTF-8 source dialect JSON.")
        data = _Dialect.model_validate(json.loads(text, object_pairs_hook=_mapping))
    except (ValueError, UnicodeError, RecursionError, ValidationError):
        raise KnowledgeCreationError(
            "Supply a source-dialect/v1 JSON object with name, version, node_types, relationship_types, nodes and edges; use short IDs and flat scalar fields."
        ) from None
    types = _unique(data.node_types, "node types")
    relations = _unique(data.relationship_types, "relationship types")
    _unique([r.id for r in [*data.witnesses, *data.nodes, *data.edges]], "witness, node and edge IDs")
    nodes, witnesses = {n.id for n in data.nodes}, {w.id for w in data.witnesses}
    if any(n.type not in types for n in data.nodes) or any(e.relation not in relations for e in data.edges):
        raise KnowledgeCreationError("Declare each instance type in node_types or relationship_types.")
    if any(e.from_ not in nodes or e.to not in nodes for e in data.edges):
        raise KnowledgeCreationError("Every source relationship must reference two supplied node IDs.")
    for item in [*data.nodes, *data.edges]:
        if not _unique(item.witness_ids, "witness IDs per record") <= witnesses:
            raise KnowledgeCreationError("Every witness ID must identify a raw witness in this source dialect.")
    return {**data.model_dump(by_alias=True), "example": False, "unresolved": []}
