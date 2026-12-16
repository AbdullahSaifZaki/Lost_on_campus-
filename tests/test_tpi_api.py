"""Real D4 HTTP and SQL integration cases on a freshly installed cluster."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import unittest
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg

from backend.database.connection import app_transaction
from backend.main import create_app
from backend.schemas import Approval, ExtractionResult, Review
from backend.services.embeddings import embedding_text
from backend.services.reports import ReportAdapters
from backend.workflow.graph import WorkflowNodes
from backend.workflow.normalizer import normalize_item
from backend.workflow.validator import validate_report
from tests.d4.identity import Identities
from tests.test_database import admin, one

CREATE = "/reports/drafts"
DRAFT = "/reports/{report_id}/drafts/{revision_id}"
FIXTURES = Path(__file__).parent / "fixtures"
LOST = json.loads((FIXTURES / "lost_draft.json").read_text())["editable"]


async def extract(evidence, *, max_output_tokens):
    return ExtractionResult.model_validate_json((FIXTURES / "extraction_success.json").read_bytes())


def form(review):
    return {field: review[field] for field in ("edit_version", "editable")}


@unittest.skipUnless(os.getenv("D4_ISOLATED") == "1", "use tests/d4/run.py api or regression")
class CampusAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        admin("""
            insert into campus.users(auth0_sub, role, active) values
              ('d4-owner','CAMPUS_USER',true),('d4-guest','CAMPUS_USER',true),
              ('d4-staff','SECURITY_OFFICER',true),('d4-off','CAMPUS_USER',false);
        """)
        cls.accounts = Identities(cls.enterClassContext)
        cls.tokens = {name: cls.accounts.sign("d4-" + name)
                      for name in ("owner", "guest", "staff", "off")}
        nodes = WorkflowNodes(extract, normalize_item, validate_report)
        adapters = ReportAdapters(
            permit_description=lambda s: s if s == LOST["description"] else None,
            embedding_text=embedding_text,
        )
        cls.client = cls.enterClassContext(TestClient(create_app(nodes, adapters=adapters)))

    def headers(self, actor="owner", key=None):
        return {"Authorization": "Bearer " + self.tokens[actor],
                "Idempotency-Key": str(key or uuid4())}

    def check(self, response, code=200):
        self.assertEqual(response.status_code, code)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        return response.json()

    def create(self, actor="owner", **changes):
        found = actor == "staff"
        fields = {**LOST, "kind": "FOUND" if found else "LOST", **changes}
        body = {"editable": fields}
        if found:
            body["custody_location"] = "Desk"
        review = self.check(self.client.post(CREATE, json=body, headers=self.headers(actor)))
        Review.model_validate(review)
        return review

    def action(self, review, suffix="", actor="owner", code=200, body=None):
        path = DRAFT.format(**review) + suffix
        method = "POST" if suffix else "PUT"
        data = None if suffix == "/review" else (form(review) if body is None else body)
        reply = self.client.request(method, path, headers=self.headers(actor), json=data)
        result = self.check(reply, code)
        if code == 200:
            (Approval if suffix == "/approve" else Review).model_validate(result)
        return result

    def state(self, review, actor="owner"):
        with app_transaction(self.tokens[actor]) as db:
            return db.execute(
                "select status, edit_version from reports r join report_revisions v "
                "on r.id=v.report_id where r.id=%s and v.id=%s",
                (review["report_id"], review["revision_id"]),
            ).fetchone()

    def count(self):
        with app_transaction(self.tokens["owner"]) as db:
            return one(db, "select count(*) from reports")

    def test_021_create_loss(self):
        review = self.create()
        self.assertEqual(review["editable"]["attributes"]["category"], "headphones")
        self.assertTrue(review["requires_save"])
        self.assertTrue(review["can_approve"])
        self.assertEqual(self.state(review), ("AWAITING_APPROVAL", 1))

    def test_022_concurrent_create_and_conflict(self):
        before = self.count()
        headers = self.headers()
        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(
                lambda _: self.client.post(CREATE, headers=headers, json={"editable": LOST}), range(2)
            ))
        first, second = map(self.check, responses)
        self.assertEqual(first, second)
        changed = {"editable": {**LOST, "event_location": "Different"}}
        self.check(self.client.post(CREATE, headers=headers, json=changed), 409)
        self.assertEqual(self.count(), before + 1)

    def test_023_reject_missing_inputs(self):
        before = self.count()
        auth = self.headers()
        del auth["Idempotency-Key"]
        for headers, fields in ((auth, LOST), (self.headers(), {}),
                                (self.headers(), {**LOST, "description": "z" * 5001})):
            response = self.client.post(CREATE, json={"editable": fields}, headers=headers)
            self.assertTrue(self.check(response, 422)["issues"])
            self.assertNotIn("z" * 50, response.text)
        self.assertEqual(self.count(), before)

    def test_024_found_role_and_custody(self):
        body = {"editable": {**LOST, "kind": "FOUND"}}
        error = self.check(self.client.post(CREATE, json=body, headers=self.headers("staff")), 422)
        self.assertEqual(error["issues"][0]["field"], "custody_location")
        body["custody_location"] = "Desk"
        self.check(self.client.post(CREATE, json=body, headers=self.headers()), 403)

    def test_025_anonymous_operations(self):
        review = self.create()
        path = DRAFT.format(**review)
        for method, url, body in (("POST", CREATE, {"editable": LOST}),
                                  ("POST", path + "/review", None),
                                  ("PUT", path, form(review)),
                                  ("POST", path + "/approve", form(review))):
            with self.subTest(url=url):
                reply = self.client.request(method, url, json=body, headers={"Idempotency-Key": str(uuid4())})
                self.check(reply, 401)
                self.assertEqual(reply.headers["WWW-Authenticate"], "Bearer")
        self.assertEqual(self.state(review), ("AWAITING_APPROVAL", 1))

    def test_026_invalid_or_inactive_account(self):
        for token, code in ((self.accounts.sign("d4-owner", exp=1), 401),
                            (self.accounts.sign("d4-owner", aud="wrong"), 401),
                            (self.tokens["off"], 403)):
            headers = {**self.headers(), "Authorization": "Bearer " + token}
            self.check(self.client.post(CREATE, headers=headers, json={"editable": LOST}), code)

    def test_027_review_same_revision(self):
        review = self.create()
        self.assertEqual(self.action(review, "/review"), review)
        self.assertEqual(self.state(review), ("AWAITING_APPROVAL", 1))

    def test_028_foreign_and_missing_drafts(self):
        review = self.create()
        missing = {**review, "report_id": str(uuid4())}
        for suffix in ("/review", "", "/approve"):
            denied = self.action(review, suffix, "guest", 404)
            self.assertEqual(denied, self.action(missing, suffix, "owner", 404))
            self.assertEqual(denied, {"detail": "Draft not found."})

    def test_029_save_corrections(self):
        review = self.create()
        review["editable"]["event_location"] = "Studio"
        review["editable"]["attributes"]["color"] = None
        saved = self.action(review)
        self.assertEqual(saved["edit_version"], 2)
        reopened = self.action(saved, "/review")
        self.assertEqual(reopened["editable"], review["editable"])
        self.assertFalse(reopened["requires_save"])

    def test_030_concurrent_edit_version(self):
        first = self.create()
        saved = self.action(first)
        first["editable"]["event_location"] = "Other"
        self.action(first, code=409)
        self.assertEqual(self.action(saved, "/review")["editable"], saved["editable"])

    def test_031_invalid_replacement(self):
        review = self.create()
        partial = dict(review["editable"])
        del partial["finder_info"]
        for body in (dict(editable=partial, edit_version=1), {**form(review), "edit_version": 0}):
            self.assertTrue(self.action(review, code=422, body=body)["issues"])
        self.assertEqual(self.state(review), ("AWAITING_APPROVAL", 1))

    def test_032_approval_requires_save_and_is_idempotent(self):
        review = self.create()
        self.action(review, "/approve", code=409)
        saved = self.action(review)
        receipt = self.action(saved, "/approve")
        self.assertEqual(receipt["status"], "PENDING")
        self.assertEqual(self.action(saved, "/approve"), receipt)
        self.assertEqual(self.state(saved), ("PENDING", 2))
        self.assertEqual(admin("select count(*) from campus.report_embeddings "
                               f"where revision_id='{saved['revision_id']}'"), "1")

    def test_033_no_finder_no_registration(self):
        saved = self.action(self.create("staff"), actor="staff")
        error = self.action(saved, "/approve", "staff", 422)
        self.assertEqual(error["issues"][0]["field"], "finder_info")
        self.assertEqual(self.state(saved, "staff"), ("DRAFT", 2))
        self.assertEqual(admin("select count(*) from campus.report_embeddings "
                               f"where revision_id='{saved['revision_id']}'"), "0")

    def test_034_approve_found_with_audit(self):
        saved = self.action(self.create("staff", finder_info="Fixture"), actor="staff")
        receipt = self.action(saved, "/approve", "staff")
        self.assertEqual(receipt["status"], "HELD_BY_SECURITY")
        self.assertEqual(self.state(saved, "staff"), ("HELD_BY_SECURITY", 2))
        self.assertEqual(admin(f"""
            select count(*) from campus.audit_logs a cross join campus.report_embeddings e
            where a.resource_id='{saved["report_id"]}' and a.action='FOUND_REPORT_APPROVED'
              and e.revision_id='{saved["revision_id"]}' and e.input_text is not null
        """), "1")

    def test_035_closed_revision(self):
        saved = self.action(self.create())
        self.action(saved, "/approve")
        self.action(saved, "/review", code=409)
        self.action(saved, code=409)
        self.assertEqual(self.state(saved), ("PENDING", 2))

    def test_036_openapi_report_contract(self):
        schema = self.check(self.client.get("/openapi.json"))
        self.assertEqual(schema["info"]["title"], "Lost on Campus")
        expected = {CREATE: ("post", "CreateDraft", "Review"),
                    DRAFT: ("put", "ReviewedDraft", "Review"),
                    DRAFT + "/review": ("post", None, "Review"),
                    DRAFT + "/approve": ("post", "ReviewedDraft", "Approval")}
        operations = set()
        for route, (method, request, response) in expected.items():
            op = schema["paths"][route][method]
            operations.add(op["operationId"])
            self.assertIn({"HTTPBearer": []}, op["security"])
            for content, model in ((op.get("requestBody"), request), (op["responses"]["200"], response)):
                if model:
                    ref = content["content"]["application/json"]["schema"]["$ref"]
                    self.assertEqual(ref, "#/components/schemas/" + model)
                else:
                    self.assertIsNone(content)
        self.assertEqual(len(operations), 4)
        params = schema["paths"][CREATE]["post"]["parameters"]
        self.assertTrue(any(p["name"].lower() == "idempotency-key" and p["required"] for p in params))

    def test_037_openapi_method(self):
        reply = self.client.post("/openapi.json")
        self.check(reply, 405)
        self.assertIn("GET", reply.headers["allow"])

    def eligible(self):
        lost = self.action(self.create())
        found = self.action(self.create("staff", finder_info="Fixture"), actor="staff")
        self.action(lost, "/approve")
        self.action(found, "/approve", "staff")
        # Assignment has no route. Seed only these two jobs with identical fixture vectors.
        admin(f"""
            update campus.reports set assigned_officer_id=(
                select id from campus.users where auth0_sub='d4-staff')
                where id='{lost["report_id"]}';
            update campus.report_embeddings set status='READY',
                embedding=array_fill(1::real,array[1536])::vector
                where revision_id in ('{lost["revision_id"]}', '{found["revision_id"]}');
        """)
        args = lost["report_id"], found["report_id"], lost["revision_id"], found["revision_id"]
        with app_transaction(self.tokens["staff"]) as db:
            self.assertEqual(one(db, "select count(*) from rank_candidates(%s) "
                                 "where found_report_id=%s", *args[:2]), 1)
        return args

    def confirm(self, args, location="Shelf A"):
        with app_transaction(self.tokens["staff"]) as db:
            return one(db, "select decide_match(%s,%s,%s,%s,'CONFIRMED',%s)", *args, location)

    def test_038_location_and_duplicate(self):
        args = self.eligible()
        with self.assertRaises(psycopg.errors.CheckViolation):
            self.confirm(args, "  ")
        self.confirm(args)
        with self.assertRaisesRegex(psycopg.Error, "ineligible candidate"):
            self.confirm(args)
        with app_transaction(self.tokens["staff"]) as db:
            self.assertEqual(one(db, "select count(*) from match_decisions where lost_report_id=%s",
                                 args[0]), 1)
        with app_transaction(self.tokens["owner"]) as db:
            self.assertEqual(one(db, "select count(*) from notifications where report_id=%s",
                                 args[0]), 1)

    def test_039_alert_scope_and_read_state(self):
        args = self.eligible()
        self.confirm(args)
        query = "select collection_location, is_read from notifications where report_id=%s"
        with app_transaction(self.tokens["guest"]) as db:
            self.assertIsNone(db.execute(query, args[:1]).fetchone())
            self.assertEqual(db.execute("update notifications set is_read=true where report_id=%s",
                                        args[:1]).rowcount, 0)
        with app_transaction(self.tokens["owner"]) as db:
            self.assertEqual(db.execute(query, args[:1]).fetchone(), ("Shelf A", False))
            db.execute("update notifications set is_read=true where report_id=%s", args[:1])
        with app_transaction(self.tokens["owner"]) as db:
            self.assertEqual(db.execute(query, args[:1]).fetchone(), ("Shelf A", True))

    def test_040_verified_collection(self):
        args = self.eligible()
        pair = self.confirm(args)
        query = "select record_return(%s,%s,%s,'Exit')"
        for flags in ((True, False), (False, True)):
            with self.assertRaises(psycopg.errors.CheckViolation), app_transaction(self.tokens["staff"]) as db:
                one(db, query, pair, *flags)
        with app_transaction(self.tokens["staff"]) as db:
            receipt = one(db, query, pair, True, True)
            self.assertEqual(one(db, "select count(*) from reports where id in (%s,%s) "
                                 "and status='RETURNED'", *args[:2]), 2)
        with self.assertRaises(psycopg.errors.InsufficientPrivilege), app_transaction(self.tokens["staff"]) as db:
            one(db, query, pair, True, True)
        events = admin(f"select action from campus.audit_logs where resource_id='{receipt}' order by id")
        self.assertEqual(events.splitlines(), ["OWNERSHIP_VERIFIED", "ITEM_RETURNED"])

    def test_087_stale_decision(self):
        args = self.eligible()
        admin(f"update campus.report_embeddings set status='PENDING',embedding=null "
              f"where revision_id='{args[3]}'")
        with self.assertRaisesRegex(psycopg.Error, "ineligible candidate"):
            self.confirm(args)
        with app_transaction(self.tokens["staff"]) as db:
            rows = db.execute("select status from reports where id in (%s,%s)", args[:2]).fetchall()
            self.assertCountEqual(rows, [("PENDING",), ("HELD_BY_SECURITY",)])
        with app_transaction(self.tokens["owner"]) as db:
            self.assertEqual(one(db, "select count(*) from notifications where report_id=%s", args[0]), 0)

    def test_088_move_item(self):
        found = self.action(self.create("staff", finder_info="Fixture"), actor="staff")
        report = self.action(found, "/approve", "staff")["report_id"]
        with app_transaction(self.tokens["staff"]) as db:
            one(db, "select move_item(%s,'Cabinet')", report)
        with self.assertRaises(psycopg.errors.InsufficientPrivilege), app_transaction(self.tokens["guest"]) as db:
            one(db, "select move_item(%s,'Other')", report)
        with app_transaction(self.tokens["staff"]) as db:
            self.assertEqual(one(db, "select custody_location from reports where id=%s", report), "Cabinet")
        self.assertIn("LOCATION_UPDATED", admin(f"select action from campus.audit_logs where resource_id='{report}'"))

    def test_089_missing_storage(self):
        before = self.count()
        body = {"editable": LOST, "photo_id": str(uuid4())}
        self.check(self.client.post(CREATE, headers=self.headers(), json=body), 403)
        self.assertEqual(self.count(), before)

    def test_090_oversized_credential(self):
        headers = {**self.headers(), "Authorization": "Bearer " + "x" * 16385}
        reply = self.client.post(CREATE, headers=headers, json={"editable": LOST})
        self.check(reply, 401)
        self.assertEqual(reply.headers["WWW-Authenticate"], "Bearer")

    def request(self, method, path, actor="owner", code=200, **data):
        headers = self.headers(actor) if actor else {}
        reply = self.client.request(method, path, headers=headers, json=data or None)
        if code == 401:
            self.assertEqual(reply.headers["WWW-Authenticate"], "Bearer")
        return self.check(reply, code)

    def approved(self):
        saved = self.action(self.create())
        self.action(saved, "/approve")
        return saved, "/reports/" + saved["report_id"]

    def pair(self):
        return dict(zip(("lost_report_id", "found_report_id", "lost_revision_id",
                         "found_revision_id"), self.eligible(), strict=True))

    def decide(self, pair, actor="staff", code=201, **changes):
        body = dict(pair, decision="CONFIRMED", collection_location="Shelf A")
        return self.request("POST", "/matches", actor, code, **(body | changes))

    def alerts(self, pair, actor="owner", query=""):
        items = self.request("GET", "/notifications" + query, actor)
        return [a for a in items if a["report_id"] == pair["lost_report_id"]]

    def pickup(self, match_id, actor="staff", code=200, **changes):
        body = dict(ownership_verified=True, handed_over=True, handover_location="Exit")
        return self.request("PUT", f"/matches/{match_id}/return", actor, code, **(body | changes))

    def test_091_owner_detail(self):
        saved, path = self.approved()
        report = self.request("GET", path)
        self.assertEqual(report["report_id"], saved["report_id"])
        self.assertEqual(report["approved_revision_id"], saved["revision_id"])
        self.assertEqual(report["approved"]["editable"], saved["editable"])
        self.assertEqual(report["status"], "PENDING")
        self.assertIsNone(report["draft"])

    def test_092_hidden_detail(self):
        _, path = self.approved()
        denied = self.request("GET", path, "guest", 404)
        self.assertEqual(denied, self.request("GET", f"/reports/{uuid4()}", code=404))
        self.request("GET", path, None, 401)

    def test_093_ranked_revisions(self):
        pair = self.pair()
        rows = self.request("GET", f"/reports/{pair['lost_report_id']}/candidates", "staff")
        scores = [r["similarity_score"] for r in rows]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertTrue(all(score >= 0.7 for score in scores))
        self.assertLessEqual(len(rows), 20)
        row, = [r for r in rows if r["found_report_id"] == pair["found_report_id"]]
        self.assertAlmostEqual(row.pop("similarity_score"), 1.0, places=5)
        self.assertEqual(row, pair)

    def test_094_ineligible_loss(self):
        pair = self.pair()
        path = f"/reports/{pair['lost_report_id']}/candidates"
        self.request("GET", f"/reports/{uuid4()}/candidates", "staff", 404)
        self.request("GET", path, code=403)
        self.decide(pair)
        self.request("GET", path, "staff", 409)

    def test_095_confirm_pair(self):
        pair = self.pair()
        result = self.decide(pair)
        self.assertEqual({key: result[key] for key in pair}, pair)
        self.assertEqual(result["decision"], "CONFIRMED")
        lost = self.request("GET", "/reports/" + pair["lost_report_id"])
        found = self.request("GET", "/reports/" + pair["found_report_id"], "staff")
        self.assertEqual(lost["status"], "FOUND")
        self.assertEqual(lost["collection_location"], "Shelf A")
        self.assertNotIn(pair["found_report_id"], str(lost))
        self.assertEqual(found["status"], "READY_FOR_COLLECTION")

    def test_096_reject_pair(self):
        pair = self.pair()
        result = self.request("POST", "/matches", "staff", 201, **pair, decision="REJECTED")
        self.assertEqual(result["decision"], "REJECTED")
        path = "/reports/" + pair["lost_report_id"]
        rows = self.request("GET", path + "/candidates", "staff")
        self.assertNotIn(pair["found_report_id"], [r["found_report_id"] for r in rows])
        self.assertEqual(self.request("GET", path)["status"], "PENDING")
        self.assertEqual(self.alerts(pair), [])

    def test_097_invalid_decisions(self):
        pair = self.pair()
        self.decide(pair, code=409, lost_revision_id=str(uuid4()))
        self.decide(pair, "owner", 403)
        self.decide(pair, code=422, similarity_score=1.0)
        self.decide(pair, code=422, collection_location=" ")
        self.assertEqual(self.request("GET", "/reports/" + pair["lost_report_id"])["status"], "PENDING")
        self.assertEqual(self.alerts(pair), [])

    def test_098_parallel_confirmation(self):
        pair = self.pair()
        body = dict(pair, decision="CONFIRMED", collection_location="Desk")
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(
                lambda _: self.client.post("/matches", headers=self.headers("staff"), json=body), range(2)
            ))
        self.assertCountEqual([r.status_code for r in results], [201, 409])
        with app_transaction(self.tokens["staff"]) as db:
            self.assertEqual(one(db, "select count(*) from match_decisions where lost_report_id=%s",
                                 pair["lost_report_id"]), 1)
        self.assertEqual(len(self.alerts(pair)), 1)

    def test_099_alert_privacy(self):
        pair = self.pair()
        self.decide(pair)
        alert, = self.alerts(pair)
        self.assertEqual(set(alert), {"id", "report_id", "type", "message", "collection_location",
                                     "is_read", "created_at"})
        self.assertEqual(alert["collection_location"], "Shelf A")
        self.assertFalse(alert["is_read"])
        self.assertNotIn(pair["found_report_id"], str(alert))
        self.assertNotIn("Fixture", str(alert))
        self.assertEqual(self.alerts(pair, "guest"), [])

    def test_100_mark_read(self):
        pair = self.pair()
        self.decide(pair)
        unread = "?unread_only=true"
        alert, = self.alerts(pair, query=unread)
        path = "/notifications/" + alert["id"] + "/read"
        self.request("PUT", path, "guest", 404)
        self.assertEqual(self.alerts(pair, query=unread), [alert])
        for _ in range(2):
            self.assertTrue(self.request("PUT", path)["is_read"])
        self.assertEqual(self.alerts(pair, query=unread), [])
        self.assertEqual(self.alerts(pair), [dict(alert, is_read=True)])

    def test_101_required_proof(self):
        match = self.decide(self.pair())["match_id"]
        path = "/matches/" + match
        self.request("PUT", path + "/return", "staff", 422,
                     ownership_verified=True, handover_location="Exit")
        for fields in (dict(ownership_verified=False), dict(handed_over=False),
                       dict(ownership_verified=1), dict(handover_location=" ")):
            self.assertTrue(self.pickup(match, code=422, **fields)["issues"])
        self.assertIsNone(self.request("GET", path, "staff")["returned_at"])

    def test_102_denied_return(self):
        self.pickup(uuid4(), code=404)
        match = self.request("POST", "/matches", "staff", 201, **self.pair(), decision="REJECTED")
        self.pickup(match["match_id"], "owner", 403)
        self.pickup(match["match_id"], code=409)
        self.assertIsNone(self.request("GET", "/matches/" + match["match_id"], "staff")["returned_at"])

    def test_103_receipt_and_audit(self):
        pair = self.pair()
        match = self.decide(pair)["match_id"]
        receipt = self.pickup(match)
        self.assertEqual(receipt["match_id"], match)
        self.assertEqual(receipt["handover_location"], "Exit")
        self.assertTrue(receipt["return_id"] and receipt["returned_at"])
        self.assertEqual(self.pickup(match), receipt)
        self.pickup(match, code=409, handover_location="Different")
        for kind, actor in (("lost", "owner"), ("found", "staff")):
            path = "/reports/" + pair[kind + "_report_id"]
            self.assertEqual(self.request("GET", path, actor)["status"], "RETURNED")
            events = self.request("GET", path + "/activity", "staff")
            for action in ("MATCH_CONFIRMED", "OWNERSHIP_VERIFIED", "ITEM_RETURNED"):
                self.assertEqual([e["action"] for e in events].count(action), 1)

    def test_104_all_bearer_challenges(self):
        paths = self.check(self.client.get("/openapi.json"))["paths"]
        self.assertEqual(len(paths), 21)
        responses = {}
        for template, methods in paths.items():
            url = template.format(**{k + "_id": uuid4() for k in
                                     ("report", "revision", "match", "notification")})
            for method, operation in methods.items():
                with self.subTest(method=method, path=template):
                    self.assertEqual(operation["security"], [{"HTTPBearer": []}])
                    reply = self.client.request(method, url)
                    self.check(reply, 401)
                    self.assertEqual(reply.headers["WWW-Authenticate"], "Bearer")
                    responses[method.upper() + " " + template] = reply.status_code
        self.assertEqual(len(responses), 22)
        if os.environ.get("D4_MODE") == "api":
            with (Path(os.environ["D4_OUT"]) / "routes.json").open("x", encoding="utf8") as out:
                json.dump(responses, out, indent=2, sort_keys=True)
                out.write("\n")

    def test_105_returned_loss_locked(self):
        pair = self.pair()
        self.pickup(self.decide(pair)["match_id"])
        path = "/reports/" + pair["lost_report_id"]
        self.request("POST", path + "/drafts", code=403, approved_revision_id=pair["lost_revision_id"])
        row = self.request("GET", path)
        self.assertEqual(row["approved_revision_id"], pair["lost_revision_id"])
        self.assertEqual(row["status"], "RETURNED")
        self.assertIsNone(row["draft"])
