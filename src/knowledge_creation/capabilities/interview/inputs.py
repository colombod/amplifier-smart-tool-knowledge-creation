"""One input contract for callers, protocol discovery and validation."""

import re
from typing import Annotated, Any, Literal, Self
import unicodedata

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

from knowledge_creation.capabilities.interview import ontology_preview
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


AnswerValue = (
    Annotated[str, Field(max_length=1024)]
    | Annotated[list[Short], Field(max_length=16)]
    | Annotated[list[TypeHint], Field(max_length=16)]
    | Annotated[list[LinkHint], Field(max_length=16)]
)


class Answer(Write):
    key: Key
    value: AnswerValue


class Sample(Write):
    text: str = Field(min_length=1, max_length=16384)
    format: Literal["csv", "tsv", "json"]


class Mapping(Write):
    source: Short
    target: Short
    label: Short


def _nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("Use nonblank text.")
    return value


Locator = Annotated[str, Field(min_length=1, max_length=512), AfterValidator(_nonblank)]
Excerpt = Annotated[str, Field(min_length=1, max_length=480), AfterValidator(_nonblank)]
Gap = Annotated[str, Field(min_length=1, max_length=240), AfterValidator(_nonblank)]
ProposalID = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$", min_length=32, max_length=32)]
_LINK = re.compile(r"(?i)\[[^\]\n]*\]\(\S+\)|<?(?:[a-z][a-z0-9+.-]*://|www\.|(?:[a-z0-9-]+\.)+[a-z]{2,}/)\S+")


def links_only(text: str) -> bool:
    """A link can locate a source, but cannot itself serve as quoted evidence."""
    return bool(_LINK.search(text)) and not _LINK.sub("", text).strip(" \r\n\t,;.")


class Citation(Input):
    kind: Literal["repo", "file", "research"]
    locator: Locator
    excerpt: Excerpt

    @model_validator(mode="after")
    def check_excerpt(self) -> Self:
        if links_only(self.excerpt) or self.excerpt.strip() == self.locator.strip():
            raise ValueError("Include a source excerpt, not just its locator.")
        return self


class Proposal(Input):
    key: Key
    value: AnswerValue
    citations: list[Citation] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def check_answer(self) -> Self:
        from knowledge_creation.capabilities.interview.dialogue import validated_answer

        if not validated_answer(self.key, self.model_dump(by_alias=True)["value"]):
            raise ValueError("Provide a nonempty proposal, or record a gap.")
        return self


class Seed(Input):
    proposals: list[Proposal] = Field(max_length=8)
    gaps: list[Gap] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def check_seed(self) -> Self:
        if not self.gaps and not self.proposals:
            raise ValueError("Supply at least one proposal or gap.")
        return self


class Launch(Input):
    seed: Seed | None = None

    @field_validator("seed", mode="before")
    @classmethod
    def present_seed(cls, value: object) -> object:
        if value is None:
            raise ValueError("Omit seed to launch a blank review.")
        return value


class SaveSeed(Write):
    seed: Seed


class Decision(Write):
    proposal_id: ProposalID
    decision: Literal["accept", "reject"]
    value: AnswerValue | None = None

    @model_validator(mode="after")
    def check_value(self) -> Self:
        if "value" in self.model_fields_set and (self.value is None or self.decision == "reject"):
            raise ValueError("Only acceptance may include an edited answer.")
        return self


class Inspect(Existing):
    kind: Literal["repo", "file"]
    locator: Locator
    focus: str = Field(default="", max_length=480)
    text: str = Field(default="", max_length=16 * 1024)

    @model_validator(mode="after")
    def check_text(self) -> Self:
        if self.kind == "repo" and "text" in self.model_fields_set:
            raise ValueError("Repository inspection reads its source; do not supply text.")
        if self.kind == "file" and (not self.text.strip() or len(self.text.encode("utf-8")) > 16 * 1024):
            raise ValueError("Supply up to 16 KiB of selected text.")
        return self


class Reason(Write):
    proposal_ids: list[ProposalID] = Field(min_length=1, max_length=3)
    focus: str = Field(default="", max_length=240)
    consent: Literal[True]

    @field_validator("consent", mode="before")
    @classmethod
    def explicit_consent(cls, value: object) -> object:
        if value is not True:
            raise ValueError("Explicit boolean consent is required.")
        return value

    @field_validator("proposal_ids")
    @classmethod
    def unique_ids(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("Select distinct proposals.")
        return value


def _true(value: object) -> object:
    if value is not True:
        raise ValueError("Supply the boolean true.")
    return value


TrueFlag = Annotated[Literal[True], BeforeValidator(_true)]


class ModelText(Input):
    text: str = Field(min_length=1, max_length=ontology_preview.LIMIT)


class DialectText(Input):
    dialect_text: str = Field(min_length=1, max_length=ontology_preview.LIMIT)


class ExampleModel(Input):
    example: TrueFlag


class CarriedModel(Input):
    carried: TrueFlag


def _not_null(value: object) -> object:
    if value is None:
        raise ValueError("Omit an optional field rather than supplying null.")
    return value


ModelSelection = Annotated[
    ModelText | DialectText | ExampleModel | CarriedModel | SkipJsonSchema[None], BeforeValidator(_not_null)
]


class SaveNotebookModel(Write):
    model: ModelText | DialectText | ExampleModel


class SaveCheckpoint(Write):
    name: str = Field(min_length=1, max_length=80)
    model: ModelSelection = None

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        name = unicodedata.normalize("NFC", value.strip())
        if not name or len(name) > 80 or any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in value):
            raise ValueError("Use a short nonblank name without control characters.")
        return name


class ReadCheckpoint(Existing):
    checkpoint_id: ProposalID


class AtCheckpoint(Write, ReadCheckpoint):
    pass


class CompareCheckpoint(AtCheckpoint):
    """Compare to another pin, or to the guarded live revision with only its explicitly selected model."""

    model_config = ConfigDict(json_schema_extra={"not": {"required": ["other_checkpoint_id", "model"]}})
    other_checkpoint_id: Annotated[ProposalID | SkipJsonSchema[None], BeforeValidator(_not_null)] = None
    model: ModelSelection = None

    @model_validator(mode="after")
    def check_target(self) -> Self:
        if self.other_checkpoint_id is not None:
            if self.model is not None:
                raise KnowledgeCreationError(
                    "Select either another checkpoint or a model for the current revision, not both."
                )
            if self.other_checkpoint_id == self.checkpoint_id:
                raise KnowledgeCreationError(
                    "Select a different target checkpoint, or omit it to compare with the current revision."
                )
        return self


class ReflectCheckpoint(ReadCheckpoint):
    item_id: Annotated[Short | SkipJsonSchema[None], BeforeValidator(_not_null)] = None


class Derive(AtCheckpoint):
    target_domain: Annotated[str, Field(min_length=1, max_length=128), AfterValidator(_nonblank)]


NoteText = Annotated[str, Field(min_length=1, max_length=2048), AfterValidator(_nonblank)]
InputName = Annotated[str, Field(min_length=1, max_length=256), AfterValidator(_nonblank)]


class EvidenceMatch(Input):
    evidence_id: ProposalID
    field: InputName
    equals: (
        Short
        | bool
        | Annotated[int, Field(ge=-(2**53 - 1), le=2**53 - 1)]
        | Annotated[float, Field(allow_inf_nan=False)]
        | None
    )

    @field_validator("equals", mode="before")
    @classmethod
    def exact_integer(cls, value: object) -> object:
        if type(value) is int and abs(value) > 2**53 - 1:
            raise ValueError("Quote large integer identifiers to preserve their exact value.")
        return value


class RequiredEvidence(Input):
    name: InputName
    status: Literal["witnessed", "missing", "ambiguous", "contradicted"]
    evidence_ids: list[ProposalID] = Field(max_length=12)
    detail: Annotated[str, Field(min_length=1, max_length=512), AfterValidator(_nonblank)]
    match: Annotated[EvidenceMatch | SkipJsonSchema[None], BeforeValidator(_not_null)] = None

    @model_validator(mode="after")
    def check_ids(self) -> Self:
        ids = set(self.evidence_ids)
        if len(ids) != len(self.evidence_ids) or (self.status == "witnessed" and not ids):
            raise ValueError("Cite distinct selected records for each witnessed input.")
        if self.match and self.match.evidence_id not in ids:
            raise ValueError("Match a record cited by this input.")
        return self


class EvidenceNote(Write):
    kind: Literal["comment", "question", "answer"]
    text: NoteText
    selection: list[ProposalID] = Field(min_length=1, max_length=12)
    rule: Annotated[NoteText | SkipJsonSchema[None], BeforeValidator(_not_null)] = None
    required_inputs: list[RequiredEvidence] = Field(default_factory=list, max_length=12)
    counterexample: Annotated[NoteText | SkipJsonSchema[None], BeforeValidator(_not_null)] = None

    @model_validator(mode="after")
    def check_selection(self) -> Self:
        selected = set(self.selection)
        if len(selected) != len(self.selection):
            raise ValueError("Select distinct evidence records.")
        if any(not selected.issuperset(i.evidence_ids) for i in self.required_inputs):
            raise ValueError("Cite only evidence included in the selection.")
        names = {i.name.strip().casefold() for i in self.required_inputs}
        if len(names) != len(self.required_inputs):
            raise ValueError("Give each required input a distinct name.")
        return self


class EvidenceReview(Write):
    note_id: ProposalID
    decision: Literal["accept", "reject"]


OPERATIONS: dict[str, type[Input]] = {
    "create_interview": Input,
    "read_interview": Existing,
    "save_answer": Answer,
    "save_sample": Sample,
    "save_mapping": Mapping,
    "export_handoff": Existing,
    "save_seed": SaveSeed,
    "save_decision": Decision,
    "inspect_source": Inspect,
    "reason_evidence": Reason,
    "save_checkpoint": SaveCheckpoint,
    "save_notebook_model": SaveNotebookModel,
    "read_checkpoint": ReadCheckpoint,
    "compare_checkpoint": CompareCheckpoint,
    "reflect_checkpoint": ReflectCheckpoint,
    "fork_checkpoint": AtCheckpoint,
    "derive_interview": Derive,
    "save_evidence_note": EvidenceNote,
    "save_evidence_review": EvidenceReview,
    "export_evidence": Existing,
}


def schemas() -> dict[str, dict[str, Any]]:
    return {name: model.model_json_schema() for name, model in OPERATIONS.items()}


def validate(operation: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(operation, str) or operation not in OPERATIONS:
        raise KnowledgeCreationError("Unknown interview operation. Use 'knowledge-creation interview --schemas'.")
    return _validated(OPERATIONS[operation], arguments, operation)


def validate_launch(arguments: dict[str, Any]) -> dict[str, Any]:
    """Validate draft material only. Opening never creates or reads an interview."""
    return _validated(Launch, arguments, "open_interview")


def _validated(model: type[Input], arguments: dict[str, Any], operation: str) -> dict[str, Any]:
    try:
        return model.model_validate(arguments).model_dump(by_alias=True, exclude_unset=True)
    except ValidationError as exc:
        # User input can contain sensitive values, even in field names. Do not echo the validation dump.
        fields = model.model_fields
        error = exc.errors(include_input=False, include_url=False)[0]
        first = next(iter(error["loc"]), None)
        field = f" field '{first}'" if first in fields else " arguments"
        raise KnowledgeCreationError(f"Invalid{field} for {operation}. Check the operation's input schema.") from None
