"""One input contract for callers, protocol discovery and validation."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from knowledge_creation.schemas import KnowledgeCreationError

Short = Annotated[str, Field(max_length=256)]
Key = Literal[
    "domain", "intent", "scope_in", "scope_out", "focal_points", "principles", "stage2_notes", "relationships"
]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Existing(Input):
    domain_id: str = Field(pattern=r"^[0-9a-f]{32}$", min_length=32, max_length=32)


class Write(Existing):
    expected_revision: int = Field(ge=0, le=2**53 - 1)


class TypeHint(Input):
    entity: Short
    type_hint: Literal["temporal", "stable", "virtual", "ambiguous"]
    evidence: Short


class LinkHint(Input):
    from_: Short = Field(alias="from")
    to: Short
    hint: Literal["causes", "contains", "describes", "proximity"]


class Answer(Write):
    key: Key
    value: (
        Annotated[str, Field(max_length=1024)]
        | Annotated[list[Short], Field(max_length=16)]
        | Annotated[list[TypeHint], Field(max_length=16)]
        | Annotated[list[LinkHint], Field(max_length=16)]
    )


class Sample(Write):
    text: str = Field(min_length=1, max_length=16384)
    format: Literal["csv", "tsv", "json"]


class Mapping(Write):
    source: Short
    target: Short
    label: Short


OPERATIONS: dict[str, type[Input]] = {
    "create_interview": Input,
    "read_interview": Existing,
    "save_answer": Answer,
    "save_sample": Sample,
    "save_mapping": Mapping,
    "export_handoff": Existing,
}


def schemas() -> dict[str, dict[str, Any]]:
    return {name: model.model_json_schema() for name, model in OPERATIONS.items()}


def validate(operation: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(operation, str) or operation not in OPERATIONS:
        raise KnowledgeCreationError("Unknown interview operation. Use 'knowledge-creation interview --schemas'.")
    try:
        return OPERATIONS[operation].model_validate(arguments).model_dump(by_alias=True)
    except ValidationError as exc:
        # User input can contain sensitive values, even in field names. Do not echo the validation dump.
        fields = OPERATIONS[operation].model_fields
        error = exc.errors(include_input=False, include_url=False)[0]
        first = next(iter(error["loc"]), None)
        field = f" field '{first}'" if first in fields else " arguments"
        raise KnowledgeCreationError(f"Invalid{field} for {operation}. Check the operation's input schema.") from None
