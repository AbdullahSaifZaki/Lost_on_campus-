"""Check an editable report for approval without changing the user's values."""

import unicodedata

from backend.schemas import (
    EditableRevision,
    FieldIssue,
    IssueField,
    ValidationResult,
    parse_event_at,
)

# Letters and symbols that render as empty space despite their Unicode category.
_BLANK_CHARACTERS = frozenset("\u115f\u1160\u2800\u3164\uffa0")


def _has_visible_text(value: str | None) -> bool:
    """Ignore whitespace, controls, zero-width formatting and lone combining marks."""
    return any(
        not char.isspace()
        and char not in _BLANK_CHARACTERS
        and unicodedata.category(char) not in {"Cc", "Cf", "Mn", "Me"}
        for char in value or ""
    )


def validate_report(editable: EditableRevision) -> ValidationResult:
    """Return all independent field issues, including those from manual edits."""
    issues: list[FieldIssue] = []

    def require_text(field: IssueField, value: str | None, message: str) -> None:
        if not _has_visible_text(value):
            issues.append(FieldIssue(field=field, code="required", message=message))

    require_text("description", editable.description, "Enter a description.")

    if editable.event_at is None:
        issues.append(
            FieldIssue(
                field="event_at", code="required", message="Enter a date and time."
            )
        )
    else:
        try:
            parse_event_at(editable.event_at)
        except ValueError:
            issues.append(
                FieldIssue(
                    field="event_at",
                    code="invalid",
                    message="Enter a date and time with a timezone.",
                )
            )

    require_text("event_location", editable.event_location, "Enter the event location.")
    if editable.kind == "FOUND":
        require_text("finder_info", editable.finder_info, "Enter finder information.")

    category = editable.attributes.category
    color = editable.attributes.color
    if category is not None or color is not None:
        # Missing vocabulary must reach the workflow's validation_unavailable handler.
        from backend.workflow.normalizer import CANONICAL_CATEGORIES, CANONICAL_COLORS

        if category is not None and category not in CANONICAL_CATEGORIES:
            issues.append(
                FieldIssue(
                    field="category",
                    code="not_canonical",
                    message="Choose a listed category or clear the field.",
                )
            )
        if color is not None and color not in CANONICAL_COLORS:
            issues.append(
                FieldIssue(
                    field="color",
                    code="not_canonical",
                    message="Choose a listed color or clear the field.",
                )
            )

    return ValidationResult(can_approve=not issues, issues=issues)
