"""CORS for a locally served frontend: exact origins only, off by default."""

import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import cors_origins, create_app
from backend.workflow.graph import WorkflowNodes
from backend.workflow.normalizer import normalize_item
from backend.workflow.validator import validate_report

FRONTEND = "http://127.0.0.1:5173"
NODES = WorkflowNodes(
    extract_item=None, normalize_item=normalize_item, validate_report=validate_report
)


def client(origins: list[str] | None) -> TestClient:
    return TestClient(create_app(NODES, allowed_origins=origins))


class CorsOriginsTests(unittest.TestCase):
    def test_parses_exact_origins(self) -> None:
        self.assertEqual(
            cors_origins(" http://127.0.0.1:5173 , http://localhost:5173,"),
            ["http://127.0.0.1:5173", "http://localhost:5173"],
        )

    def test_blank_allows_none(self) -> None:
        self.assertEqual(cors_origins(""), [])

    def test_reads_environment(self) -> None:
        with patch.dict(os.environ, {"CORS_ORIGINS": FRONTEND}):
            self.assertEqual(cors_origins(), [FRONTEND])

    def test_rejects_wildcards_paths_and_credentials(self) -> None:
        for bad in (
            "*",
            "http://*.example.edu",
            "http://127.0.0.1:5173/",
            "http://127.0.0.1:5173/app",
            "ftp://127.0.0.1",
            "http://user:secret@127.0.0.1:5173",
            "127.0.0.1:5173",
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                cors_origins(bad)


class CorsMiddlewareTests(unittest.TestCase):
    def preflight(self, http: TestClient, origin: str):
        return http.options(
            "/reports/drafts",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization,content-type,idempotency-key",
            },
        )

    def test_allowed_origin_preflight(self) -> None:
        with client([FRONTEND]) as http:
            response = self.preflight(http, FRONTEND)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["access-control-allow-origin"], FRONTEND)
        allowed = response.headers["access-control-allow-headers"].lower()
        for header in ("authorization", "content-type", "idempotency-key"):
            self.assertIn(header, allowed)
        self.assertNotIn("access-control-allow-credentials", response.headers)

    def test_other_origin_is_refused(self) -> None:
        with client([FRONTEND]) as http:
            response = self.preflight(http, "http://evil.example")
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("access-control-allow-origin", response.headers)

    def test_delete_report_preflight(self) -> None:
        with client([FRONTEND]) as http:
            response = http.options(
                "/reports/123",
                headers={"Origin": FRONTEND, "Access-Control-Request-Method": "DELETE"},
            )
        self.assertEqual(response.status_code, 200)

    def test_disallowed_method_is_refused(self) -> None:
        with client([FRONTEND]) as http:
            response = http.options(
                "/reports/drafts",
                headers={"Origin": FRONTEND, "Access-Control-Request-Method": "PATCH"},
            )
        self.assertEqual(response.status_code, 400)

    def test_error_responses_are_readable_by_the_frontend(self) -> None:
        with client([FRONTEND]) as http:
            response = http.get("/me", headers={"Origin": FRONTEND})
        self.assertIn(response.status_code, (401, 403))
        self.assertEqual(response.headers["access-control-allow-origin"], FRONTEND)
        self.assertEqual(response.headers["cache-control"], "no-store")

    def test_off_by_default(self) -> None:
        with patch.dict(os.environ, {"CORS_ORIGINS": ""}), client(None) as http:
            response = http.get("/me", headers={"Origin": FRONTEND})
        self.assertNotIn("access-control-allow-origin", response.headers)


if __name__ == "__main__":
    unittest.main()
