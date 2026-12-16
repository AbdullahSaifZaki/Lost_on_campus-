"""Run database cases only with the isolated test cluster described in README."""

import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.schemas import (
    ExtractionError,
    ExtractionResult,
    FieldIssue,
    NormalizationResult,
    ValidationResult,
)
from backend.services.reports import ReportAdapters
from backend.workflow.graph import WorkflowNodes
from tests.test_database import admin
from tests.test_graph import fixture


class BoundaryTests(unittest.TestCase):
    def test_api_rejects_missing_token_and_caller_controlled_privileges(self):
        with TestClient(create_app()) as client:
            self.assertEqual(client.post("/reports/drafts", json={}).status_code, 401)
            headers = {"Authorization": "Bearer bad", "Idempotency-Key": str(uuid4())}
            for field in ("actor_id", "role", "blob_key", "sensitivity", "approved_by"):
                request = {
                    "editable": fixture("lost_draft")["editable"],
                    field: "secret_value",
                }
                response = client.post("/reports/drafts", headers=headers, json=request)
                self.assertEqual(response.status_code, 422)
                self.assertNotIn("secret_value", response.text)

    def test_timestamp_returns_a_safe_field_issue(self):
        with TestClient(create_app()) as client:
            for value in ("bad", "2026-11-11T14:30", 0):
                response = client.post(
                    "/reports/drafts",
                    json={"editable": {"kind": "LOST", "event_at": value}},
                    headers={
                        "Authorization": "Bearer bad",
                        "Idempotency-Key": str(uuid4()),
                    },
                )
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json()["issues"][0]["field"], "event_at")


def validate(editable):
    fields = ["description", "event_at", "event_location"]
    if editable.kind == "FOUND":
        fields.append("finder_info")
    issues = [
        FieldIssue(field=field, code="required", message="Required field.")
        for field in fields
        if not getattr(editable, field)
    ]
    return ValidationResult(can_approve=not issues, issues=issues)


@unittest.skipUnless(
    os.getenv("LOC_DATABASE_TEST") == "1", "requires fresh test database"
)
class ReportsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if (
            admin("select count(*) from campus.users") != "0"
            and admin(
                "select count(*) from campus.users where auth0_sub not in ('alice','bob','officer','other')"
            )
            != "0"
        ):
            raise RuntimeError("Use an isolated test database")
        admin("""
            insert into campus.users(auth0_sub, role) values
              ('student','CAMPUS_USER'), ('stranger','CAMPUS_USER'),
              ('security','SECURITY_OFFICER'), ('second','SECURITY_OFFICER')
        """)
        cls.enterClassContext(
            patch.dict(
                os.environ,
                AUTH0_ISSUER="https://test.invalid/",
                AUTH0_AUDIENCE="campus-api",
            )
        )
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        keys = cls.enterClassContext(patch("backend.database.connection._keys"))
        keys.return_value.get_signing_key_from_jwt.return_value.key = key.public_key()
        cls.tokens = {
            sub: jwt.encode(
                {
                    "sub": sub,
                    "iss": "https://test.invalid/",
                    "aud": "campus-api",
                    "iat": int(time.time()),
                    "exp": int(time.time()) + 600,
                },
                key,
                algorithm="RS256",
            )
            for sub in ("student", "stranger", "security", "second")
        }

    def setUp(self):
        raw = ExtractionResult.model_validate(fixture("extraction_success"))
        self.extract = AsyncMock(return_value=raw)
        self.validator = Mock(side_effect=validate)
        self.nodes = WorkflowNodes(
            self.extract,
            lambda _raw: NormalizationResult(
                attributes=raw.attributes.model_copy(update={"category": "headphones"}),
                flags=[],
            ),
            self.validator,
        )
        self.adapters = ReportAdapters(
            permit_description=lambda description: (
                description
                if description == "Black headphones with a cracked hinge"
                else None
            ),
            embedding_text=lambda description, attributes: attributes.category,
        )
        self.client = self.enterContext(
            TestClient(create_app(self.nodes, adapters=self.adapters))
        )

    def headers(self, actor="student", key=None):
        return {
            "Authorization": f"Bearer {self.tokens[actor]}",
            "Idempotency-Key": str(key or uuid4()),
        }

    def create(self, actor="student", kind="LOST", key=None, **changes):
        fields = {**fixture("lost_draft")["editable"], "kind": kind, **changes}
        return self.client.post(
            "/reports/drafts",
            json={
                "editable": fields,
                "custody_location": "Security desk" if kind == "FOUND" else None,
            },
            headers=self.headers(actor, key),
        )

    def path(self, review):
        return f"/reports/{review['report_id']}/drafts/{review['revision_id']}"

    def save(self, review, actor="student", **changes):
        return self.client.put(
            self.path(review),
            headers=self.headers(actor),
            json={
                "edit_version": review["edit_version"],
                "editable": {**review["editable"], **changes},
            },
        )

    def approve(self, review, actor="student"):
        return self.client.post(
            self.path(review) + "/approve",
            headers=self.headers(actor),
            json={
                "edit_version": review["edit_version"],
                "editable": review["editable"],
            },
        )

    def jobs(self, review):
        from uuid import UUID

        revision = UUID(review["revision_id"])
        return admin(
            f"select status from campus.report_embeddings where revision_id='{revision}'"
        )

    def test_autosave_keeps_suggestions_separate_from_reviewed_values(self):
        initial = self.create().json()
        path = self.path(initial)

        def autosave(review):
            return self.client.put(
                path + "?preserve_attributes=true",
                headers=self.headers(),
                json={"edit_version": review["edit_version"], "editable": review["editable"]},
            )

        initial["editable"]["event_location"] = "Main entrance"
        saved = autosave(initial).json()
        self.assertIsNone(saved["editable"]["attributes"]["category"])
        self.assertEqual(saved["editable"]["event_location"], "Main entrance")
        self.assertEqual(autosave(initial).status_code, 409)
        review = self.client.post(path + "/review", headers=self.headers()).json()
        self.assertTrue(review["requires_save"])
        self.assertEqual(review["editable"]["attributes"]["category"], "headphones")
        manual = self.save(saved).json()
        self.assertEqual(autosave(manual).status_code, 200)
        review = self.client.post(path + "/review", headers=self.headers()).json()
        self.assertFalse(review["requires_save"])
        self.assertIsNone(review["editable"]["attributes"]["category"])

    def test_lost_review_save_and_competing_approvals(self):
        key = uuid4()
        review = self.create(key=key).json()
        self.assertEqual(review["editable"]["attributes"]["category"], "headphones")
        self.assertTrue(review["requires_save"])
        self.assertEqual(self.jobs(review), "")
        self.assertEqual(
            self.create(key=key).json()["revision_id"], review["revision_id"]
        )
        self.assertEqual(self.create(key=key, description="other").status_code, 409)
        self.assertEqual(self.approve(review).status_code, 409)
        saved = self.save(review).json()
        self.assertEqual(saved["edit_version"], 2)
        self.assertFalse(saved["requires_save"])
        self.assertEqual(self.jobs(saved), "")
        self.assertEqual(self.approve(review).status_code, 409)
        self.assertEqual(self.save(review).status_code, 409)
        with ThreadPoolExecutor(2) as pool:
            approvals = list(pool.map(self.approve, [saved, saved]))
        self.assertEqual([r.status_code for r in approvals], [200, 200])
        self.assertEqual(approvals[0].json(), approvals[1].json())
        self.assertEqual(approvals[0].json()["status"], "PENDING")
        self.assertEqual(self.jobs(saved), "PENDING")
        self.assertEqual(self.approve(saved).json(), approvals[0].json())

    def test_found_cannot_register_without_finder_then_can_approve(self):
        denied = self.create(kind="FOUND")
        self.assertEqual(denied.status_code, 403)
        review = self.create("security", "FOUND").json()
        self.assertEqual(review["issues"][0]["field"], "finder_info")
        invalid = self.save(review, "security").json()
        failed = self.approve(invalid, "security")
        self.assertEqual(failed.status_code, 422)
        self.assertEqual(failed.json()["issues"], invalid["issues"])
        self.assertEqual(self.jobs(invalid), "")
        saved = self.save(invalid, "security", finder_info="Restricted finder").json()
        self.assertEqual(self.approve(saved, "second").status_code, 404)
        accepted = self.approve(saved, "security")
        self.assertEqual(accepted.json()["status"], "HELD_BY_SECURITY")
        self.assertEqual(self.jobs(saved), "PENDING")
        self.assertNotIn("Restricted finder", accepted.text)
        self.assertNotIn("Restricted finder", str(self.extract.await_args_list))

    def test_recovery_preserves_committed_draft_and_allows_manual_approval(self):
        self.extract.return_value = ExtractionError(code="timeout")
        review = self.create().json()
        self.assertEqual(review["processing_error"]["code"], "timeout")
        self.assertEqual(self.jobs(review), "")
        retry = self.client.post(
            self.path(review) + "/review", headers=self.headers()
        ).json()
        self.assertEqual(retry["revision_id"], review["revision_id"])
        self.assertEqual(retry["edit_version"], review["edit_version"])
        saved = self.save(review, description="Manual item").json()
        self.assertEqual(self.approve(saved).status_code, 200)
        self.assertEqual(self.jobs(saved), "PENDING")

    def test_unauthorized_reopen_edit_or_approval_never_calls_nodes(self):
        review = self.create().json()
        self.extract.reset_mock()
        self.validator.reset_mock()
        for other in ("stranger", "security"):
            response = self.client.post(
                self.path(review) + "/review", headers=self.headers(other)
            )
            self.assertEqual(response.status_code, 404)
            self.assertEqual(self.save(review, other).status_code, 404)
            self.assertEqual(self.approve(review, other).status_code, 404)
        self.extract.assert_not_called()
        self.validator.assert_not_called()
        self.assertEqual(self.jobs(review), "")

    def test_recheck_blocks_an_unavailable_validator_after_review(self):
        review = self.create(description="No permission to send this").json()
        self.extract.assert_not_called()
        self.validator.side_effect = RuntimeError("internal")
        failed = self.approve(review)
        self.assertEqual(failed.status_code, 503)
        self.assertNotIn("internal", failed.text)
        self.assertEqual(self.jobs(review), "")
        self.validator.side_effect = validate
        self.assertEqual(self.approve(review).status_code, 200)

    def test_default_app_requires_correction_before_manual_approval(self):
        with (
            patch.dict(os.environ, OPENAI_API_KEY="", EXTRACTOR_MODEL=""),
            TestClient(create_app()) as client,
            patch.object(self, "client", client),
        ):
            review = self.create(event_location=None).json()
            self.assertFalse(review["can_approve"])
            self.assertEqual(review["issues"][0]["field"], "event_location")
            self.assertEqual(self.approve(review).status_code, 422)
            saved = self.save(review, event_location="Library").json()
            self.assertTrue(saved["can_approve"])
            self.assertEqual(self.approve(saved).status_code, 200)

    def test_manual_null_survives_retry_and_empty_nodes_block_approval(self):
        with TestClient(create_app(WorkflowNodes())) as client:
            review = self.create().json()
            attrs = {**review["editable"]["attributes"], "color": None}
            saved = self.save(review, attributes=attrs).json()
            retried = self.client.post(
                self.path(saved) + "/review", headers=self.headers()
            ).json()
            self.assertIsNone(retried["editable"]["attributes"]["color"])
            blocked = client.post(
                self.path(saved) + "/review", headers=self.headers()
            ).json()
            self.assertFalse(blocked["can_approve"])
            self.assertEqual(blocked["issues"][0]["code"], "validation_unavailable")

    def test_private_media_needs_clearance_and_sensitive_edits_stay_restricted(self):
        from backend.database.connection import app_transaction
        from backend.schemas import PrivatePhoto

        resolver = AsyncMock(
            return_value=PrivatePhoto(
                blob_key="private/photo",
                mime_type="image/png",
                size_bytes=5,
            )
        )
        reader = AsyncMock(return_value=b"image")
        adapters = ReportAdapters(
            resolve_photo=resolver,
            read_photo=reader,
            permit_description=lambda text: text,
        )
        with TestClient(create_app(self.nodes, adapters=adapters)) as client:
            fields = fixture("found_draft")["editable"]
            response = client.post(
                "/reports/drafts",
                json={
                    "editable": fields,
                    "custody_location": "Desk",
                    "photo_id": str(uuid4()),
                },
                headers=self.headers("security"),
            )
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("private/photo", response.text)
            reader.assert_not_called()
            self.assertIsNone(self.extract.await_args.args[0].image)
            draft = response.json()
            url = self.path(draft)
            for sensitivity in ("CLEARED", "SENSITIVE"):
                with app_transaction(self.tokens["security"]) as db:
                    db.execute(
                        "select classify_draft(%s,%s,%s,%s,%s)",
                        (
                            draft["report_id"],
                            draft["revision_id"],
                            draft["edit_version"],
                            sensitivity,
                            sensitivity,
                        ),
                    )
                self.extract.reset_mock()
                draft = client.post(
                    url + "/review", headers=self.headers("security")
                ).json()
                if sensitivity == "CLEARED":
                    self.assertEqual(
                        self.extract.await_args.args[0].image.data, b"image"
                    )
                    self.assertNotIn("private/photo", str(self.extract.await_args))
                    self.assertNotIn("Synthetic finder", str(self.extract.await_args))
                else:
                    self.extract.assert_not_called()
            self.assertEqual(self.save(draft, "security").status_code, 200)
            client.post(url + "/review", headers=self.headers("security"))
            self.extract.assert_not_called()
            reader.assert_awaited_once_with("private/photo")

    def test_broken_clearance_never_falls_back_to_raw_description(self):
        adapters = ReportAdapters(
            permit_description=Mock(side_effect=RuntimeError("secret"))
        )
        with TestClient(create_app(self.nodes, adapters=adapters)) as client:
            response = client.post(
                "/reports/drafts",
                headers=self.headers(),
                json={"editable": fixture("lost_draft")["editable"]},
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["processing_error"]["code"], "no_input")
            self.extract.assert_not_called()
            self.assertNotIn("secret", response.text)

    def test_failure_during_job_insert_rolls_back_and_can_be_retried(self):
        draft = self.create(description="manual").json()
        admin("""
            create function campus.test_failed_job() returns trigger language plpgsql as $$
            begin raise exception 'simulated worker issue' using errcode='23514'; end $$;
            create trigger fail_job before insert on campus.report_embeddings
            for each row execute function campus.test_failed_job();
        """)
        try:
            result = self.approve(draft)
            self.assertEqual(result.status_code, 503)
            self.assertEqual(self.jobs(draft), "")
            self.assertEqual(
                self.client.post(
                    self.path(draft) + "/review", headers=self.headers()
                ).status_code,
                200,
            )
        finally:
            admin(
                "drop trigger fail_job on campus.report_embeddings; drop function campus.test_failed_job();"
            )
        self.assertEqual(self.approve(draft).status_code, 200)
        self.assertEqual(self.jobs(draft), "PENDING")

    def test_review_response_is_private_and_partial_replacements_are_rejected(self):
        response = self.create()
        self.assertEqual(response.headers.get("cache-control"), "no-store")
        draft = response.json()
        partial = self.client.put(
            self.path(draft),
            headers=self.headers(),
            json={"edit_version": draft["edit_version"], "editable": {"kind": "LOST"}},
        )
        self.assertEqual(partial.status_code, 422)
        self.assertEqual(self.save(draft).status_code, 200)

    def test_same_key_used_by_two_actors_is_isolated(self):
        key = uuid4()
        with ThreadPoolExecutor(2) as pool:
            reviews = list(pool.map(lambda _: self.create(key=key).json(), range(2)))
        self.assertEqual(reviews[0]["revision_id"], reviews[1]["revision_id"])
        other = self.create("stranger", key=key).json()
        self.assertNotEqual(reviews[0]["report_id"], other["report_id"])

    def test_missing_or_invalid_embedding_filter_never_sends_a_raw_description(self):
        review = self.create(description="manual").json()
        broken = ReportAdapters(embedding_text=Mock(side_effect=RuntimeError("secret")))
        with TestClient(create_app(self.nodes, adapters=broken)) as client:
            response = client.post(
                self.path(review) + "/approve",
                headers=self.headers(),
                json={
                    "edit_version": review["edit_version"],
                    "editable": review["editable"],
                },
            )
            self.assertEqual(response.status_code, 503)
            self.assertNotIn("secret", response.text)
            self.assertEqual(self.jobs(review), "")
            self.assertEqual(self.approve(review).status_code, 200)
