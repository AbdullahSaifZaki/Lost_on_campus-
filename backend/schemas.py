"""Shared, closed contracts for report intake, component handoffs and review."""

from datetime import UTC, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictBool,
    StrictBytes,
    StringConstraints,
    TypeAdapter,
    model_validator,
)


class Contract(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        revalidate_instances="always",
        hide_input_in_errors=True,
    )


type Kind = Literal["LOST", "FOUND"]
Attribute = Literal["category", "color", "brand", "distinctive_features"]
type ImageType = Literal["image/jpeg", "image/png", "image/webp"]
type EditVersion = Annotated[int, Field(strict=True, ge=1, le=2_147_483_647)]
type Text = Annotated[str, StringConstraints(pattern=r"^[^\x00]*$")]
type Description = Annotated[Text, Field(max_length=5000)]
type Location = Annotated[Text, Field(max_length=256)]
type Label = Annotated[Text, Field(max_length=100)]


class ItemAttributes(Contract):
    """All keys are required for structured extraction. Unknown values are null."""

    category: Label | None
    color: Label | None
    brand: Annotated[Text, Field(max_length=128)] | None
    distinctive_features: Annotated[Text, Field(max_length=1000)] | None


class ClearedImage(Contract):
    mime_type: ImageType
    data: Annotated[
        StrictBytes, Field(min_length=1, max_length=10 * 1024 * 1024, repr=False)
    ]


class ExtractionInput(Contract):
    description: Description | None = None
    image: ClearedImage | None = None


class ExtractionResult(Contract):
    attributes: ItemAttributes
    suggested_is_sensitive: StrictBool
    suggested_has_sensitive_info: StrictBool | None


type ExtractionCode = Literal[
    "no_input",
    "timeout",
    "provider",
    "refused",
    "incomplete",
    "invalid_output",
    "unavailable",
]


class ExtractionError(Contract):
    code: ExtractionCode


class NormalizationFlag(Contract):
    field: Literal["category", "color"]
    reason: Literal["unknown"]
    original_value: Label


class NormalizationResult(Contract):
    attributes: ItemAttributes
    flags: list[NormalizationFlag] = Field(max_length=2)

    @model_validator(mode="after")
    def check_flags(self) -> Self:
        if len({flag.field for flag in self.flags}) != len(self.flags):
            raise ValueError("Duplicate normalization flag")
        if any(getattr(self.attributes, flag.field) is not None for flag in self.flags):
            raise ValueError("An unknown normalized value must be null")
        return self


_timestamp = TypeAdapter(AwareDatetime)


def parse_event_at(value: str | datetime) -> datetime:
    """Accept an ISO date and time with offset, or a timezone-aware datetime."""
    if isinstance(value, str) and (len(value) < 16 or value[10] not in "T "):
        raise ValueError("Expected a date and time with timezone")
    if not isinstance(value, (str, datetime)):
        raise ValueError("Expected a timestamp")  # noqa: TRY004 - Pydantic expects ValueError
    parsed = _timestamp.validate_python(value)
    try:
        parsed.astimezone(UTC)  # Stored and read back in UTC, within years 1 to 9999.
    except OverflowError:
        raise ValueError("Expected a date within the supported range") from None
    return parsed


class EditableRevision(Contract):
    kind: Kind
    description: Description | None = None
    event_at: Annotated[AwareDatetime, BeforeValidator(parse_event_at)] | None = None
    event_location: Location | None = None
    finder_info: Annotated[Text, Field(max_length=512)] | None = Field(
        default=None, repr=False
    )
    attributes: ItemAttributes = ItemAttributes(
        category=None, color=None, brand=None, distinctive_features=None
    )


class RevisionRef(Contract):
    report_id: UUID
    revision_id: UUID
    edit_version: EditVersion


class SavedDraft(RevisionRef):
    editable: EditableRevision
    cleared_attributes: list[Attribute] = Field(default_factory=list, max_length=4)


IssueField = Literal[
    "kind",
    "description",
    "event_at",
    "event_location",
    "finder_info",
    "category",
    "color",
    "brand",
    "distinctive_features",
    "report",
    "custody_location",
    "collection_location",
    "handover_location",
    "ownership_verified",
    "handed_over",
    "decision",
    "photo_sensitivity",
    "sensitivity",
    "edit_version",
]


class FieldIssue(Contract):
    field: IssueField
    code: Literal["required", "invalid", "not_canonical", "validation_unavailable"]
    message: Annotated[Text, Field(min_length=1, max_length=256)]


class ValidationResult(Contract):
    can_approve: StrictBool
    issues: list[FieldIssue] = Field(max_length=32)

    @model_validator(mode="after")
    def consistent_decision(self) -> Self:
        if self.can_approve == bool(self.issues):
            raise ValueError("Approval requires a successful check with no issues")
        return self


class ProcessingError(Contract):
    code: ExtractionCode | Literal["normalization_unavailable"]
    message: str = (
        "Suggestions unavailable. Your draft is saved. Enter details manually or retry."
    )
    can_retry: Literal[True] = True
    can_continue_manually: Literal[True] = True


class Review(RevisionRef, ValidationResult):
    editable: EditableRevision
    suggested_is_sensitive: bool | None
    suggested_has_sensitive_info: bool | None
    flags: list[NormalizationFlag]
    processing_error: ProcessingError | None
    requires_save: bool


class PrivatePhoto(Contract):
    """Trusted storage metadata, never a browser-provided record or public URL."""

    blob_key: Annotated[str, Field(min_length=1, max_length=512, repr=False)]
    mime_type: ImageType
    size_bytes: Annotated[int, Field(strict=True, ge=1, le=10 * 1024 * 1024)]


class CreateDraft(Contract):
    editable: EditableRevision
    custody_location: Location | None = None
    photo_id: UUID | None = None


class ReviewedDraft(Contract):
    edit_version: EditVersion
    editable: EditableRevision

    @model_validator(mode="after")
    def complete_form(self) -> Self:
        if self.editable.model_fields_set != set(EditableRevision.model_fields):
            raise ValueError("Submit the whole reviewed form, including empty values")
        return self


class IssueResponse(Contract):
    issues: list[FieldIssue]


class Approval(RevisionRef):
    status: Literal["PENDING", "HELD_BY_SECURITY"]
    approved_at: AwareDatetime


class Candidate(Contract):
    lost_report_id: UUID
    found_report_id: UUID
    lost_revision_id: UUID
    found_revision_id: UUID
    similarity_score: float = Field(ge=-1, le=1, allow_inf_nan=False)
