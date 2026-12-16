"""Campus and officer regressions. Run via tests/run_integration.py --browser on a fresh cluster."""

import json
import os
import socket
import time
import unittest
from threading import Thread
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import uvicorn
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import expect, sync_playwright

from backend.main import create_app
from backend.schemas import ExtractionResult, ItemAttributes
from backend.services.embeddings import embedding_text
from backend.services.reports import ReportAdapters
from backend.workflow.graph import WorkflowNodes
from backend.workflow.normalizer import normalize_item
from backend.workflow.validator import validate_report
from tests.d4.identity import Identities
from tests.test_database import admin


@unittest.skipUnless(
    os.getenv("LOC_TEST_SOCKET") or (
        os.getenv("D4_ISOLATED") == "1" and os.getenv("D4_MODE") == "browser"
    ),
    "requires a disposable browser test database",
)
class Dashboard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        identities = Identities(cls.enterClassContext)
        cls.token = identities.sign("browser-officer")
        cls.owner = identities.sign("browser-owner")
        admin("""
            insert into campus.users(auth0_sub,role) values
              ('browser-officer','SECURITY_OFFICER'),('browser-owner','CAMPUS_USER');
        """)
        async def suggest(evidence, *, max_output_tokens):
            return ExtractionResult(
                attributes=ItemAttributes(
                    category="headphones", color=None, brand=None, distinctive_features=None
                ),
                suggested_is_sensitive=False,
                suggested_has_sensitive_info=None,
            )

        app = create_app(
            WorkflowNodes(suggest, normalize_item, validate_report),
            adapters=ReportAdapters(
                permit_description=lambda text: text if text == "Red headphones" else None,
                embedding_text=embedding_text,
            ),
        )
        app.mount("/", StaticFiles(directory="frontend", html=True))
        listener = cls.enterClassContext(socket.socket())
        listener.bind(("127.0.0.1", 0))
        cls.origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", ws="none"))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join, 10)
        cls.addClassCleanup(setattr, server, "should_exit", True)
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        else:
            raise RuntimeError("Test API failed to start")
        playwright = cls.enterClassContext(sync_playwright())
        cls.browser = playwright.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.page = self.browser.new_page()
        self.page.set_default_timeout(5000)
        self.addCleanup(self.page.close)
        errors = []
        self.page.on("pageerror", lambda error: errors.append(error))
        self.addCleanup(self.assertEqual, errors, [])
        self.login(self.token)

    def login(self, token):
        # Only replace hosted login and public deployment settings. API requests
        # use real signed test identities, the FastAPI app and PostgreSQL.
        scripts = {
            "js/config.js": """export const config = {apiBase: "", auth0: {
                domain: "d4.invalid", clientId: "test", audience: "d4-api"}}""",
            "vendor/auth0-spa-js.production.js": """window.auth0 = {
                createAuth0Client: async () => ({
                    isAuthenticated: async () => true, getUser: async () => ({}),
                    getTokenSilently: async () => TEST_TOKEN
                })}""".replace("TEST_TOKEN", json.dumps(token)),
        }
        for path, script in scripts.items():
            self.page.route(
                self.origin + "/" + path,
                lambda route, request, body=script: route.fulfill(
                    content_type="text/javascript", body=body
                ),
            )

    def draft(self, *, found=True, approve=False):
        token = self.token if found else self.owner
        fields = {
            "kind": "FOUND" if found else "LOST",
            "description": "Green bag",
            "event_at": "2026-12-10T12:00:00Z",
            "event_location": "Library",
        }
        data = {"editable": fields}
        if found:
            fields["finder_info"] = "Test finder"
            data["custody_location"] = "Private shelf"
        headers = {"Authorization": "Bearer " + token, "Idempotency-Key": str(uuid4())}
        response = self.page.request.post(
            self.origin + "/reports/drafts", headers=headers, data=data
        )
        self.assertTrue(response.ok)
        draft = response.json()
        if approve:
            path = "/reports/{report_id}/drafts/{revision_id}/approve".format(**draft)
            body = {key: draft[key] for key in ("edit_version", "editable")}
            self.assertTrue(
                self.page.request.post(
                    self.origin + path, headers=headers, data=body
                ).ok
            )
        return draft

    def pause_timers(self):
        self.page.clock.install(time="2026-12-16T12:00:00Z")
        self.page.clock.pause_at("2026-12-16T12:00:10Z")

    def check_search(self, found):
        page = self.page
        if not found:
            self.login(self.owner)
        self.draft(found=found, approve=True)
        self.pause_timers()
        page.goto(self.origin + "/#/reports")
        expect(page.get_by_text("Green bag").first).to_be_visible()
        queries = []
        page.on("request", lambda r: queries.append(parse_qs(urlsplit(r.url).query))
                if urlsplit(r.url).path == "/reports" else None)
        search = page.get_by_role("searchbox")
        search.fill("Nothing")
        page.clock.fast_forward(200)
        search.fill("Nothing here")
        page.clock.fast_forward(299)
        self.assertEqual(queries, [])
        page.clock.fast_forward(1)
        expect(page.get_by_text("No matches", exact=True)).to_be_visible()
        self.assertEqual(len(queries), 1)
        self.assertEqual(queries[0]["q"], ["Nothing here"])
        self.assertEqual(queries[0]["kind"], ["FOUND" if found else "LOST"])
        search.fill("")
        search.press("Enter")
        expect(page.get_by_text("Green bag").first).to_be_visible()
        page.clock.fast_forward(300)
        self.assertEqual(len(queries), 2)
        self.assertNotIn("q", queries[1])

    def test_campus_search(self):
        self.check_search(False)

    def test_officer_search(self):
        self.check_search(True)

    def test_officer_registration_navigation(self):
        page = self.page
        page.set_viewport_size({"width": 375, "height": 800})
        page.goto(self.origin + "/")
        nav = page.get_by_role("navigation", name="Main")
        register = nav.get_by_role("link", name="Register found item")
        register.click()
        expect(page.get_by_role("heading", name="Register a found item")).to_be_visible()
        expect(register).to_have_attribute("aria-current", "page")
        expect(register).to_be_in_viewport(ratio=1)
        self.login(self.owner)
        page.reload()
        expect(nav.get_by_role("link", name="Report a lost item")).to_be_visible()
        expect(register).to_have_count(0)

    def test_autosave_then_suggest_without_approving(self):
        self.login(self.owner)
        page = self.page
        draft = self.draft(found=False)
        self.pause_timers()
        page.goto(self.origin + "/#/review/{report_id}/{revision_id}".format(**draft))
        description = page.locator('[data-field="description"]')
        expect(description).to_have_value("Green bag")
        calls = []
        page.on("request", lambda r: calls.append(r.method) if "/drafts/" in r.url else None)
        description.fill("Red")
        page.clock.fast_forward(500)
        description.fill("Red headphones")
        page.clock.fast_forward(799)
        self.assertEqual(calls, [])
        page.clock.fast_forward(1)
        expect(page.get_by_text("Draft saved.", exact=True)).to_be_visible()
        page.clock.fast_forward(699)
        self.assertEqual(calls, ["PUT"])
        page.clock.fast_forward(1)
        category = page.locator('[data-field="category"]')
        expect(category).to_have_value("headphones")
        expect(description).to_be_focused()
        expect(page.get_by_text("Suggested", exact=True)).to_be_visible()
        self.assertEqual(calls, ["PUT", "POST"])
        self.assertEqual(admin(
            "select status, edit_version, category is null from campus.reports r "
            "join campus.report_revisions v on v.report_id=r.id "
            f"where r.id='{draft['report_id']}'"
        ), "AWAITING_APPROVAL|2|t")
        category.select_option("bag")
        page.get_by_text("Approve report", exact=True).click()
        expect(page.get_by_text("Your changes are saved.", exact=False)).to_be_visible()
        page.clock.fast_forward(2000)
        self.assertEqual(calls, ["PUT", "POST", "PUT"])
        page.get_by_text("Approve report", exact=True).click()
        expect(page.get_by_text("Report submitted")).to_be_visible()

    def test_autosave_serializes_edits_during_slow_save(self):
        page = self.page
        draft = self.draft()
        self.pause_timers()
        page.goto(self.origin + "/#/review/{report_id}/{revision_id}".format(**draft))
        brand = page.locator('[data-field="brand"]')
        expect(brand).to_be_visible()
        held = []
        path = self.origin + "/reports/{report_id}/drafts/{revision_id}".format(**draft)
        page.route(path, lambda route: held.append(route), times=1)
        brand.fill("First")
        with page.expect_request(path):
            page.clock.fast_forward(800)
        brand.fill("Final")
        page.clock.fast_forward(800)
        held[0].continue_()
        expect(page.get_by_text("Draft saved.", exact=True)).to_be_visible()
        expect(brand).to_be_focused()
        expect(brand).to_have_value("Final")
        self.assertEqual(admin(
            "select brand,edit_version from campus.report_revisions "
            f"where id='{draft['revision_id']}'"
        ), "Final|3")

    def test_outdated_review_cannot_replace_new_edits(self):
        self.login(self.owner)
        draft = self.draft(found=False)
        page = self.page
        self.pause_timers()
        page.goto(self.origin + "/#/review/{report_id}/{revision_id}".format(**draft))
        description = page.locator('[data-field="description"]')
        expect(description).to_have_value("Green bag")
        held = []
        path = self.origin + "/reports/{report_id}/drafts/{revision_id}/review".format(**draft)
        page.route(path, lambda route: held.append(route), times=1)
        description.fill("Red headphones")
        page.clock.fast_forward(800)
        expect(page.get_by_text("Draft saved.", exact=True)).to_be_visible()
        with page.expect_request(path):
            page.clock.fast_forward(700)
        description.fill("Blue wallet")
        with page.expect_response(path):
            held[0].continue_()
        page.clock.fast_forward(800)
        expect(page.get_by_text("Draft saved.", exact=True)).to_be_visible()
        expect(description).to_have_value("Blue wallet")
        expect(page.locator('[data-field="category"]')).to_have_value("")
        page.get_by_text("Report page", exact=True).click()
        expect(page.get_by_role("heading", name="Blue wallet")).to_be_visible()
        calls = []
        page.on("request", lambda r: calls.append(r.url) if "/drafts/" in r.url else None)
        page.clock.fast_forward(2000)
        self.assertEqual(calls, [])

    def test_no_review_after_failed_autosave(self):
        draft = self.draft()
        page = self.page
        self.pause_timers()
        page.goto(self.origin + "/#/review/{report_id}/{revision_id}".format(**draft))
        description = page.locator('[data-field="description"]')
        expect(description).to_have_value("Green bag")
        path = self.origin + "/reports/{report_id}/drafts/{revision_id}".format(**draft)
        page.route(path + "?*", lambda r: r.fulfill(status=503, json={}), times=1)
        calls = []
        page.on("request", lambda r: calls.append(r.method) if "/drafts/" in r.url else None)
        description.fill("Red headphones")
        page.clock.fast_forward(800)
        expect(page.get_by_text("Couldn’t autosave.", exact=False)).to_be_visible()
        page.clock.fast_forward(700)
        expect(description).to_have_value("Red headphones")
        self.assertEqual(calls, ["PUT"])
        page.get_by_text("Save changes", exact=True).click()
        expect(page.get_by_text("Saved.", exact=True)).to_be_visible()

    def test_owner_confirms_delete(self):
        self.login(self.owner)
        draft = self.draft(found=False, approve=True)
        page = self.page
        page.goto(self.origin + "/#/reports/" + draft["report_id"])
        button = page.get_by_role("button", name="Delete report")
        button.click()
        dialog = page.get_by_role("dialog")
        expect(dialog.get_by_text("Cancel")).to_be_focused()
        page.keyboard.press("Escape")
        expect(dialog).not_to_be_visible()
        button.click()
        for width in (320, 768, 1024, 1440):
            page.set_viewport_size({"width": width, "height": 820})
            self.assertTrue(dialog.evaluate("(d) => d.scrollWidth <= d.clientWidth"))
        dialog.get_by_role("button", name="Delete report").click()
        expect(page.get_by_role("heading", name="Your reports")).to_be_visible()
        expect(page.locator(f'a[href="#/reports/{draft["report_id"]}"]')).to_have_count(0)
        self.assertEqual(admin(
            f"select status from campus.reports where id='{draft['report_id']}'"
        ), "DELETED")

    def test_classification_preserves_other_setting_and_unsaved_edits(self):
        draft = self.draft()
        revision = draft["revision_id"]
        admin(f"""insert into campus.report_photos(revision_id,blob_key,mime_type,size_bytes,sensitivity)
                  values ('{revision}','fixture','image/jpeg',100,'UNCLASSIFIED')""")
        page = self.page
        page.goto(self.origin + "/#/review/{report_id}/{revision_id}".format(**draft))
        brand = page.locator('[data-field="brand"]')
        report, photo = page.locator("#sensitivity"), page.locator("#photo-sensitivity")
        report.select_option("SENSITIVE")
        page.get_by_text("Save classification").click()
        expect(page.get_by_text("Classification saved.", exact=True)).to_be_visible()
        page.reload()
        expect(report).to_have_value("SENSITIVE")
        brand.fill("Manual correction")
        photo.select_option("CLEARED")
        page.get_by_text("Save classification").click()
        expect(
            page.get_by_text("Your item edits still need saving.", exact=False)
        ).to_be_visible()
        expect(brand).to_have_value("Manual correction")
        page.get_by_text("Save changes").click()
        expect(page.get_by_text("Saved.", exact=True)).to_be_visible()
        page.reload()
        expect(report).to_have_value("SENSITIVE")
        expect(photo).to_have_value("CLEARED")
        expect(brand).to_have_value("Manual correction")
        self.assertEqual(
            admin(
                f"select sensitivity from campus.report_revisions where id='{revision}'"
            ),
            "SENSITIVE",
        )

    def test_approval_does_not_ignore_a_pending_restriction(self):
        draft = self.draft()
        page = self.page
        page.goto(self.origin + "/#/review/{report_id}/{revision_id}".format(**draft))
        page.locator("#sensitivity").select_option("SENSITIVE")
        page.get_by_text("Approve record").click()
        expect(page.get_by_role("alert")).to_contain_text("Save the sensitivity")
        page.get_by_text("Save classification").click()
        expect(page.get_by_text("Classification saved.", exact=True)).to_be_visible()
        page.get_by_text("Approve record").click()
        expect(page.get_by_text("Found item registered")).to_be_visible()
        self.assertEqual(
            admin(
                "select input_text is null from campus.report_embeddings "
                f"where revision_id='{draft['revision_id']}'"
            ),
            "t",
        )

    def test_correction_conflict_allows_retry(self):
        draft = self.draft(approve=True)
        page = self.page
        path = "/reports/" + draft["report_id"]
        page.route(
            self.origin + path + "/drafts",
            lambda route: route.fulfill(status=409, json={"detail": "Stale revision"}),
            times=1,
        )
        page.goto(self.origin + "/#" + path)
        button = page.get_by_text("Correct details")
        button.click()
        expect(page.get_by_role("alert")).to_contain_text("Stale revision")
        expect(button).to_be_enabled()
        button.click()
        expect(page.get_by_text("Review found item")).to_be_visible()
        expect(page.locator("#photo-sensitivity")).to_have_count(0)

    def test_match_requires_both_current_revisions_and_public_location(self):
        lost = self.draft(found=False, approve=True)
        found = self.draft(approve=True)
        admin(f"""
            update campus.reports set assigned_officer_id=(
                select id from campus.users where auth0_sub='browser-officer')
                where id='{lost["report_id"]}';
            update campus.report_embeddings set status='READY',
                embedding=array_fill(1::real,array[1536])::vector
                where revision_id in ('{lost["revision_id"]}', '{found["revision_id"]}');
        """)
        page = self.page
        detail = self.origin + "/reports/" + found["report_id"]
        page.route(detail, lambda route: route.fulfill(status=503, json={}), times=1)
        page.goto(self.origin + "/#/matches/" + lost["report_id"])
        confirm = page.get_by_text("Confirm match", exact=True)
        reject = page.get_by_text("Reject candidate", exact=True)
        expect(page.get_by_role("alert")).to_contain_text("Reload before deciding")
        expect(confirm).to_have_count(0)
        expect(reject).to_have_count(0)

        def stale(route):
            data = route.fetch().json()
            data["approved"]["revision_id"] = str(uuid4())
            route.fulfill(json=data)

        page.route(detail, stale, times=1)
        page.get_by_text("Retry", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text("Reload before deciding")
        expect(confirm).to_have_count(0)
        expect(reject).to_have_count(0)
        page.get_by_text("Retry", exact=True).click()
        place = page.locator("#collection-location")
        expect(place).to_have_value("")
        confirm.click()
        expect(place).to_have_attribute("aria-invalid", "true")
        place.fill("Public desk")
        confirm.click()
        expect(page.get_by_text("Record collection")).to_be_visible()
        self.assertEqual(
            admin(
                "select collection_location from campus.notifications "
                f"where report_id='{lost['report_id']}'"
            ),
            "Public desk",
        )
