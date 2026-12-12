"""Pure projection of saved user data and suggestions into a review."""

from backend.schemas import (
    EditableRevision,
    ExtractionError,
    ExtractionResult,
    ItemAttributes,
    NormalizationResult,
    ProcessingError,
    Review,
    SavedDraft,
    ValidationResult,
)


def merge_suggestions(
    draft: SavedDraft, normalized: NormalizationResult | None
) -> EditableRevision:
    if normalized is None:
        return draft.editable
    values = draft.editable.attributes.model_dump()
    for name, suggestion in normalized.attributes.model_dump().items():
        if values[name] is None and name not in draft.cleared_attributes:
            values[name] = suggestion
    return draft.editable.model_copy(update={"attributes": ItemAttributes(**values)})


def make_review(
    draft: SavedDraft,
    extraction: ExtractionResult | ExtractionError | None,
    normalized: NormalizationResult | None,
    editable: EditableRevision,
    validation: ValidationResult,
) -> Review:
    error = None
    if isinstance(extraction, ExtractionError):
        error = ProcessingError(code=extraction.code)
    elif extraction is not None and normalized is None:
        error = ProcessingError(code="normalization_unavailable")
    suggestions = extraction if isinstance(extraction, ExtractionResult) else None
    return Review(
        report_id=draft.report_id,
        revision_id=draft.revision_id,
        edit_version=draft.edit_version,
        editable=editable,
        requires_save=editable != draft.editable,
        processing_error=error,
        suggested_is_sensitive=suggestions.suggested_is_sensitive
        if suggestions
        else None,
        suggested_has_sensitive_info=suggestions.suggested_has_sensitive_info
        if suggestions
        else None,
        flags=normalized.flags if normalized else [],
        can_approve=validation.can_approve,
        issues=validation.issues,
    )
