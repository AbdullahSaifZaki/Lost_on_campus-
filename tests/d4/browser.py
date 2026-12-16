"""TC-122 and TC-123, reconstructed from the 16 December D4 browser evidence."""

from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import expect

from backend.database.embedding_worker import EmbeddingSettings, process_one
from deployment.demo.worker import word_vector
from tests import browser
from tests.test_database import admin


class Dashboard(browser.Dashboard):
    """Run these two journeys alongside the twelve dashboard regressions."""

    def visit_as(self, token, route):
        self.login(token)
        # Force a new document so the app obtains the new actor's signed token.
        self.page.goto(f"{self.origin}/?visit={uuid4()}#/{route}")

    def field(self, name):
        return self.page.locator(f'[data-field="{name}"]')

    def button(self, name):
        return self.page.get_by_role("button", name=name, exact=True)

    def watch(self, method, path):
        return self.page.expect_response(
            lambda r: r.request.method == method and urlsplit(r.url).path == path
        )

    def intake(self, *, found=False):
        self.field("description").fill("Red headphones")
        self.field("event_at").fill("2026-12-10T12:00")
        self.field("event_location").fill("Library")
        if found:
            self.field("finder_info").fill("Test finder")
            self.field("custody_location").fill("Private shelf")
        with self.watch("POST", "/reports/drafts") as created:
            self.button("Continue to review").click()
        self.assertTrue(created.value.ok)
        draft = created.value.json()
        expect(self.field("category")).to_have_value("headphones")
        return draft

    def approve(self, *, found=False):
        self.visit_as(self.token if found else self.owner, "report/new")
        draft = self.intake(found=found)
        path = "/reports/{report_id}/drafts/{revision_id}".format(**draft)
        approve = self.button("Approve record" if found else "Approve report")
        with self.watch("PUT", path) as saved:
            approve.click()
        self.assertTrue(saved.value.json()["can_approve"])
        expect(self.page.get_by_text("Your changes are saved.", exact=False)).to_be_visible()
        with self.watch("POST", path + "/approve") as approved:
            approve.click()
        self.assertTrue(approved.value.ok)
        return draft

    def test_122_validation_roundtrip(self):
        self.visit_as(self.owner, "report/new")
        posts = []
        self.page.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)
        self.button("Continue to review").click()
        for field in ("description", "event_location", "event_at"):
            expect(self.field(field)).to_have_attribute("aria-invalid", "true")
        self.assertEqual(posts, [])

        draft = self.intake()
        path = "/reports/{report_id}/drafts/{revision_id}".format(**draft)
        with self.watch("PUT", path) as saved:
            self.field("event_location").fill("")
            self.button("Save changes").click()
        self.assertEqual(saved.value.status, 200)
        review = saved.value.json()
        self.assertFalse(review["can_approve"])
        self.assertIn(("event_location", "required"),
                      [(i["field"], i["code"]) for i in review["issues"]])
        expect(self.field("event_location")).to_have_attribute("aria-invalid", "true")
        expect(self.page.get_by_text("Enter the event location.").first).to_be_visible()
        self.assertEqual(
            admin(f"select status from campus.reports where id='{draft['report_id']}'"),
            "AWAITING_APPROVAL",
        )

    def test_123_browser_collection(self):
        lost = self.approve()
        found = self.approve(found=True)
        # Prioritize just this pair over jobs from other dashboard regressions.
        admin(f"""
            update campus.reports set assigned_officer_id=(
                select id from campus.users where auth0_sub='browser-officer')
                where id='{lost["report_id"]}';
            update campus.report_embeddings set next_attempt_at=now()-interval '1 day'
                where revision_id in ('{lost["revision_id"]}', '{found["revision_id"]}')
                  and status='PENDING';
        """)
        for _ in range(2):
            self.assertEqual(process_one(word_vector, EmbeddingSettings()), "recorded")

        page = self.page
        with self.watch("GET", f"/reports/{lost['report_id']}/candidates") as ranked:
            page.goto(f"{self.origin}/#/matches/{lost['report_id']}")
        self.assertEqual(ranked.value.status, 200)
        top = ranked.value.json()[0]
        self.assertEqual(top["found_report_id"], found["report_id"])
        self.assertAlmostEqual(top["similarity_score"], 1.0, places=5)
        expect(page.locator(".candidate").first).to_contain_text("1.00")
        page.locator("#collection-location").fill("Public desk")
        with self.watch("POST", "/matches") as match:
            self.button("Confirm match").click()
        self.assertEqual(match.value.status, 201)
        match_id = match.value.json()["match_id"]
        expect(self.button("Record collection")).to_be_visible()

        self.visit_as(self.owner, "alerts")
        expect(page.get_by_text("Public desk", exact=False).first).to_be_visible()
        self.visit_as(self.token, f"collections/{match_id}")
        path = f"/matches/{match_id}/return"
        returns = []
        page.on("request", lambda r: returns.append(r) if urlsplit(r.url).path == path else None)
        record = self.button("Record collection")
        record.click()
        for field in ("ownership_verified", "handed_over"):
            expect(self.field(field)).to_have_attribute("aria-invalid", "true")
        self.assertEqual(returns, [])
        self.field("ownership_verified").check()
        self.field("handed_over").check()
        with self.watch("PUT", path) as receipt:
            record.click()
        self.assertEqual(receipt.value.status, 200)
        expect(page.get_by_role("status").filter(has_text="Returned")).to_contain_text("Public desk")
        self.assertEqual(admin(f"""
            select count(*) from campus.reports where status='RETURNED'
              and id in ('{lost["report_id"]}', '{found["report_id"]}')
        """), "2")
