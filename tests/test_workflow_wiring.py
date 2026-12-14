"""Exercise the shipped application without calling a provider or database."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend.database.reports import Snapshot
from backend.main import app
from backend.schemas import ExtractionResult, SavedDraft
from tests.test_graph import fixture


class WorkflowWiringTests(unittest.TestCase):
    def setUp(self):
        draft = SavedDraft.model_validate(fixture("lost_draft"))
        self.path = f"/reports/{draft.report_id}/drafts/{draft.revision_id}/review"
        self.headers = {"Authorization": "Bearer test"}
        self.open_draft = self.enterContext(patch("backend.database.reports.open_draft"))
        self.read = self.enterContext(patch("backend.database.reports.read_revision"))
        self.snapshot = Snapshot(draft, "CLEARED", None, None, None)
        self.open_draft.return_value = self.read.return_value = self.snapshot
        self.factory = self.enterContext(patch("backend.main.create_openai_client"))

    def test_manual_review_validates_without_provider_configuration(self):
        for key, model in [("", "test-model"), ("test-key", ""), ("", "")]:
            with (
                self.subTest(key=key, model=model),
                patch.dict(os.environ, OPENAI_API_KEY=key, EXTRACTOR_MODEL=model),
                TestClient(app) as client,
            ):
                review = client.post(self.path, headers=self.headers).json()
                self.assertTrue(review["can_approve"])
                self.assertFalse(review["requires_save"])
                self.factory.assert_not_called()

    def test_only_cleared_text_reaches_extraction_then_normalization_and_validation(self):
        provider = self.factory.return_value.__aenter__.return_value
        provider.responses.parse = AsyncMock(
            return_value=SimpleNamespace(
                status="completed",
                output_parsed=ExtractionResult.model_validate(fixture("extraction_success")),
            )
        )
        with (
            patch.dict(os.environ, OPENAI_API_KEY="test-key", EXTRACTOR_MODEL="test-model"),
            TestClient(app) as client,
        ):
            for status in ("SENSITIVE", "UNCLASSIFIED"):
                saved = Snapshot(self.snapshot.draft, status, None, None, None)
                self.open_draft.return_value = self.read.return_value = saved
                result = client.post(self.path, headers=self.headers).json()
                self.assertFalse(result["requires_save"])
                provider.responses.parse.assert_not_awaited()

            self.open_draft.return_value = self.read.return_value = self.snapshot
            review = client.post(self.path, headers=self.headers).json()
            provider.responses.parse.assert_awaited_once()
            self.assertEqual(provider.responses.parse.await_args.kwargs["model"], "test-model")
            self.assertEqual(review["editable"]["attributes"]["category"], "headphones")
            self.assertTrue(review["requires_save"])
            self.assertTrue(review["can_approve"])
            self.assertIsNone(review["processing_error"])
        self.factory.return_value.__aexit__.assert_awaited_once()
