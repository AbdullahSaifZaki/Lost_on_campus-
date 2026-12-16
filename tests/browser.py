"""Officer regressions. Run via tests/run_integration.py --browser on a fresh cluster."""

import json
import os
import socket
import time
import unittest
from threading import Thread
from uuid import uuid4

import uvicorn
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import expect, sync_playwright

from backend.main import create_app
from tests.d4.identity import Identities
from tests.test_database import admin


@unittest.skipUnless(
    os.getenv("LOC_TEST_SOCKET"), "requires a disposable native database"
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
        app = create_app()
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
        # Only replace hosted login and public deployment settings. API requests
        # use real signed test identities, the FastAPI app and PostgreSQL.
        scripts = {
            "js/config.js": """export const config = {apiBase: "", auth0: {
                domain: "d4.invalid", clientId: "test", audience: "d4-api"}}""",
            "vendor/auth0-spa-js.production.js": """window.auth0 = {
                createAuth0Client: async () => ({
                    isAuthenticated: async () => true, getUser: async () => ({}),
                    getTokenSilently: async () => TEST_TOKEN
                })}""".replace("TEST_TOKEN", json.dumps(self.token)),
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
