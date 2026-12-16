"""Run only against an isolated, freshly installed test database. See README."""
import os
import subprocess
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

import jwt
import psycopg
from cryptography.hazmat.primitives.asymmetric import rsa
from psycopg.types.json import Jsonb

from backend.database.connection import app_transaction, approve_revision, worker_transaction


def admin(sql):
    # Only fixed synthetic fixtures in the separate test cluster.
    if os.environ.get("LOC_TEST_SOCKET"):
        command = ["psql", "-h", os.environ["LOC_TEST_SOCKET"], "-U", "postgres", "-d", "campus"]
    else:
        command = ["docker", "compose", "-p", os.getenv("D4_COMPOSE_PROJECT", "loc-test"), "exec", "-T", "db",
                   "sh", "-c", 'PGPASSWORD="$POSTGRES_PASSWORD" exec psql -U postgres -d campus "$@"', "sh"]
    return subprocess.run(command + ["-XAtq", "-v", "ON_ERROR_STOP=1"], input=sql,
                          text=True, capture_output=True, check=True).stdout.strip()


def one(c, query, *args):
    return c.execute(query, args).fetchone()[0]


@unittest.skipUnless(os.getenv("LOC_DATABASE_TEST") == "1", "requires fresh test database")
class Database(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if admin("select count(*) from campus.users") != "0":
            raise RuntimeError("Use an empty test database")
        admin("""
            insert into campus.users(auth0_sub) values ('alice'),('bob'),('officer'),('other');
            update campus.users set role='SECURITY_OFFICER' where auth0_sub in ('officer','other');
        """)
        cls.enterClassContext(patch.dict(os.environ, AUTH0_ISSUER="https://test.invalid/",
                                        AUTH0_AUDIENCE="campus-api"))
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        keys = cls.enterClassContext(patch("backend.database.connection._keys"))
        keys.return_value.get_signing_key_from_jwt.return_value.key = key.public_key()
        cls.tokens = {sub: jwt.encode(dict(sub=sub, iss="https://test.invalid/",
                                           aud="campus-api", iat=int(time.time()), exp=int(time.time())+300),
                                      key, algorithm="RS256")
                      for sub in ("alice", "bob", "officer", "other", "unknown")}

    def app(self, sub):
        return app_transaction(self.tokens[sub])

    def test_access(self):
        with self.assertRaises(PermissionError), self.app("unknown"):
            self.fail()
        with self.assertRaises(jwt.InvalidTokenError), app_transaction("unverified"):
            self.fail()
        with self.app("alice") as c:
            one(c, "select create_report('LOST')")
            self.assertTrue(one(c, "select count(*) from report_history"))
            one(c, "select set_config('loc.sub','officer',true)")
            self.assertIsNone(one(c, "select actor_id()"))
            self.assertEqual(one(c, "select count(*) from reports"), 0)
        for query in ("select create_report('FOUND')", "select finder_info from report_revisions",
                      "select * from report_embeddings", "select * from report_photos",
                      "update users set role='SECURITY_OFFICER'", "delete from audit_logs",
                      "select * from context_secret", "select * from claim_embedding()",
                      "create table campus.extra(i int)", "update reports set status='FOUND'"):
            with self.subTest(query=query), self.assertRaises(psycopg.errors.InsufficientPrivilege), self.app("alice") as c:
                c.execute(query)
        for query in ("select id from reports", "select * from officer_details",
                      "select create_report('LOST')", "delete from audit_logs"):
            with self.subTest(query=query), self.assertRaises(psycopg.errors.InsufficientPrivilege), worker_transaction() as c:
                c.execute(query)

    def draft(self, user, kind, text="bag"):
        data = dict(description=text, event_at="2026-11-11T10:00:00+03:00", event_location="Hall")
        photo = None
        if kind == "FOUND":
            data["finder_info"] = "private"
            photo = Jsonb(dict(blob_key=str(uuid4()), mime_type="image/jpeg", size_bytes=800))
        with self.app(user) as c:
            report = one(c, "select create_report(%s,%s)", kind, "Desk" if photo else None)
            rev = one(c, "select save_draft(%s,null,null,%s,%s)", report, Jsonb(data), photo)
            version = one(c, "select edit_version from report_revisions where id=%s", rev)
            one(c, "select open_review(%s)", report)
            return report, rev, version

    def approve(self, user, draft):
        with self.app(user) as c:
            return approve_revision(c, *draft, cleared_text="bag")

    def test_invalid(self):
        draft = self.draft("alice", "LOST", "  ")
        with self.assertRaises(psycopg.errors.CheckViolation):
            self.approve("alice", draft)
        with self.assertRaises(psycopg.errors.InsufficientPrivilege):
            self.approve("bob", draft)
        with self.assertRaisesRegex(psycopg.Error, "stale review"):
            self.approve("alice", (*draft[:2], 999))
        with self.app("alice") as c:
            self.assertIsNone(one(c, "select approved_revision_id from reports where id=%s", draft[0]))

    def test_review_and_rollback(self):
        with self.assertRaisesRegex(RuntimeError, "cancel"), self.app("bob") as c:
            one(c, "select create_report('LOST')")
            raise RuntimeError("cancel")
        with self.app("bob") as c:
            self.assertEqual(one(c, "select count(*) from reports"), 0)
        with self.app("alice") as c:
            report = one(c, "select create_report('LOST')")
            photo = Jsonb(dict(blob_key="test-image", mime_type="image/png", size_bytes=1000))
            rev = one(c, "select save_draft(%s,null,null,'{}',%s)", report, photo)
            version = one(c, "select edit_version from report_revisions where id=%s", rev)
            self.assertEqual(one(c, "select count(*) from cleared_photos"), 0)
        with self.assertRaises(psycopg.errors.InsufficientPrivilege), self.app("other") as c:
            one(c, "select classify_draft(%s,%s,%s,'CLEARED','CLEARED')", report, rev, version)
        admin("""update campus.reports set assigned_officer_id=
              (select id from campus.users where auth0_sub='other') where id in
              (select report_id from campus.report_revisions v join campus.report_photos p
                on p.revision_id=v.id where p.blob_key='test-image')""")
        with self.app("other") as c:
            one(c, "select classify_draft(%s,%s,%s,'CLEARED','CLEARED')", report, rev, version)
        with self.app("alice") as c:
            self.assertEqual(one(c, "select blob_key from cleared_photos"), "test-image")
        with self.assertRaisesRegex(psycopg.Error, "stale draft"), self.app("alice") as c:
            one(c, "select save_draft(%s,%s,%s,'{}')", report, rev, version)
        with self.assertRaisesRegex(psycopg.Error, "timezone"), self.app("alice") as c:
            one(c, "select save_draft(%s,%s,%s,%s)", report, rev, version+1,
                Jsonb(dict(event_at="2026-12-01T14:20")))

    def test_permanent_provider_failure(self):
        draft = self.draft("alice", "LOST")
        self.approve("alice", draft)
        with worker_transaction() as c:
            rev, token, *_ = c.execute("select * from claim_embedding()").fetchone()
            self.assertEqual(rev, draft[1])
        finish = "select finish_embedding(%s,%s,null,%s)"
        with self.assertRaises(psycopg.errors.CheckViolation), worker_transaction() as c:
            one(c, finish, rev, token, "UNKNOWN")
        with worker_transaction() as c:
            one(c, finish, rev, token, "PROVIDER_PERMANENT")
        self.assertEqual(
            admin(f"select status,error_code,attempt_count,claim_token is null "
                  f"from campus.report_embeddings where revision_id='{rev}'"),
            "FAILED|PROVIDER_PERMANENT|1|t",
        )

    def test_workflow(self):
        lost = self.draft("alice", "LOST")
        item = self.draft("officer", "FOUND")
        with self.app("bob") as c:
            self.assertEqual(one(c, "select count(*) from report_revisions"), 0)
        with self.app("other") as c:
            self.assertEqual(one(c, "select count(*) from officer_details where revision_id=%s", item[1]), 0)
        with self.app("officer") as c:
            self.assertEqual(one(c, "select finder_info from officer_details"), "private")
        jobs = f"select count(*) from campus.report_embeddings where revision_id in ('{lost[1]}','{item[1]}')"
        self.assertEqual(admin(jobs), "0")
        with self.assertRaises(psycopg.errors.InsufficientPrivilege), self.app("alice") as c:
            one(c, "select approve_revision(%s,%s,%s,'unverified')", *lost)
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(list(pool.map(lambda _: self.approve("alice", lost), range(2))), [lost[1]]*2)
        self.approve("officer", item)
        self.assertEqual(admin(jobs), "2")
        for sql in ("update campus.report_revisions set description='changed' where approved_at is not null",
                    "delete from campus.report_revisions where approved_at is not null",
                    "delete from campus.report_photos where revision_id in (select id from campus.report_revisions where approved_at is not null)"):
            with self.assertRaises(subprocess.CalledProcessError):
                admin(sql)
        admin("""update campus.reports set assigned_officer_id=
            (select id from campus.users where auth0_sub='officer') where status='PENDING'""")
        with worker_transaction() as c:
            old_rev, old_token, *_ = c.execute("select * from claim_embedding()").fetchone()
        admin("update campus.report_embeddings set claim_expires_at=now() where claim_token is not null")
        with self.assertRaisesRegex(psycopg.Error, "expired claim"), worker_transaction() as c:
            one(c, "select finish_embedding(%s,%s,null,'TIMEOUT')", old_rev, old_token)
        for _ in range(2):
            with worker_transaction() as c:
                rev, token, _, payload, _ = c.execute("select * from claim_embedding()").fetchone()
                self.assertEqual(payload, "bag")
            query = "select finish_embedding(%s,%s,array_fill(1::real,array[1536]))"
            with self.assertRaises(psycopg.Error), worker_transaction() as c:
                one(c, query, rev, uuid4())
            with worker_transaction() as c:
                one(c, query, rev, token)
        with self.app("other") as c:
            self.assertEqual(one(c, "select count(*) from rank_candidates(%s)", lost[0]), 0)
        with self.app("officer") as c:
            self.assertEqual(one(c, "select found_report_id from rank_candidates(%s)", lost[0]), item[0])
            one(c, "select decide_match(%s,%s,%s,%s,'REJECTED')", lost[0], item[0], lost[1], item[1])
        for payload, count in (("bag", 0), ("blue bag", 1)):
            with self.app("alice") as c:
                fields = Jsonb(dict(description=payload, event_location="Hall", event_at="2026-11-11T10:00Z"))
                rev = one(c, "select save_draft(%s,null,null,%s)", lost[0], fields)
                version = one(c, "select edit_version from report_revisions where id=%s", rev)
                self.assertEqual(one(c, "select approved_revision_id from reports where id=%s", lost[0]), lost[1])
                lost = lost[0], rev, version
                approve_revision(c, *lost, cleared_text=payload)
            with worker_transaction() as c:
                rev, token, *_ = c.execute("select * from claim_embedding()").fetchone()
                one(c, query, rev, token)
            with self.app("officer") as c:
                self.assertEqual(one(c, "select count(*) from rank_candidates(%s)", lost[0]), count)
        with self.app("officer") as c:
            pair = one(c, "select decide_match(%s,%s,%s,%s,'CONFIRMED','Desk')",
                       lost[0], item[0], lost[1], item[1])
        with self.app("alice") as c:
            self.assertEqual(one(c, "select collection_location from notifications"), "Desk")
            self.assertEqual(one(c, "select count(*) from reports where kind='FOUND'"), 0)
        with self.assertRaises(psycopg.errors.CheckViolation), self.app("officer") as c:
            one(c, "select record_return(%s,false,true,'Exit')", pair)
        with self.app("officer") as c:
            one(c, "select record_return(%s,true,true,'Exit')", pair)
            self.assertEqual(one(c, "select count(*) from reports where status='RETURNED'"), 2)
        events = admin("select action from campus.audit_logs").splitlines()
        for action in ("MATCH_CONFIRMED","ITEM_RETURNED","LOST_REPORT_APPROVED","PERMISSIONS_CHANGED"):
            self.assertIn(action, events)
