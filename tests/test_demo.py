import os
import runpy
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.main import create_app
from backend.schemas import ExtractionInput, SavedDraft
from backend.workflow.graph import ReportWorkflow, WorkflowNodes
from backend.workflow.normalizer import normalize_item
from backend.workflow.validator import validate_report
from deployment.demo.suggestions import suggest


class DemoIsolation(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, POSTGRES_DB="campus_demo",
            OPENAI_API_KEY="", AUTH0_ISSUER="", BLOB_READ_WRITE_TOKEN="", APP_DB_PASSWORD=""))

    def test_demo_entry_point_rejects_real_services(self):
        for name, value in (("POSTGRES_DB", "campus"), ("OPENAI_API_KEY", "configured"),
                            ("AUTH0_ISSUER", "configured"), ("BLOB_READ_WRITE_TOKEN", "configured")):
            with self.subTest(name=name), patch.dict(os.environ, {name: value}):
                with self.assertRaises(RuntimeError):
                    runpy.run_module("deployment.demo.api")

    def test_only_the_demo_uses_sample_accounts(self):
        demo = runpy.run_module("deployment.demo.api")["app"]
        with TestClient(demo) as sample, TestClient(create_app()) as normal:
            self.assertEqual(sample.get("/me").status_code, 401)
            self.assertEqual(sample.get("/me", headers={"Authorization": "Bearer other"}).status_code, 401)
            # Stop before opening any DB connection. The normal app still uses its own verifier.
            with patch("backend.database.connection._options", side_effect=PermissionError) as db:
                with patch("backend.database.connection._subject", side_effect=PermissionError) as verify:
                    for role in ("demo-campus", "demo-officer"):
                        headers = {"Authorization": f"Bearer {role}"}
                        self.assertEqual(sample.get("/me", headers=headers).status_code, 403)
                        db.assert_called_once_with(worker=False)
                        verify.assert_not_called()
                        self.assertEqual(normal.get("/me", headers=headers).status_code, 403)
                        verify.assert_called_once_with(role)
                        db.reset_mock()
                        verify.reset_mock()


class DemoSuggestions(unittest.IsolatedAsyncioTestCase):
    async def attributes(self, description):
        result = await suggest(ExtractionInput(description=description), max_output_tokens=512)
        return normalize_item(result.attributes).attributes

    async def test_pocket_suggestion_reaches_review_for_both_roles(self):
        workflow = ReportWorkflow(WorkflowNodes(suggest, normalize_item, validate_report))
        description = "i want a black bag with red side pocket"
        for kind in ("LOST", "FOUND"):
            with self.subTest(kind=kind):
                draft = SavedDraft(
                    report_id=uuid4(), revision_id=uuid4(), edit_version=1,
                    editable=dict(kind=kind, description=description, event_location="Library",
                                  event_at="2026-12-10T09:00:00Z",
                                  finder_info="Blue jacket" if kind == "FOUND" else None),
                )
                review = await workflow.ainvoke(draft, evidence=ExtractionInput(description=description))
                self.assertTrue(review.requires_save)
                self.assertTrue(review.can_approve)
                self.assertEqual(review.editable.attributes.model_dump(), {
                    "category": "bag", "color": "black", "brand": None,
                    "distinctive_features": "red side pocket",
                })

    async def test_location_before_item_and_counted_details(self):
        item = await self.attributes(
            "At the library, I found a blue backpack with two red side pockets and a black front zipper."
        )
        self.assertEqual((item.category, item.color), ("bag", "blue"))
        self.assertEqual(item.distinctive_features, "two red side pockets, black front zipper")

    async def test_attachment_color_does_not_become_the_primary_color(self):
        item = await self.attributes("Backpack with a red pocket on the left side")
        self.assertEqual(item.category, "bag")
        self.assertIsNone(item.color)
        self.assertEqual(item.distinctive_features, "red pocket on the left side")

    async def test_main_item_wins_over_contents_and_accessories(self):
        item = await self.attributes(
            "I lost a yellow Nike laptop bag with black straps, a broken zipper and headphones inside."
        )
        self.assertEqual((item.category, item.color, item.brand), ("bag", "yellow", "Nike"))
        self.assertEqual(item.distinctive_features, "black straps, broken zipper")

    async def test_product_and_multiple_details_without_private_text(self):
        item = await self.attributes(
            "Blue iPhone 15 Pro with a cracked screen and a white case. Contact Alex at 5551234567."
        )
        self.assertEqual((item.category, item.color), ("phone", "blue"))
        self.assertEqual(item.distinctive_features, "iPhone 15 Pro, cracked screen, white case")

    async def test_unknown_and_negated_details(self):
        item = await self.attributes("A bag without a red side pocket. Contact Alex at alex@example.com")
        self.assertIsNone(item.distinctive_features)
        self.assertIsNone(item.brand)
        self.assertIsNone(item.color)
