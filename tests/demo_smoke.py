"""Read-only test against a running demo. Pass its base URL to test a public tunnel."""

import sys

from playwright.sync_api import expect, sync_playwright


def check(base):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for width in (1360, 375):
            page = browser.new_page(viewport={"width": width, "height": 870})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("response", lambda r: errors.append(r.status) if r.status >= 400 else None)
            page.goto(base)
            for title, switch_to in (
                ("Your reports", "Security officer"),
                ("Security desk", "Campus user"),
                ("Your reports", None),
            ):
                expect(page.locator("h1")).to_have_text(title, timeout=15000)
                expect(page.get_by_text("Live demo", exact=True)).to_have_count(0)
                expect(page.get_by_text("Shared workspace", exact=False)).to_have_count(0)
                expected_name = "Mehmet Kaya" if title == "Security desk" else "Elif Yılmaz"
                expect(page.locator(".account-name strong")).to_have_text(expected_name)
                expect(page.get_by_role("button", name="Sign in")).to_have_count(0)
                expect(page.get_by_role("button", name="Sign out")).to_have_count(0)
                expect(page.locator('.demo-roles button[aria-pressed="true"]')).to_have_count(1)
                assert page.evaluate("document.body.scrollWidth <= innerWidth"), width
                if switch_to:
                    page.get_by_role("button", name=switch_to, exact=True).click()
            assert not errors, errors
            page.close()
            print(f"Dashboard round trip passed at {width}px")
        browser.close()


if __name__ == "__main__":
    check(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8081/")
