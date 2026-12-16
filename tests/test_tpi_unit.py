"""D4 unit cases. The numeric suffix links each method to docs/d4/cases.md."""

import json
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, Mock

from fastapi.exceptions import RequestValidationError
import jwt
import psycopg
from pydantic import ValidationError

from backend.config import WorkflowSettings
from backend.database.connection import _subject
from backend.database.reports import Snapshot
from backend.main import _error
from backend.schemas import (
    ExtractionError, ExtractionInput, ExtractionResult, FieldIssue, NormalizationFlag,
    NormalizationResult, PrivatePhoto, ReviewedDraft, SavedDraft, ValidationResult,
    parse_event_at,
)
from backend.services.reports import AdapterUnavailable, ReportAdapters, Reports
from backend.workflow.components import Components, WorkflowNodes
from backend.workflow.graph import ReportWorkflow
from backend.workflow.review import make_review, merge_suggestions
from tests.d4.identity import Identities


def fixture(model, name):
    path = Path(__file__).parent / "fixtures" / f"{name}.json"
    return model.model_validate_json(path.read_bytes())


class IdentityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.accounts = Identities(cls.enterClassContext)

    def test_001_valid_subject(self):
        signed = self.accounts.sign("reporter")
        actor = _subject(signed)
        self.assertEqual(actor, "reporter")

    def test_002_invalid_claims(self):
        for claims in ({"aud": "other"}, {"exp": 1}):
            signed = self.accounts.sign("reporter", **claims)
            with self.subTest(claim=list(claims)), self.assertRaises(jwt.InvalidTokenError):
                _subject(signed)

    def test_003_subject_boundaries(self):
        limit = "s" * 255
        self.assertEqual(_subject(self.accounts.sign(limit)), limit)
        for subject in (limit + "s", "  ", "a\x00b"):
            with self.assertRaises(PermissionError):
                _subject(self.accounts.sign(subject))

    def test_004_key_outage(self):
        lookup = self.accounts.lookup.return_value.get_signing_key_from_jwt
        self.addCleanup(setattr, lookup, "side_effect", None)
        lookup.side_effect = jwt.PyJWKClientError("offline")
        with self.assertRaises(jwt.PyJWKClientError):
            _subject(self.accounts.sign("reporter"))


class FormTests(unittest.TestCase):
    def setUp(self):
        self.form = fixture(SavedDraft, "lost_draft").editable.model_dump()

    def test_005_timestamp_offset(self):
        utc = parse_event_at("2026-12-01T10:15:00Z")
        local = parse_event_at("2026-12-01T13:15:00+03:00")
        self.assertEqual(utc, local)
        with self.assertRaises(ValueError):
            parse_event_at("2026-12-01T13:15:00")

    def test_006_strict_version_bounds(self):
        for number in (1, 2_147_483_647):
            review = ReviewedDraft(editable=self.form, edit_version=number)
            self.assertEqual(review.edit_version, number)
        for invalid in (0, 2_147_483_648, True):
            with self.assertRaises(ValidationError):
                ReviewedDraft(editable=self.form, edit_version=invalid)

    def test_007_photo_limits(self):
        limit = 10 * 1024 * 1024
        for size in (1, limit):
            photo = PrivatePhoto(blob_key="fixture", size_bytes=size, mime_type="image/jpeg")
            self.assertEqual(photo.size_bytes, size)
        for size, kind in ((0, "jpeg"), (limit + 1, "jpeg"), (1, "gif")):
            with self.assertRaises(ValidationError):
                PrivatePhoto(blob_key="fixture", size_bytes=size, mime_type=f"image/{kind}")

    def test_008_missing_is_not_explicit_null(self):
        del self.form["finder_info"]
        with self.assertRaises(ValidationError):
            ReviewedDraft(editable=self.form, edit_version=1)
        review = ReviewedDraft(editable={**self.form, "finder_info": None}, edit_version=1)
        self.assertIsNone(review.editable.finder_info)


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.draft = fixture(SavedDraft, "found_draft")
        self.result = fixture(ExtractionResult, "extraction_success")
        issue = FieldIssue(field="report", code="invalid", message="Check form")
        self.block = ValidationResult(can_approve=False, issues=[issue])

    def test_009_respect_human_choices(self):
        attrs = self.result.attributes.model_copy(update={"brand": "Suggestion"})
        suggestion = NormalizationResult(attributes=attrs, flags=[])
        merged = merge_suggestions(self.draft, suggestion)
        self.assertEqual(merged.attributes.brand, "Human correction")
        self.assertIsNone(merged.attributes.color)
        self.assertEqual(merged.attributes.distinctive_features, "cracked hinge")
        self.assertIsNone(self.draft.editable.attributes.distinctive_features)

    def test_010_missing_normalization(self):
        saved = self.draft.editable
        review = make_review(self.draft, self.result, None, saved, self.block)
        self.assertEqual(review.processing_error.code, "normalization_unavailable")
        self.assertTrue(review.processing_error.can_continue_manually)
        self.assertFalse(review.requires_save)

    def test_011_refusal_keeps_issues(self):
        error = ExtractionError(code="refused")
        review = make_review(self.draft, error, None, self.draft.editable, self.block)
        self.assertTrue(review.processing_error.can_retry)
        self.assertEqual(review.issues, self.block.issues)
        self.assertFalse(review.can_approve)


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.settings = WorkflowSettings(retry_delay=0, max_output_tokens=211)
        self.result = fixture(ExtractionResult, "extraction_success")

    async def test_012_retry_recovery(self):
        outcomes = [ExtractionError(code="provider"), self.result]
        extract = AsyncMock(side_effect=outcomes)
        nodes = Components(WorkflowNodes(extract), self.settings)
        result = await nodes.extract(ExtractionInput(description="bag"))
        self.assertEqual(result, self.result)
        self.assertEqual(extract.await_count, 2)
        for call in extract.await_args_list:
            self.assertEqual(call.kwargs["max_output_tokens"], 211)

    async def test_013_inconsistent_flag(self):
        raw = self.result.attributes
        flag = NormalizationFlag(field="color", reason="unknown", original_value="other")
        value = raw.model_copy(update={"color": None})
        normalize = Mock(return_value=NormalizationResult(attributes=value, flags=[flag]))
        nodes = Components(WorkflowNodes(normalize_item=normalize), self.settings)
        result = await nodes.normalize(raw)
        self.assertIsNone(result)
        normalize.assert_called_once_with(raw)

    async def test_014_validator_outage(self):
        validate = Mock(side_effect=ValueError("private-marker"))
        nodes = Components(WorkflowNodes(validate_report=validate), self.settings)
        decision = await nodes.validate(fixture(SavedDraft, "lost_draft").editable)
        self.assertFalse(decision.can_approve)
        self.assertEqual(decision.issues[0].code, "validation_unavailable")
        self.assertNotIn("private-marker", decision.model_dump_json())


class PrivacyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.workflow = ReportWorkflow(WorkflowNodes(extract_item=AsyncMock()))
        self.draft = fixture(SavedDraft, "lost_draft")
        self.saved = Snapshot(self.draft, "CLEARED", None, None, None)

    async def test_015_filtered_input_limit(self):
        expected = "a" * 8000
        adapters = ReportAdapters(embedding_text=lambda *_: expected)
        text = await Reports(self.workflow, adapters)._embedding_text(self.saved)
        self.assertEqual(text, expected)

    async def test_016_invalid_filter_results(self):
        build = Mock(side_effect=["a" * 8001, "", "\x00", 1, OSError()])
        service = Reports(self.workflow, ReportAdapters(embedding_text=build))
        for _ in range(5):
            with self.assertRaises(AdapterUnavailable):
                await service._embedding_text(self.saved)
        self.assertEqual(build.call_count, 5)

    async def test_017_sensitive_input_bypasses_adapters(self):
        saved = Snapshot(self.draft, "SENSITIVE", None, "fixture", "image/png")
        adapters = ReportAdapters(permit_description=Mock(), read_photo=AsyncMock())
        evidence = await Reports(self.workflow, adapters)._evidence(saved)
        self.assertEqual(evidence, ExtractionInput())
        adapters.permit_description.assert_not_called()
        adapters.read_photo.assert_not_awaited()


class ErrorMappingTests(unittest.TestCase):
    def test_018_limit_validation_details(self):
        errors = [{"loc": ("body", "private-marker"), "input": "private-marker"}] * 35
        response = _error(Mock(), RequestValidationError(errors))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(len(json.loads(response.body)["issues"]), 32)
        self.assertNotIn(b"private-marker", response.body)

    def test_019_hide_dependency_errors(self):
        for failure in (TimeoutError, psycopg.OperationalError):
            response = _error(Mock(), failure("private-marker"))
            self.assertEqual(response.status_code, 503)
            self.assertNotIn(b"private-marker", response.body)

    def test_020_credentials_challenge(self):
        for error in (jwt.InvalidSignatureError(), jwt.PyJWKClientError()):
            response = _error(Mock(), error)
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")
