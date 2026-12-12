"""Contract tests run the compiled graph without credentials or external services."""

import asyncio
import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock

from pydantic import ValidationError

from backend.config import WorkflowSettings
from backend.schemas import (
    ClearedImage,
    ExtractionError,
    ExtractionInput,
    ExtractionResult,
    FieldIssue,
    ItemAttributes,
    NormalizationFlag,
    NormalizationResult,
    SavedDraft,
    ValidationResult,
)
from backend.workflow.graph import ReportWorkflow, WorkflowNodes


def fixture(name):
    return json.loads((Path(__file__).parent / "fixtures" / f"{name}.json").read_text())


class GraphTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.draft = SavedDraft.model_validate(fixture("lost_draft"))
        self.found = SavedDraft.model_validate(fixture("found_draft"))
        self.evidence = ExtractionInput(description=self.draft.editable.description)
        self.raw = ExtractionResult.model_validate(fixture("extraction_success"))
        self.extract = AsyncMock(return_value=self.raw)
        self.normalized = ItemAttributes(
            category="headphones",
            color="black",
            brand=None,
            distinctive_features="cracked hinge",
        )
        self.normalize = Mock(
            return_value=NormalizationResult(attributes=self.normalized, flags=[])
        )
        self.validate = Mock(return_value=ValidationResult(can_approve=True, issues=[]))
        self.workflow = self.build()

    def build(self, **settings):
        return ReportWorkflow(
            WorkflowNodes(self.extract, self.normalize, self.validate),
            WorkflowSettings(retry_delay=0, **settings),
        )

    async def test_lost_review_passes_only_the_contract_to_each_node(self):
        review = await self.workflow.ainvoke(self.draft, evidence=self.evidence)
        self.extract.assert_awaited_once_with(
            self.evidence, max_output_tokens=self.workflow.settings.max_output_tokens
        )
        self.normalize.assert_called_once_with(self.raw.attributes)
        self.validate.assert_called_once_with(review.editable)
        self.assertEqual(review.editable.attributes, self.normalized)
        self.assertEqual(review.report_id, self.draft.report_id)
        self.assertEqual(review.revision_id, self.draft.revision_id)
        self.assertEqual(review.edit_version, self.draft.edit_version)
        self.assertFalse(review.suggested_is_sensitive)
        self.assertIsNone(review.processing_error)
        self.assertTrue(review.can_approve)
        self.assertIsNone(self.draft.editable.attributes.color)
        self.assertNotIn("approved", review.model_dump())
        self.assertNotIn("embedding", review.model_dump())

    async def test_found_preserves_saved_values_and_intentional_nulls(self):
        image = ClearedImage(mime_type="image/png", data=b"synthetic cleared bytes")
        evidence = ExtractionInput(description="bag", image=image)
        self.extract.return_value = self.raw.model_copy(
            update={"suggested_has_sensitive_info": True}
        )
        result = await self.workflow.ainvoke(self.found, evidence=evidence)
        self.extract.assert_awaited_once_with(
            evidence, max_output_tokens=self.workflow.settings.max_output_tokens
        )
        self.assertEqual(set(evidence.model_dump()), {"description", "image"})
        self.assertEqual(result.editable.finder_info, "Synthetic finder")
        self.assertTrue(result.suggested_has_sensitive_info)
        self.assertEqual(result.editable.attributes.category, "bag")
        self.assertEqual(result.editable.attributes.brand, "Human correction")
        self.assertIsNone(result.editable.attributes.color)
        self.assertEqual(
            result.editable.attributes.distinctive_features, "cracked hinge"
        )
        self.validate.assert_called_once_with(result.editable)
        self.assertNotIn("synthetic cleared bytes", result.model_dump_json())

    async def test_unknown_values_and_validation_issues_reach_review(self):
        raw = ExtractionResult.model_validate(fixture("unknown_extracted_values"))
        self.extract.return_value = raw
        flags = [
            NormalizationFlag(field=name, reason="unknown", original_value=value)
            for name, value in (("category", "Unlisted item"), ("color", "unsure"))
        ]
        self.normalize.return_value = NormalizationResult(
            attributes=self.draft.editable.attributes, flags=flags
        )
        review = await self.workflow.ainvoke(self.draft, evidence=self.evidence)
        self.assertEqual(review.flags, flags)
        self.assertIsNone(review.editable.attributes.category)
        self.assertTrue(review.suggested_is_sensitive)

    async def test_recoverable_failure_still_validates_and_retries_same_draft(self):
        self.extract.return_value = ExtractionError.model_validate(
            fixture("extraction_failure")
        )
        issue = FieldIssue(
            field="finder_info", code="required", message="Enter finder information."
        )
        self.validate.return_value = ValidationResult(can_approve=False, issues=[issue])
        data = fixture("found_draft")
        data["editable"]["finder_info"] = None
        draft = SavedDraft.model_validate(data)
        evidence = ExtractionInput(description="bag")
        result = await self.workflow.ainvoke(draft, evidence=evidence)
        self.normalize.assert_not_called()
        self.validate.assert_called_once_with(draft.editable)
        self.assertEqual(result.editable, draft.editable)
        self.assertEqual(result.issues, [issue])
        self.assertFalse(result.can_approve)
        self.assertTrue(result.processing_error.can_retry)
        self.assertTrue(result.processing_error.can_continue_manually)
        self.assertEqual(result.processing_error.code, "refused")
        self.assertEqual(self.extract.await_count, 1)
        self.extract.return_value = self.raw
        retry = await self.workflow.ainvoke(draft, evidence=evidence)
        self.assertEqual(retry.revision_id, result.revision_id)
        self.assertIsNone(retry.processing_error)

    async def test_no_evidence_never_sends_original_text(self):
        review = await self.workflow.ainvoke(self.draft)
        self.extract.assert_not_called()
        self.normalize.assert_not_called()
        self.validate.assert_called_once_with(self.draft.editable)
        self.assertEqual(review.processing_error.code, "no_input")
        self.assertTrue(review.can_approve)

    async def test_unsafe_extraction_does_not_control_graph_or_leak_exceptions(self):
        self.extract.side_effect = [
            {**fixture("extraction_success"), "goto": "approve", "actor_id": "private"},
            {"attributes": {"category": "bag"}},
            self.raw.model_copy(update={"suggested_is_sensitive": "wrong type"}),
            RuntimeError("private"),
        ]
        for _ in range(4):
            review = await self.workflow.ainvoke(self.draft, evidence=self.evidence)
            self.assertIsNotNone(review.processing_error)
            self.assertNotIn("private", review.model_dump_json())
            self.assertEqual(review.editable, self.draft.editable)
        self.normalize.assert_not_called()
        self.assertEqual(self.validate.call_count, 4)

    async def test_invalid_inputs_rejected_before_any_node(self):
        for extra in (
            {"actor_id": "someone"},
            {"edit_version": 0},
            {"report_id": "bad"},
        ):
            with self.assertRaises(ValidationError):
                await self.workflow.ainvoke({**fixture("lost_draft"), **extra})
        with self.assertRaises(ValidationError):
            await self.workflow.ainvoke(self.draft, evidence={"blob_key": "private"})
        self.extract.assert_not_called()
        self.validate.assert_not_called()

    async def test_missing_nodes_cannot_fake_success(self):
        workflow = ReportWorkflow(WorkflowNodes())
        review = await workflow.ainvoke(self.draft, evidence=self.evidence)
        self.assertFalse(review.can_approve)
        self.assertEqual(review.issues[0].code, "validation_unavailable")
        self.assertEqual(review.editable, self.draft.editable)

    async def test_normalizer_failure_discards_suggestions_and_validator_fails_closed(
        self,
    ):
        self.normalize.side_effect = ValueError("internal")
        self.validate.return_value = {
            "can_approve": True,
            "issues": [{"field": "brand"}],
        }
        review = await self.workflow.ainvoke(self.draft, evidence=self.evidence)
        self.assertFalse(review.can_approve)
        self.assertEqual(review.editable, self.draft.editable)
        self.assertEqual(review.processing_error.code, "normalization_unavailable")
        self.assertEqual(review.issues[0].code, "validation_unavailable")
        self.assertNotIn("internal", review.model_dump_json())

    async def test_transient_errors_have_a_bounded_retry_budget(self):
        self.extract.side_effect = [ConnectionError(), self.raw]
        result = await self.workflow.ainvoke(self.draft, evidence=self.evidence)
        self.assertIsNone(result.processing_error)
        self.assertEqual(self.extract.await_count, 2)
        self.extract.side_effect = None
        self.extract.return_value = ExtractionError(code="timeout")
        result = await self.workflow.ainvoke(self.draft, evidence=self.evidence)
        self.assertEqual(result.processing_error.code, "timeout")
        self.assertEqual(self.extract.await_count, 4)

    async def test_timeout_opens_breaker_but_preserves_manual_validation(self):
        async def stuck(_, *, max_output_tokens):
            await asyncio.Event().wait()

        self.extract.side_effect = stuck
        workflow = self.build(attempt_timeout=0.01, max_attempts=1, failure_threshold=1)
        first = await workflow.ainvoke(self.draft, evidence=self.evidence)
        second = await workflow.ainvoke(self.draft, evidence=self.evidence)
        self.assertEqual(first.processing_error.code, "timeout")
        self.assertEqual(second.processing_error.code, "unavailable")
        self.assertEqual(self.extract.await_count, 1)
        self.assertEqual(self.validate.call_count, 2)

    async def test_parallel_invocations_have_independent_state(self):
        async def extract(data, *, max_output_tokens):
            await asyncio.sleep(0)
            if data.description == "bag":
                return ExtractionError(code="refused")
            return self.raw

        self.extract.side_effect = extract
        lost, found = await asyncio.gather(
            self.workflow.ainvoke(self.draft, evidence=self.evidence),
            self.workflow.ainvoke(
                self.found, evidence=ExtractionInput(description="bag")
            ),
        )
        self.assertIsNone(lost.processing_error)
        self.assertIsNone(lost.editable.finder_info)
        self.assertEqual(found.processing_error.code, "refused")
        self.assertEqual(found.editable, self.found.editable)

    async def test_provider_receives_token_budget(self):
        workflow = self.build(max_output_tokens=180)
        await workflow.ainvoke(self.draft, evidence=self.evidence)
        self.extract.assert_awaited_once_with(self.evidence, max_output_tokens=180)

    async def test_validator_cannot_approve_with_blocking_issues(self):
        self.validate.return_value = {
            "can_approve": True,
            "issues": [
                {"field": "event_at", "code": "required", "message": "Missing."}
            ],
        }
        decision = await self.workflow.validate_report(self.draft.editable)
        self.assertFalse(decision.can_approve)
        self.assertEqual(decision.issues[0].code, "validation_unavailable")

    async def test_open_circuit_recovers_after_cooldown(self):
        self.extract.side_effect = [ConnectionError(), self.raw]
        workflow = self.build(max_attempts=1, failure_threshold=1, cooldown=0.01)
        failed = await workflow.ainvoke(self.draft, evidence=self.evidence)
        self.assertEqual(failed.processing_error.code, "provider")
        await asyncio.sleep(0.02)
        result = await workflow.ainvoke(self.draft, evidence=self.evidence)
        self.assertIsNone(result.processing_error)
        self.assertEqual(self.extract.await_count, 2)
