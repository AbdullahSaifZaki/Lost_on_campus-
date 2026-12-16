"""HTTP workflows on the isolated cluster. No live storage, AI or identity calls."""

import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from PIL import Image
from vercel import blob

from backend.database.embedding_worker import process_one
from backend.main import create_app
from backend.services.embeddings import EmbeddingSettings
from tests.test_database import admin


class Routes(unittest.TestCase):
    def test_authenticated_openapi(self):
        with TestClient(create_app()) as client:
            for path, methods in client.get("/openapi.json").json()["paths"].items():
                for method, operation in methods.items():
                    with self.subTest(path=path, method=method):
                        self.assertEqual(operation["security"], [{"HTTPBearer": []}])
                        self.assertEqual(client.request(method, path).status_code, 401)


@unittest.skipUnless(
    os.getenv("LOC_DATABASE_TEST") == "1", "requires isolated PostgreSQL"
)
class Tracking(unittest.TestCase):
    def setUp(self):
        self.user, self.guard, self.other, self.second = [uuid4().hex for _ in range(4)]
        admin(f"""insert into campus.users(auth0_sub,role) values
            ('{self.user}','CAMPUS_USER'),('{self.guard}','SECURITY_OFFICER'),
            ('{self.other}','CAMPUS_USER'),('{self.second}','SECURITY_OFFICER')""")
        self.enterContext(
            patch("backend.database.connection._subject", side_effect=lambda sub: sub)
        )
        self.enterContext(patch.dict(os.environ, OPENAI_API_KEY="", EXTRACTOR_MODEL=""))
        self.client = self.enterContext(TestClient(create_app()))

    def call(self, method, path, actor=None, status=200, **kwargs):
        response = self.client.request(
            method,
            path,
            headers={
                "Authorization": f"Bearer {actor or self.user}",
                "Idempotency-Key": str(uuid4()),
            },
            **kwargs,
        )
        self.assertEqual(
            response.status_code, status, (method, path, response.text[:300])
        )
        self.assertEqual(response.headers["cache-control"], "no-store")
        return (
            response.json()
            if response.headers.get("content-type") == "application/json"
            else response.content
        )

    def create(self, found=False, photo_id=None):
        fields = {
            "kind": "FOUND" if found else "LOST",
            "description": "Blue bag",
            "event_at": "2026-12-10T12:00:00Z",
            "event_location": "Library",
        }
        body = {"editable": fields, "photo_id": photo_id}
        if found:
            fields["finder_info"] = "Private finder"
            body["custody_location"] = "Desk"
        draft = self.call(
            "POST", "/reports/drafts", self.guard if found else self.user, json=body
        )
        if not found:
            admin(f"""update campus.reports set assigned_officer_id=(
                select id from campus.users where auth0_sub='{self.guard}')
                where id='{UUID(draft["report_id"])}'""")
        return draft

    def approve(self, draft, actor=None):
        path = f"/reports/{draft['report_id']}/drafts/{draft['revision_id']}/approve"
        return self.call(
            "POST",
            path,
            actor,
            json={k: draft[k] for k in ("editable", "edit_version")},
        )

    def test_delete_only_own_unresolved_loss(self):
        item = self.create(True)
        self.call("DELETE", "/reports/" + item["report_id"], self.guard, 404)
        for approved in (False, True):
            draft = self.create()
            path = "/reports/" + draft["report_id"]
            if approved:
                self.approve(draft)
                draft = self.call(
                    "POST", path + "/drafts",
                    json={"approved_revision_id": draft["revision_id"]},
                )
            self.call("DELETE", path, self.other, 404)
            self.call("DELETE", path, self.guard, 404)
            self.call("GET", path, self.guard)
            self.assertEqual(self.call("DELETE", path, status=204), b"")
            self.call("DELETE", path, status=404)
            self.call("GET", path, status=404)
            self.call("GET", path, self.guard, 404)
            self.call("GET", path + "/candidates", self.guard, 404)
            self.call("POST", path + "/drafts/" + draft["revision_id"] + "/review", status=404)
            self.assertEqual(self.call("GET", "/reports?q=Blue"), [])
            self.assertEqual(self.call("GET", "/reports?kind=LOST", self.guard), [])
            self.assertEqual(
                admin(f"select count(*) from campus.audit_logs where resource_id='{draft['report_id']}' "
                      "and action='LOST_REPORT_DELETED'"),
                "1",
            )

    def test_pool_reuses_one_connection_without_sharing_identity(self):
        # Keep the same session across success, rollback, and a change of actor.
        pool = self.client.app.state.db_pool
        first = self.call("GET", "/me")
        self.call("GET", "/me", uuid4().hex, 403)
        other = self.call("GET", "/me", self.guard)
        self.assertNotEqual(first["id"], other["id"])
        self.assertEqual(other["role"], "SECURITY_OFFICER")
        self.assertEqual(self.call("GET", "/me"), first)
        self.assertEqual(pool.get_stats()["connections_num"], 1)

    def test_burst_queues_within_database_budget(self):
        actors = [self.user, self.guard] * 25
        with ThreadPoolExecutor(max_workers=50) as workers:
            responses = list(
                workers.map(lambda actor: self.call("GET", "/me", actor), actors)
            )
        self.assertEqual(
            [r["role"] for r in responses], ["CAMPUS_USER", "SECURITY_OFFICER"] * 25
        )
        stats = self.client.app.state.db_pool.get_stats()
        self.assertLessEqual(stats["connections_num"], 8)
        self.assertEqual(stats.get("requests_errors", 0), 0)

    def test_review_matching_notification_and_collection(self):
        lost, item, reject = self.create(), self.create(True), self.create(True)
        lp, fp = "/reports/" + lost["report_id"], "/reports/" + item["report_id"]
        self.approve(lost)
        self.approve(item, self.guard)
        self.approve(reject, self.guard)
        self.assertEqual(self.call("GET", lp + "/candidates", self.guard), [])
        self.call("GET", lp + "/candidates", status=403)
        self.call("GET", lp + "/candidates", self.second, 404)
        self.call(
            "PUT",
            fp + "/custody",
            self.second,
            403,
            json={"custody_location": "Locker"},
        )
        self.assertEqual(
            self.call(
                "PUT", fp + "/custody", self.guard, json={"custody_location": "Locker"}
            )["custody_location"],
            "Locker",
        )
        self.call(
            "PUT", fp + "/custody", self.guard, 422, json={"custody_location": " "}
        )
        self.assertEqual(self.call("GET", "/notifications"), [])
        # Prioritize only this case's jobs in the disposable test queue.
        for draft in (lost, item, reject):
            admin(f"""update campus.report_embeddings set next_attempt_at='epoch'
                       where revision_id='{UUID(draft["revision_id"])}'""")
        for _ in range(3):
            self.assertEqual(
                process_one(
                    lambda text, s: [1.0] + [0.0] * (s.dimensions - 1),
                    EmbeddingSettings(),
                ),
                "recorded",
            )
        pairs = self.call("GET", lp + "/candidates", self.guard)
        self.assertEqual(len(pairs), 2)
        for pair in pairs:
            pair.pop("similarity_score")
        yes, no = sorted(pairs, key=lambda p: p["found_report_id"] != item["report_id"])
        refusal = self.call(
            "POST", "/matches", self.guard, 201, json=dict(no, decision="REJECTED")
        )
        self.assertEqual(len(self.call("GET", lp + "/candidates", self.guard)), 1)
        self.assertEqual(self.call("GET", lp)["status"], "PENDING")
        self.assertEqual(self.call("GET", "/notifications"), [])
        decision = dict(yes, decision="CONFIRMED")
        self.call("POST", "/matches", self.guard, 422, json=decision)
        decision["collection_location"] = "Main entrance"
        self.call(
            "POST",
            "/matches",
            self.guard,
            409,
            json=dict(decision, lost_revision_id=str(uuid4())),
        )
        self.call("POST", "/matches", self.user, 403, json=decision)
        self.call("POST", "/matches", self.second, 409, json=decision)
        match = self.call("POST", "/matches", self.guard, 201, json=decision)
        self.call("POST", "/matches", self.guard, 409, json=decision)
        mp = "/matches/" + match["match_id"]
        self.call("GET", mp, self.second, 404)
        self.call("GET", mp, self.user, 403)
        self.assertEqual(
            self.call("GET", mp, self.guard)["found"]["editable"]["finder_info"],
            "Private finder",
        )
        self.assertEqual(
            self.call(
                "GET",
                "/matches?decision=CONFIRMED&report_id=" + lost["report_id"],
                self.guard,
            ),
            [match],
        )
        mine = self.call("GET", lp)
        self.assertEqual(mine["status"], "FOUND")
        self.call("DELETE", lp, status=409)
        self.assertEqual(mine["collection_location"], "Main entrance")
        self.assertNotIn("Private finder", str(mine))
        self.assertNotIn(item["report_id"], str(mine))
        self.call("GET", fp, status=404)
        (alert,) = self.call("GET", "/notifications?unread_only=true")
        self.assertEqual(alert["collection_location"], "Main entrance")
        read = "/notifications/" + alert["id"] + "/read"
        self.call("PUT", read, self.other, 404)
        self.assertTrue(self.call("PUT", read)["is_read"])
        self.assertEqual(self.call("GET", "/notifications?unread_only=true"), [])
        self.assertEqual(len(self.call("GET", "/notifications")), 1)
        handover = {
            "ownership_verified": True,
            "handed_over": True,
            "handover_location": "Desk 2",
        }
        self.call(
            "PUT",
            "/matches/" + refusal["match_id"] + "/return",
            self.guard,
            409,
            json=handover,
        )
        self.call("PUT", mp + "/return", self.user, 403, json=handover)
        self.call("PUT", mp + "/return", self.second, 404, json=handover)
        for change in [
            {"ownership_verified": False},
            {"handed_over": False},
            {"handed_over": 1},
        ]:
            self.call("PUT", mp + "/return", self.guard, 422, json=handover | change)
            self.assertEqual(
                self.call("GET", fp, self.guard)["status"], "READY_FOR_COLLECTION"
            )
        with ThreadPoolExecutor(2) as pool:
            receipt, concurrent = pool.map(
                lambda _: self.call("PUT", mp + "/return", self.guard, json=handover),
                range(2),
            )
        self.assertEqual(concurrent, receipt)
        self.assertEqual(
            self.call("PUT", mp + "/return", self.guard, json=handover), receipt
        )
        self.call(
            "PUT",
            mp + "/return",
            self.guard,
            409,
            json=dict(handover, handover_location="X"),
        )
        self.assertEqual(self.call("GET", lp)["status"], "RETURNED")
        self.call("DELETE", lp, status=409)
        self.assertEqual(self.call("GET", fp, self.guard)["custody_location"], "Desk 2")
        self.call(
            "POST",
            fp + "/drafts",
            self.guard,
            403,
            json={"approved_revision_id": item["revision_id"]},
        )
        self.call("GET", fp + "/activity", self.user, 403)
        actions = [x["action"] for x in self.call("GET", fp + "/activity", self.guard)]
        self.assertEqual(actions.count("ITEM_RETURNED"), 1)
        self.assertTrue(
            {
                "MATCH_CONFIRMED",
                "OWNERSHIP_VERIFIED",
                "LOCATION_UPDATED",
                "FOUND_REPORT_APPROVED",
            }
            <= set(actions)
        )

    def test_roles_dashboard_correction_and_retry(self):
        self.assertEqual(self.call("GET", "/me")["role"], "CAMPUS_USER")
        self.assertEqual(
            self.call("GET", "/me", self.guard)["role"], "SECURITY_OFFICER"
        )
        self.call("GET", "/me", "unknown", 403)
        self.assertIn("bag", self.call("GET", "/reports/options")["categories"])
        lost = self.create()
        path = "/reports/" + lost["report_id"]
        self.assertEqual(self.call("GET", "/reports?kind=FOUND"), [])
        self.assertEqual(self.call("GET", "/reports", self.other), [])
        self.assertEqual(
            self.call("GET", "/reports?status=AWAITING_APPROVAL&q=LIBRARY&limit=1")[0][
                "draft_revision_id"
            ],
            lost["revision_id"],
        )
        self.assertEqual(self.call("GET", "/reports?offset=1"), [])
        self.call("GET", "/reports?limit=500", status=422)
        self.call("GET", path, self.other, 404)
        self.approve(lost)
        body = {"approved_revision_id": lost["revision_id"]}
        for actor in (self.other, self.guard):
            self.call("POST", path + "/drafts", actor, 403, json=body)
        correction = self.call("POST", path + "/drafts", json=body)
        self.assertEqual(self.call("POST", path + "/drafts", json=body), correction)
        self.assertNotEqual(correction["revision_id"], lost["revision_id"])
        correction["editable"]["description"] = "Red bag"
        saved = self.call(
            "PUT",
            path + "/drafts/" + correction["revision_id"],
            json={
                "edit_version": correction["edit_version"],
                "editable": correction["editable"],
            },
        )
        self.assertEqual(self.call("GET", path)["description"], "Blue bag")
        self.approve(saved)
        self.assertEqual(self.call("GET", path)["description"], "Red bag")
        self.call("POST", path + "/drafts", status=409, json=body)
        retry = path + "/revisions/" + saved["revision_id"] + "/embedding/retry"
        self.call("POST", retry, self.guard, 409)
        admin(f"""update campus.report_embeddings set status='FAILED',error_code='INVALID_VECTOR'
                  where revision_id='{UUID(saved["revision_id"])}'""")
        self.call("POST", retry, self.user, 403)
        self.call("POST", retry, self.second, 403)
        self.assertEqual(
            self.call("POST", retry, self.guard, 202)["embedding_status"], "PENDING"
        )

    def test_found_correction_preserves_private_fields(self):
        item = self.create(True)
        self.approve(item, self.guard)
        path = "/reports/" + item["report_id"]
        base = {"approved_revision_id": item["revision_id"]}
        self.call("POST", path + "/drafts", self.second, 403, json=base)
        correction = self.call("POST", path + "/drafts", self.guard, json=base)
        fields = correction["editable"]
        self.assertEqual(fields["finder_info"], "Private finder")
        fields["event_location"] = "Outside library"
        saved = self.call(
            "PUT",
            path + "/drafts/" + correction["revision_id"],
            self.guard,
            json={"editable": fields, "edit_version": correction["edit_version"]},
        )
        self.approve(saved, self.guard)
        record = self.call("GET", path, self.guard)
        self.assertIsNone(record["draft"])
        self.assertEqual(record["approved"]["editable"], fields)
        self.assertEqual(record["custody_location"], "Desk")
        self.call("GET", path, self.user, 404)

    def test_private_photo_and_versioned_classification(self):
        data = BytesIO()
        Image.new("RGB", (10, 10), "blue").save(data, "PNG")
        self.call(
            "POST",
            "/photos",
            status=415,
            files={"file": ("bad", "broken", "image/jpeg")},
        )
        self.call(
            "POST",
            "/photos",
            status=415,
            files={"file": ("bad", data.getvalue(), "image/jpeg")},
        )
        put = self.enterContext(patch.object(blob, "put_blob"))
        head = self.enterContext(patch.object(blob, "head_blob"))
        get = self.enterContext(patch.object(blob, "get_blob"))
        upload = self.call(
            "POST",
            "/photos",
            status=201,
            files={"file": ("test.png", data.getvalue() + b"private", "image/png")},
        )
        key, content = put.await_args.args
        self.assertEqual(put.await_args.kwargs["access"], "private")
        self.assertNotIn(b"private", content)
        self.assertNotIn(key, str(upload))
        head.return_value = SimpleNamespace(
            pathname=key, size=len(content), content_type="image/jpeg"
        )
        get.return_value = SimpleNamespace(body=content)
        self.call(
            "POST",
            "/reports/drafts",
            self.other,
            403,
            json={"editable": {"kind": "LOST"}, **upload},
        )
        lost = self.create(photo_id=upload["photo_id"])
        self.assertNotIn(key, str(lost))
        path = "/reports/" + lost["report_id"]
        photo = path + "/revisions/" + lost["revision_id"] + "/photo"
        classify = path + "/drafts/" + lost["revision_id"] + "/classification"
        self.call("GET", photo, status=404)
        self.call("GET", photo, self.second, 404)
        get.assert_not_awaited()
        self.assertEqual(self.call("GET", photo, self.guard), content)
        body = {
            "edit_version": 1,
            "sensitivity": "SENSITIVE",
            "photo_sensitivity": "SENSITIVE",
        }
        self.call("PUT", classify, status=403, json=body)
        self.call("PUT", classify, self.second, 403, json=body)
        self.call("PUT", classify, self.guard, json=body)
        self.call("PUT", classify, self.guard, 409, json=body)
        self.call("GET", photo, status=404)
        clean = self.call(
            "PUT",
            classify,
            self.guard,
            json={
                "edit_version": 2,
                "sensitivity": "CLEARED",
                "photo_sensitivity": "CLEARED",
            },
        )
        self.assertEqual(self.call("GET", photo), content)
        self.assertEqual(get.await_args.kwargs["access"], "private")
        self.call("GET", photo, self.other, 404)
        self.approve(clean)
        edit = self.call(
            "POST", path + "/drafts", json={"approved_revision_id": lost["revision_id"]}
        )
        self.assertEqual(
            self.call("GET", path + "/revisions/" + edit["revision_id"] + "/photo"),
            content,
        )
