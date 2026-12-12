"""Request-local channels. Images and service credentials never enter state."""

from typing import TypedDict

from backend.schemas import (
    EditableRevision,
    ExtractionError,
    ExtractionResult,
    NormalizationResult,
    Review,
    SavedDraft,
    ValidationResult,
)


class GraphInput(TypedDict):
    draft: SavedDraft


class GraphOutput(TypedDict):
    review: Review


class ExtractionUpdate(TypedDict):
    extraction: ExtractionResult | ExtractionError


class NormalizationUpdate(TypedDict):
    normalization: NormalizationResult | None


class ValidationUpdate(TypedDict):
    editable: EditableRevision
    validation: ValidationResult


class GraphState(GraphInput, total=False):
    extraction: ExtractionResult | ExtractionError
    normalization: NormalizationResult | None
    editable: EditableRevision
    validation: ValidationResult
    review: Review
