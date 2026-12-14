"""Matching contracts and an opt-in, isolated Task 1 database demonstration.

For a fresh disposable Compose project in PowerShell, activate the virtual
environment. Set POSTGRES_DB=campus, POSTGRES_USER=postgres, DB_HOST=127.0.0.1,
an unused DB_PORT, distinct test-only POSTGRES_PASSWORD, APP_DB_PASSWORD and
WORKER_DB_PASSWORD, and CONTEXT_KEY (32 random bytes in lowercase hex).

    docker compose -p loc-test up -d --wait db
    docker compose -p loc-test exec -T -e APP_DB_PASSWORD -e WORKER_DB_PASSWORD `
        -e CONTEXT_KEY db sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" exec psql "$@"' sh `
        -X -U postgres -d campus -f /migrations/install.psql
    $env:LOC_DATABASE_TEST = '1'
    python -m unittest tests.test_matching.SearchDatabase.test_approval_to_ranking -v

Run the full suite on a separate fresh database. The fixture uses the foundation
test principals, synthetic descriptions and 1536-dimensional stub vectors.

On Windows with the pinned CPython 3.14.11, the existing FastAPI integration
tests need a psycopg-compatible event loop in the test process. In PowerShell:

    $runner = 'import asyncio, unittest; ' +
        'asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy()); ' +
        'unittest.main(module=None)'
    python -c $runner discover -s tests -v
"""

import asyncio
import hashlib
import os
import unittest
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from psycopg.types.json import Jsonb
from pydantic import ValidationError

from backend.database.connection import (
    app_transaction,
    approve_revision,
    async_app_transaction,
    worker_transaction,
)
from backend.database.embedding_worker import process_one
from backend.schemas import Candidate, ItemAttributes
from backend.services.embeddings import (
    EmbeddingError,
    EmbeddingSettings,
    embedding_text,
)
from backend.services.matching import rank_candidates
from tests.test_database import admin, one


class MatchingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = Mock()
        self.cursor = AsyncMock()
        self.db.cursor.return_value = self.cursor
        self.cursor.__aenter__.return_value = self.cursor
        self.lost = uuid4()

    def row(self, score):
        return dict(
            lost_report_id=self.lost, found_report_id=uuid4(),
            lost_revision_id=uuid4(), found_revision_id=uuid4(), similarity_score=score,
        )

    async def test_uses_foundation_query_and_preserves_order_and_revisions(self):
        rows = [self.row(1.0), self.row(0.70)]
        self.cursor.fetchall.return_value = rows
        result = await rank_candidates(self.db, self.lost)
        self.assertEqual(result, [Candidate(**row) for row in rows])
        self.cursor.execute.assert_awaited_once()
        sql, params = self.cursor.execute.await_args.args
        self.assertIn("campus.rank_candidates(%s)", sql)
        self.assertEqual(params, (self.lost,))
        self.db.commit.assert_not_called()

    async def test_empty_result(self):
        self.cursor.fetchall.return_value = []
        self.assertEqual(await rank_candidates(self.db, self.lost), [])

    async def test_invalid_or_private_results_are_not_returned(self):
        for row in [
            self.row(float("nan")), self.row(1.1), self.row(-1.1),
            *({**self.row(0.9), field: "private"} for field in (
                "finder_info", "input_text", "embedding", "blob_key", "metadata",
            )),
        ]:
            self.cursor.fetchall.return_value = [row]
            with self.assertRaises(ValidationError):
                await rank_candidates(self.db, self.lost)


SETTINGS = EmbeddingSettings()
EMPTY = ItemAttributes(category=None, color=None, brand=None, distinctive_features=None)


@unittest.skipUnless(
    os.getenv("LOC_DATABASE_TEST") == "1", "requires isolated PostgreSQL"
)
class SearchDatabase(unittest.TestCase):
    """Use real signed transactions. Only token decoding and the model are stubbed."""

    @classmethod
    def setUpClass(cls):
        if admin(
            "select count(*) from campus.users "
            "where auth0_sub not in ('alice','bob','officer','other')"
        ) != "0":
            raise RuntimeError("Use a fresh, isolated foundation test database")
        admin("""
            insert into campus.users(auth0_sub, role) values
                ('alice', 'CAMPUS_USER'), ('officer', 'SECURITY_OFFICER'),
                ('other', 'SECURITY_OFFICER') on conflict do nothing
        """)
        cls.enterClassContext(
            patch("backend.database.connection._subject", side_effect=lambda sub: sub)
        )

    def setUp(self):
        # Give each case orthogonal vectors so existing READY rows cannot interfere.
        self.axis = 4 * unittest.defaultTestLoader.getTestCaseNames(type(self)).index(
            self._testMethodName
        )
        self.vectors = {}

    def vector(self, x=1, y=0):
        result = [0.0] * SETTINGS.dimensions
        # The concurrency test also passes this array directly to psycopg.
        result[self.axis : self.axis + 2] = [float(x), float(y)]
        return result

    def approve(
        self, description, *, found=False, report=None, vector=None, officer="officer"
    ):
        actor, kind = (officer, "FOUND") if found else ("alice", "LOST")
        data = dict(
            description=description, event_at="2026-12-01T13:00:00+03:00",
            event_location="Test hall",
        )
        if found:
            data["finder_info"] = "Synthetic finder"
        payload = embedding_text(description, EMPTY)
        with app_transaction(actor) as db:
            if report is None:
                report = one(
                    db, "select campus.create_report(%s,%s)", kind,
                    "Desk" if found else None,
                )
            rev = one(
                db, "select campus.save_draft(%s,null,null,%s)", report, Jsonb(data)
            )
            one(db, "select campus.open_review(%s)", report)
            approve_revision(db, report, rev, 1, cleared_text=payload)
        if not found:
            # Task 1 has no application assignment endpoint yet.
            admin(f"""
                update campus.reports set assigned_officer_id=(
                    select id from campus.users where auth0_sub='officer'
                ) where id='{report}'
            """)
        self.vectors[payload] = vector if vector is not None else self.vector()
        return report, rev

    def run_jobs(self, count):
        for _ in range(count):
            provider = Mock(side_effect=lambda text, _: self.vectors[text])
            outcome = process_one(provider, SETTINGS)
            self.assertEqual(outcome, "recorded")
            # A recorded outcome can also be a provider error.
            provider.assert_called_once()
            self.assertIn(provider.call_args.args[0], self.vectors)

    def rank(self, report, actor="officer"):
        async def query():
            async with async_app_transaction(actor) as db:
                return await rank_candidates(db, report)

        return asyncio.run(query(), loop_factory=asyncio.SelectorEventLoop)

    def test_approval_to_ranking(self):
        lost, revision = self.approve("blue bag")
        a, first = self.approve("bag A", found=True)
        b, second = self.approve("bag B", found=True, vector=self.vector(4, 3))
        self.approve("bag C", found=True, vector=self.vector(3, 4))
        self.approve("bag D", found=True, vector=self.vector(0, 1))
        self.assertEqual(self.rank(lost), [])
        self.run_jobs(5)
        result = self.rank(lost)
        self.assertEqual([r.found_report_id for r in result], [a, b])
        self.assertTrue(all(r.lost_report_id == lost for r in result))
        self.assertEqual([r.found_revision_id for r in result], [first, second])
        self.assertTrue(all(r.lost_revision_id == revision for r in result))
        self.assertAlmostEqual(result[0].similarity_score, 1.0)
        self.assertAlmostEqual(result[1].similarity_score, 0.8)
        print("Cosine >= 0.70, cap 20:", [
            ("A" if r.found_report_id == a else "B", round(r.similarity_score, 3))
            for r in result
        ])
        self.assertEqual(self.rank(lost, "alice"), [])
        self.assertEqual(self.rank(lost, "other"), [])
        self.assertEqual(admin(
            f"select status from campus.reports where id='{lost}'"
        ), "PENDING")
        self.assertEqual(admin(
            f"select status from campus.reports where id='{a}'"
        ), "HELD_BY_SECURITY")
        admin(
            "update campus.report_embeddings set model='other' "
            f"where revision_id='{first}'"
        )
        self.assertEqual([r.found_report_id for r in self.rank(lost)], [b])

    def test_equal_score_found_item_assigned_to_another_officer_is_excluded(self):
        lost, _ = self.approve("green wallet")
        eligible, _ = self.approve("wallet with a patch", found=True)
        self.approve("similar wallet", found=True, officer="other")
        self.run_jobs(3)
        candidate, = self.rank(lost)
        self.assertEqual(candidate.found_report_id, eligible)
        self.assertEqual(self.rank(lost, "other"), [])
        self.assertEqual(set(candidate.model_dump()), {
            "lost_report_id", "lost_revision_id", "found_report_id",
            "found_revision_id", "similarity_score",
        })

    def test_only_the_filtered_unicode_payload_is_hashed_and_sent(self):
        _, rev = self.approve(
            "Ayşe Yılmaz’ın mavi çantası; ayse@example.invalid; "
            "pasaport no: U1234567; kırmızı etiket"
        )
        expected = "description: mavi çantası kırmızı etiket"
        provider = Mock(return_value=self.vector())
        self.assertEqual(process_one(provider, SETTINGS), "recorded")
        provider.assert_called_once_with(expected, SETTINGS)
        digest = hashlib.sha256(expected.encode("utf-8")).hexdigest()
        self.assertEqual(admin(
            "select encode(input_hash,'hex') from campus.report_embeddings "
            f"where revision_id='{rev}' and status='READY'"
        ), digest)

    def test_inclusive_threshold_and_failed_replacement(self):
        lost, _ = self.approve("bag")
        boundary = self.vector(7, 7)
        # The dot product is 7 and the found vector has magnitude 10.
        boundary[self.axis + 2 : self.axis + 4] = [1.0, 1.0]
        item, _ = self.approve("boundary", found=True, vector=boundary)
        self.run_jobs(2)
        candidate, = self.rank(lost)
        self.assertAlmostEqual(candidate.similarity_score, 0.70)
        self.approve("replacement", report=item, found=True, vector=[])
        self.assertEqual(self.rank(lost), [])
        self.run_jobs(1)
        self.assertEqual(self.rank(lost), [])

    def test_cap_and_tie_break(self):
        lost, _ = self.approve("book")
        ids = [
            self.approve(f"book {i}", found=True, vector=self.vector(4, 3))[0]
            for i in range(21)
        ]
        best, _ = self.approve("best book", found=True)
        self.run_jobs(23)
        self.assertEqual(
            [r.found_report_id for r in self.rank(lost)], [best, *sorted(ids)[:19]]
        )

    def test_model_mismatch_rolls_back_then_correct_worker_hash_matches(self):
        _, rev = self.approve("Mavi çanta")
        provider = Mock(return_value=self.vector())
        with self.assertRaisesRegex(ValueError, "model"):
            process_one(provider, EmbeddingSettings(model="different"))
        provider.assert_not_called()
        self.assertEqual(admin(
            "select status, attempt_count, claim_token is null from "
            f"campus.report_embeddings where revision_id='{rev}'"
        ), "PENDING|0|t")
        self.assertEqual(process_one(provider, SETTINGS), "recorded")
        provider.assert_called_once_with("description: Mavi çanta", SETTINGS)
        digest = hashlib.sha256(provider.call_args.args[0].encode("utf-8")).hexdigest()
        self.assertEqual(admin(
            "select status, attempt_count, model, encode(input_hash,'hex') "
            f"from campus.report_embeddings where revision_id='{rev}'"
        ), f"READY|1|{SETTINGS.model}|{digest}")

    def test_rejection_tracks_both_inputs_and_confirmation_is_final(self):
        lost, original = self.approve("red bag")
        item, _ = self.approve("found bag", found=True)
        self.run_jobs(2)

        def decide(verdict):
            candidate, = self.rank(lost)
            with app_transaction("officer") as db:
                one(
                    db, "select campus.decide_match(%s,%s,%s,%s,%s,%s)",
                    lost, item, candidate.lost_revision_id, candidate.found_revision_id,
                    verdict, "Desk" if verdict == "CONFIRMED" else None,
                )

        decide("REJECTED")
        self.assertEqual(self.rank(lost), [])
        _, same = self.approve("red  bag", report=lost)
        self.run_jobs(1)
        expected = hashlib.sha256(b"description: red bag").hexdigest()
        for revision in (original, same):
            self.assertEqual(admin(
                "select encode(input_hash,'hex') from campus.report_embeddings "
                f"where revision_id='{revision}'"
            ), expected)
        self.assertEqual(self.rank(lost), [])
        self.approve("blue bag", report=lost)
        self.assertEqual(self.rank(lost), [])
        self.run_jobs(1)
        decide("REJECTED")
        self.assertEqual(self.rank(lost), [])
        self.approve("new bag", found=True, report=item)
        self.assertEqual(self.rank(lost), [])
        self.run_jobs(1)
        decide("CONFIRMED")
        self.assertEqual(self.rank(lost), [])

    def test_late_response_and_repeated_processing(self):
        lost, old = self.approve("old book")
        item, _ = self.approve("book", found=True)

        def late(text, settings):
            self.approve("new book", report=lost)
            return self.vector()

        self.assertEqual(process_one(late, SETTINGS), "discarded")
        self.run_jobs(2)
        self.assertEqual(process_one(late, SETTINGS), "unclaimed")
        candidate, = self.rank(lost)
        self.assertNotEqual(candidate.lost_revision_id, old)
        self.assertEqual(candidate.found_report_id, item)
        self.assertEqual(admin(
            "select count(*) from campus.report_embeddings "
            f"where revision_id='{candidate.lost_revision_id}'"
        ), "1")

    def test_overlapping_claims_and_expired_token(self):
        self.approve("wallet")
        self.approve("black wallet", found=True)
        with worker_transaction() as first:
            old = first.execute("select * from campus.claim_embedding()").fetchone()
            with worker_transaction() as second:
                other = second.execute(
                    "select * from campus.claim_embedding()"
                ).fetchone()
                self.assertNotEqual(old[0], other[0])
                second.execute(
                    "select campus.finish_embedding(%s,%s,%s::real[])",
                    (other[0], other[1], self.vector()),
                )
        admin(
            "update campus.report_embeddings set claim_expires_at=now() "
            f"where revision_id='{old[0]}'"
        )
        self.run_jobs(1)
        self.assertEqual(admin(
            "select status, attempt_count from campus.report_embeddings "
            f"where revision_id='{old[0]}'"
        ), "READY|2")

    def test_late_worker_cannot_replace_reclaimed_result(self):
        lost, _ = self.approve("umbrella")
        self.run_jobs(1)
        item, rev = self.approve("found umbrella", found=True)

        def delayed_response(text, settings):
            admin(
                "update campus.report_embeddings set claim_expires_at=now() "
                f"where revision_id='{rev}'"
            )
            self.run_jobs(1)
            return self.vector(0, 1)

        self.assertEqual(process_one(delayed_response, SETTINGS), "discarded")
        candidate, = self.rank(lost)
        self.assertEqual(candidate.found_report_id, item)
        self.assertAlmostEqual(candidate.similarity_score, 1.0)

    def test_permanent_provider_failure_is_terminal_after_one_attempt(self):
        constraint = admin("""
            select pg_get_constraintdef(oid) from pg_constraint
            where conrelid='campus.report_embeddings'::regclass
              and contype='c' and pg_get_constraintdef(oid) like '%TIMEOUT%'
        """)
        if constraint and "PROVIDER_PERMANENT" not in constraint:
            self.skipTest(
                "Blocked by foundation error_code constraint: PROVIDER_PERMANENT"
            )
        _, rev = self.approve("striped notebook")
        provider = Mock(side_effect=EmbeddingError("PROVIDER_PERMANENT"))
        self.assertEqual(process_one(provider, SETTINGS), "recorded")
        self.assertEqual(admin(
            "select status, error_code, attempt_count, claim_token is null "
            f"from campus.report_embeddings where revision_id='{rev}'"
        ), "FAILED|PROVIDER_PERMANENT|1|t")
        admin(
            "update campus.report_embeddings set next_attempt_at=now() "
            f"where revision_id='{rev}'"
        )
        self.assertEqual(process_one(provider, SETTINGS), "unclaimed")
        provider.assert_called_once()

    def test_transient_provider_failure_can_recover(self):
        _, rev = self.approve("striped scarf")
        provider = Mock(side_effect=[EmbeddingError("PROVIDER"), self.vector()])
        self.assertEqual(process_one(provider, SETTINGS), "recorded")
        state = (
            "select status, error_code, attempt_count from campus.report_embeddings "
            f"where revision_id='{rev}'"
        )
        self.assertEqual(admin(state), "PENDING|PROVIDER|1")
        self.assertEqual(process_one(provider, SETTINGS), "unclaimed")
        admin(
            "update campus.report_embeddings set next_attempt_at=now() "
            f"where revision_id='{rev}'"
        )
        self.assertEqual(process_one(provider, SETTINGS), "recorded")
        self.assertEqual(admin(state), "READY||2")
        self.assertEqual(provider.call_count, 2)

    def test_expired_fifth_claim_exhausts_without_another_provider_call(self):
        _, rev = self.approve("orange case")
        for attempt in range(1, 6):
            with worker_transaction() as db:
                job = db.execute("select * from campus.claim_embedding()").fetchone()
                self.assertEqual((job[0], job[4]), (rev, attempt))
            admin(
                "update campus.report_embeddings set claim_expires_at=now() "
                f"where revision_id='{rev}'"
            )
        provider = Mock()
        self.assertEqual(process_one(provider, SETTINGS), "unclaimed")
        provider.assert_not_called()
        self.assertEqual(admin(
            "select status, error_code, attempt_count from campus.report_embeddings "
            f"where revision_id='{rev}'"
        ), "FAILED|EXHAUSTED|5")

    def test_retry_budget_no_safe_input_and_invalid_vector(self):
        _, empty = self.approve("contact alice@example.invalid")
        provider = Mock(side_effect=TimeoutError("private"))
        self.assertEqual(process_one(provider, SETTINGS), "unclaimed")
        provider.assert_not_called()

        def state(rev):
            return admin(
                "select status, error_code, attempt_count "
                f"from campus.report_embeddings where revision_id='{rev}'"
            )

        self.assertEqual(state(empty), "FAILED|NO_SAFE_INPUT|0")
        _, bad = self.approve("bad vector", vector=[0] * 1536)
        self.run_jobs(1)
        self.assertEqual(state(bad), "FAILED|INVALID_VECTOR|1")
        _, retry = self.approve("retry")
        for attempt in range(1, 6):
            self.assertEqual(process_one(provider, SETTINGS), "recorded")
            if attempt < 5:
                self.assertEqual(state(retry), f"PENDING|TIMEOUT|{attempt}")
                self.assertEqual(process_one(provider, SETTINGS), "unclaimed")
                delay = admin(
                    "select extract(epoch from next_attempt_at - updated_at) "
                    f"from campus.report_embeddings where revision_id='{retry}'"
                )
                self.assertAlmostEqual(float(delay), 30 * attempt, delta=1)
                admin(
                    "update campus.report_embeddings set next_attempt_at=now() "
                    f"where revision_id='{retry}'"
                )
        self.assertEqual(state(retry), "FAILED|TIMEOUT|5")
        self.assertEqual(provider.call_count, 5)
