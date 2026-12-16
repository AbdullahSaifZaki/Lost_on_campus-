import os
import runpy
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import create_app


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
