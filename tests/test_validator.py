"""Task 4 checks. Only Draft1FixtureTests injects temporary vocabulary."""

import sys
import unittest
from datetime import datetime
from importlib.util import find_spec
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.database.reports import Snapshot
from backend.main import create_app
from backend.schemas import (
    EditableRevision,
    ExtractionInput,
    ExtractionResult,
    SavedDraft,
    ValidationResult,
)
from backend.workflow.graph import ReportWorkflow, WorkflowNodes
from backend.workflow.validator import validate_report
from tests.test_graph import fixture

NORMALIZER = "backend.workflow.normalizer"
# Only an absent module permits fixture tests. Import failures must fail the suite.
HAS_NORMALIZER = find_spec(NORMALIZER) is not None
MISSING_FINDER = {
    "field": "finder_info",
    "code": "required",
    "message": "Enter finder information.",
}


def draft1_vocabulary() -> SimpleNamespace:
    """Temporary proposal for isolated tests and comparison with Nehir's exports."""
    return SimpleNamespace(
        VOCABULARY_VERSION="draft-1",
        CANONICAL_CATEGORIES=frozenset({
            "bag", "book", "bottle", "charger", "clothing", "glasses", "headphones",
            "id card", "jewelry", "keys", "laptop", "phone", "stationery", "tablet",
            "umbrella", "wallet", "watch",
        }),
        CANONICAL_COLORS=frozenset({
            "beige", "black", "blue", "brown", "gold", "gray", "green", "multicolor",
            "orange", "pink", "purple", "red", "silver", "transparent", "white",
            "yellow",
        }),
    )


def issue_codes(result: ValidationResult) -> list[tuple[str, str]]:
    return [(issue.field, issue.code) for issue in result.issues]


def found_revisions() -> tuple[SavedDraft, SavedDraft]:
    """Two saves of the same FOUND report, before and after adding the finder."""
    data = fixture("found_draft")
    corrected = SavedDraft.model_validate(data)
    data["edit_version"] -= 1
    data["editable"]["finder_info"] = None
    return SavedDraft.model_validate(data), corrected


def request_rejected_approval(nodes: WorkflowNodes, draft: SavedDraft):
    """Exercise the real approval endpoint with only the storage calls mocked."""
    saved = Snapshot(draft, "UNCLASSIFIED", None, None, None)
    with (
        TestClient(create_app(nodes)) as client,
        patch("backend.database.reports.read_revision", return_value=saved),
        patch("backend.database.reports.commit_approval") as commit,
    ):
        response = client.post(
            f"/reports/{draft.report_id}/drafts/{draft.revision_id}/approve",
            headers={"Authorization": "Bearer test"},
            json={
                "edit_version": draft.edit_version,
                "editable": draft.editable.model_dump(mode="json"),
            },
        )
        commit.assert_not_awaited()
        return response


class ValidatorTests(unittest.TestCase):
    def setUp(self):
        self.lost = EditableRevision.model_validate(fixture("lost_draft")["editable"])

    def test_lost_needs_no_finder_or_attributes(self):
        values = self.lost.attributes.model_dump().values()
        self.assertTrue(all(v is None for v in values))
        self.assertEqual(
            validate_report(self.lost), ValidationResult(can_approve=True, issues=[])
        )

    def test_required_text_rejects_missing_empty_and_whitespace(self):
        for kind in ("LOST", "FOUND"):
            for value in (None, "", " \t\n"):
                with self.subTest(kind=kind, value=value):
                    editable = EditableRevision(
                        kind=kind,
                        description=value,
                        event_location=value,
                        event_at=self.lost.event_at,
                        finder_info=value if kind == "FOUND" else None,
                    )
                    fields = ["description", "event_location"]
                    if kind == "FOUND":
                        fields.append("finder_info")
                    result = validate_report(editable)
                    self.assertFalse(result.can_approve)
                    self.assertCountEqual(
                        issue_codes(result), [(field, "required") for field in fields]
                    )

    def test_missing_time_is_required(self):
        editable = self.lost.model_copy(update={"event_at": None})
        result = validate_report(editable)
        self.assertEqual(issue_codes(result), [("event_at", "required")])
        self.assertFalse(result.can_approve)

    def test_utc_and_explicit_offsets_are_valid(self):
        for suffix in ("Z", "+03:00", "-05:30"):
            with self.subTest(suffix=suffix):
                data = self.lost.model_dump()
                data["event_at"] = "2026-11-11T11:30:00" + suffix
                self.assertTrue(validate_report(EditableRevision(**data)).can_approve)

    def test_invalid_time_at_schema_and_unchecked_copy_boundaries(self):
        for value in ("bad", "", "2026-11-11T11:30", datetime(2026, 11, 11), 0):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    EditableRevision(kind="LOST", event_at=value)
                # Pydantic deliberately skips validation of model_copy updates.
                unchecked = self.lost.model_copy(update={"event_at": value})
                result = validate_report(unchecked)
                self.assertFalse(result.can_approve)
                self.assertEqual(issue_codes(result), [("event_at", "invalid")])


class VocabularyChecks:
    """Run the same cases with either the isolated draft or the real module."""

    def test_canonical_choices_and_independent_nulls(self):
        from backend.workflow.normalizer import CANONICAL_CATEGORIES, CANONICAL_COLORS

        lost = SavedDraft.model_validate(fixture("lost_draft")).editable
        for field, choices in (
            ("category", CANONICAL_CATEGORIES),
            ("color", CANONICAL_COLORS),
        ):
            self.assertTrue(choices)
            for value in sorted(choices):
                with self.subTest(field=field, value=value):
                    attrs = lost.attributes.model_copy(update={field: value})
                    editable = lost.model_copy(update={"attributes": attrs})
                    result = validate_report(editable)
                    self.assertTrue(result.can_approve)
                    self.assertEqual(result.issues, [])

    def test_valid_values_and_free_text_are_preserved(self):
        data = fixture("found_draft")["editable"]
        data["attributes"].update(color="blue", distinctive_features="  A.B.  ")
        editable = EditableRevision.model_validate(data)
        self.assertTrue(validate_report(editable).can_approve)
        self.assertEqual(editable.model_dump()["attributes"], data["attributes"])

    def test_noncanonical_values_are_never_normalized_or_echoed(self):
        lost = SavedDraft.model_validate(fixture("lost_draft")).editable
        for field, values in (
            ("category", ("Headphones", " bag ", "headset", "private-item", "", " ")),
            ("color", ("Black", " blue ", "private-color", "grey", "navy", "", " ")),
        ):
            for value in values:
                with self.subTest(field=field, value=value):
                    attrs = lost.attributes.model_copy(update={field: value})
                    editable = lost.model_copy(update={"attributes": attrs})
                    before = editable.model_dump()
                    result = validate_report(editable)
                    self.assertEqual(result, validate_report(editable))
                    self.assertEqual(editable.model_dump(), before)
                    self.assertFalse(result.can_approve)
                    self.assertEqual(issue_codes(result), [(field, "not_canonical")])
                    self.assertNotIn("private", result.model_dump_json())

    async def test_all_six_issues_return_together(self):
        data = fixture("found_draft")
        data["editable"] = {
            "kind": "FOUND",
            "attributes": fixture("unknown_extracted_values")["attributes"],
        }
        data["cleared_attributes"] = []
        draft = SavedDraft.model_validate(data)
        before = draft.model_dump()
        result = validate_report(draft.editable)
        self.assertFalse(result.can_approve)
        self.assertCountEqual(
            issue_codes(result),
            [
                ("description", "required"),
                ("event_at", "required"),
                ("event_location", "required"),
                ("finder_info", "required"),
                ("category", "not_canonical"),
                ("color", "not_canonical"),
            ],
        )
        nodes = WorkflowNodes(validate_report=validate_report)
        review = await ReportWorkflow(nodes).ainvoke(draft)
        self.assertFalse(review.can_approve)
        self.assertEqual(review.issues, result.issues)
        response = request_rejected_approval(nodes, draft)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json(), review.model_dump(include={"issues"}))
        self.assertEqual(draft.model_dump(), before)

    async def test_found_correction_in_graph_and_manual_review(self):
        failing, corrected = found_revisions()
        nodes = WorkflowNodes(validate_report=validate_report)
        workflow = ReportWorkflow(nodes)
        review = await workflow.ainvoke(failing)
        self.assertFalse(review.can_approve)
        self.assertEqual([i.model_dump() for i in review.issues], [MISSING_FINDER])
        response = request_rejected_approval(nodes, failing)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json(), {"issues": [MISSING_FINDER]})
        fixed = await workflow.manual_review(corrected)
        self.assertTrue(fixed.can_approve)
        self.assertEqual(fixed.issues, [])
        self.assertEqual(fixed.editable, corrected.editable)
        self.assertIsNone(failing.editable.finder_info)


@unittest.skipIf(HAS_NORMALIZER, "real Normalizer available")
class Draft1FixtureTests(VocabularyChecks, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # Temporary draft-1 exports exist only during each test, never on disk.
        self.enterContext(patch.dict(sys.modules, {NORMALIZER: draft1_vocabulary()}))


@unittest.skipUnless(HAS_NORMALIZER, "requires Nehir's real Normalizer")
class RealNormalizerTests(VocabularyChecks, unittest.IsolatedAsyncioTestCase):
    def test_real_exports_match_draft1(self):
        from backend.workflow import normalizer

        expected = draft1_vocabulary()
        self.assertIsInstance(normalizer.CANONICAL_CATEGORIES, frozenset)
        self.assertIsInstance(normalizer.CANONICAL_COLORS, frozenset)
        self.assertEqual(normalizer.VOCABULARY_VERSION, expected.VOCABULARY_VERSION)
        self.assertEqual(normalizer.CANONICAL_CATEGORIES, expected.CANONICAL_CATEGORIES)
        self.assertEqual(normalizer.CANONICAL_COLORS, expected.CANONICAL_COLORS)

    async def test_normalized_extraction_reaches_validator(self):
        from backend.workflow.normalizer import normalize_item

        draft = SavedDraft.model_validate(fixture("lost_draft"))
        raw = ExtractionResult.model_validate(fixture("extraction_success"))
        nodes = WorkflowNodes(
            extract_item=AsyncMock(return_value=raw),
            normalize_item=normalize_item,
            validate_report=validate_report,
        )
        review = await ReportWorkflow(nodes).ainvoke(
            draft, evidence=ExtractionInput(description=draft.editable.description)
        )
        self.assertIsNone(review.processing_error)
        self.assertEqual(review.editable.attributes.category, "headphones")
        self.assertEqual(review.editable.attributes.color, "black")
        self.assertTrue(review.can_approve)


class IntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.nodes = WorkflowNodes(validate_report=validate_report)

    async def test_unavailable_vocabulary_blocks_approval(self):
        lost = SavedDraft.model_validate(fixture("lost_draft")).editable
        workflow = ReportWorkflow(self.nodes)
        with patch.dict(sys.modules, {NORMALIZER: None}):
            self.assertTrue((await workflow.validate_report(lost)).can_approve)
            for field, value in (("category", "bag"), ("color", "blue")):
                with self.subTest(field=field):
                    attrs = lost.attributes.model_copy(update={field: value})
                    editable = lost.model_copy(update={"attributes": attrs})
                    result = await workflow.validate_report(editable)
                    self.assertFalse(result.can_approve)
                    self.assertEqual(
                        issue_codes(result), [("report", "validation_unavailable")]
                    )

    def test_api_rejects_bad_time_and_lost_finder_before_validation(self):
        cases = (("event_at", "private-time"), ("finder_info", "private-name"))
        with TestClient(create_app(self.nodes)) as client:
            for field, value in cases:
                with self.subTest(field=field):
                    response = client.post(
                        "/reports/drafts",
                        headers={
                            "Authorization": "Bearer test",
                            "Idempotency-Key": str(uuid4()),
                        },
                        json={"editable": {"kind": "LOST", field: value}},
                    )
                    self.assertEqual(response.status_code, 422)
                    (issue,) = response.json()["issues"]
                    self.assertEqual(issue["field"], field)
                    self.assertEqual(issue["code"], "invalid")
                    self.assertNotIn(value, response.text)

    def test_approval_returns_exact_finder_issue_without_database(self):
        failing, _ = found_revisions()
        # No category or color here, so this test runs without either vocabulary.
        attrs = failing.editable.attributes.model_copy(update={"category": None})
        editable = failing.editable.model_copy(update={"attributes": attrs})
        draft = failing.model_copy(update={"editable": editable})
        response = request_rejected_approval(self.nodes, draft)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json(), {"issues": [MISSING_FINDER]})

    def test_approval_returns_503_when_vocabulary_is_missing(self):
        _, corrected = found_revisions()
        with patch.dict(sys.modules, {NORMALIZER: None}):
            response = request_rejected_approval(self.nodes, corrected)
        self.assertEqual(response.status_code, 503)
        (issue,) = response.json()["issues"]
        self.assertEqual(issue["field"], "report")
        self.assertEqual(issue["code"], "validation_unavailable")
