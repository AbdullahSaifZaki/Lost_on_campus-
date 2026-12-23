"""Local text, provider and worker checks. No database or API key required."""

import json
import os
import unittest
from contextlib import contextmanager
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import httpx2
import openai
import psycopg
from pydantic import ValidationError

from backend.config import WorkflowSettings
from backend.database import embedding_worker as worker
from backend.database.reports import Snapshot
from backend.schemas import (
    ItemAttributes,
    ReviewedDraft,
    SavedDraft,
    ValidationResult,
)
from backend.services.embeddings import (
    EmbeddingError,
    EmbeddingSettings,
    embed,
    embedding_text,
    openai_provider,
)
from backend.services.reports import ReportAdapters, Reports
from tests.test_graph import fixture

EMPTY = ItemAttributes(category=None, color=None, brand=None, distinctive_features=None)
SETTINGS = EmbeddingSettings()
VECTOR = [1.0] + [0.0] * (SETTINGS.dimensions - 1)


class TextTests(unittest.TestCase):
    def test_fixed_order_and_empty_fields(self):
        attrs = ItemAttributes(
            brand=" Sony ",
            color="black",
            category="headphones",
            distinctive_features="cracked\n  hinge",
        )
        expected = (
            "description: Black headphones\ncategory: headphones\ncolor: black\n"
            "brand: Sony\ndistinctive_features: cracked hinge"
        )
        self.assertEqual(embedding_text(" Black\t headphones ", attrs), expected)
        self.assertEqual(embedding_text("Black headphones", attrs), expected)
        self.assertEqual(attrs.brand, " Sony ")
        self.assertEqual(embedding_text("bag", EMPTY), "description: bag")
        self.assertIsNone(embedding_text("  ", EMPTY))
        self.assertIsNone(embedding_text(None, EMPTY))

    def test_private_values_are_omitted_from_every_input_field(self):
        for private in (
            "mail box@example.invalid",
            "box＠example.invalid",
            "call +90 (555) 123-45-67",
            "student ID: AB12345",
            "ID number: ABC123",
            "ID no: ABC123",
            "finder: Test Student",
            "finder_info: Test Student",
            "contact_info: Test Student",
            "private_photo_ref: ABC",
            "abcdabcd-abcd-abcd-abcd-abcdabcdabcd",
            "Öğrenci numarası: 12345",
            "private/photos/bag",
            "https://example.invalid/private",
            "blob_key: ABC",
            "photo_id: xyz",
            "serial: ABCD",
            "hidden\x00text",
            "hidden\u200btext",
        ):
            with self.subTest(value=private):
                self.assertIsNone(embedding_text(private, EMPTY))
                for field in ItemAttributes.model_fields:
                    attrs = EMPTY.model_copy(update={field: private})
                    self.assertEqual(embedding_text("bag", attrs), "description: bag")

    def test_unknown_or_unusable_description_still_allows_safe_attributes(self):
        attrs = EMPTY.model_copy(update={"category": "phone", "color": "blue"})
        self.assertEqual(
            embedding_text("contact me", attrs), "category: phone\ncolor: blue"
        )
        self.assertIsNone(embedding_text("x" * 8000, EMPTY))

    def test_english_and_turkish_personal_data_in_every_field(self):
        for private in (
            "Alice Morgan", "O'Neil Smith", "S. Johnson", "Name: robin",
            "Alice Green", "Alice\nMorgan", "jane.doe [at] example [dot] invalid",
            "Ayşe Yılmaz", "ÖZGÜR ŞAHİN", "İsim: çağla", "Ad Soyad: ali ışık",
            "Bulan kişi: Özge Işık", "Found by: Test Student",
            "+90 (532) 555-01-42", "Tel: 0532.555.01.42", "+1 202 555 0134",
            "alice.morgan+campus@example.invalid", "ışık＠örnek.invalid",
            "E-posta: ayse at example dot invalid", "student_id=ABC-1234",
            "Öğrenci no: 2026-12345", "T.C. Kimlik No: 111 111 111 11",
            "Passport number: X12345678", "Pasaport No: U-1234567", "AB1234567",
            "4111 1111 1111 1111", "5555-5555-5555-4444", "4242424242424242",
            "IBAN: TR00 0000 0000 0000 0000 0000 00", "IMEI: 123456789012345",
            "Özel fotoğraf: private/uploads/test.jpg", "photo_ref=abc_123",
            "s3://synthetic-bucket/items/test.png", "DOB: 1999-04-03",
            "Doğum tarihi: 03.04.1999", "Adres: Örnek Sokak 3",
        ):
            with self.subTest(private=private):
                self.assertIsNone(embedding_text(private, EMPTY))
                for field in ItemAttributes.model_fields:
                    attrs = EMPTY.model_copy(update={field: private})
                    self.assertIsNone(embedding_text(None, attrs))

    def test_unicode_phone_and_card_separators_in_every_field(self):
        for separator in (
            "-", "\u2010", "\u2011", "\u2012", "\u2013", "\u2014", "\u2015",
            "\u2043", "\u2212", "\u2e3a", "\u2e3b", "\ufe63", "\uff0d",
            "\u00a0", "\u2007", "\u2009",
            "\u202f", "\u3000", "\u202f\u2013\u00a0",
        ):
            for groups in (("+1", "202", "555", "0148"), ("4242",) * 4):
                private = separator.join(groups)
                with self.subTest(separator=ascii(separator), groups=groups):
                    self.assertIsNone(embedding_text(private, EMPTY))
                    for field in ItemAttributes.model_fields:
                        attrs = EMPTY.model_copy(update={field: private})
                        self.assertIsNone(embedding_text(None, attrs))

    def test_mixed_unicode_numbers_leave_item_details_in_every_field(self):
        numbers = "+１‑２０２−５５５–０１４８, 4242–4242—4242\u20074242"
        for field, detail in (
            ("description", "mavi çanta 🌸"),
            ("category", "headphones"),
            ("color", "blue"),
            ("brand", "Sony"),
            ("distinctive_features", "WH-1000XM5 kırık menteşe"),
        ):
            value = f"{detail} {numbers} red patch"
            with self.subTest(field=field):
                if field == "description":
                    result = embedding_text(value, EMPTY)
                else:
                    attrs = EMPTY.model_copy(update={field: value})
                    result = embedding_text(None, attrs)
                self.assertEqual(result, f"{field}: {detail} red patch")
        self.assertIsNone(embedding_text(numbers, EMPTY))

    def test_recognizable_hyphenated_names_are_removed(self):
        self.assertIsNone(embedding_text("Anne-Marie\nSmith", EMPTY))
        for name in ("Ayşe-Yılmaz", "Elif‑Şahin", "Anne-Marie", "John‐Smith"):
            with self.subTest(name=name):
                self.assertIsNone(embedding_text(name, EMPTY))
                attrs = EMPTY.model_copy(update={"brand": f"Acme, {name}"})
                self.assertEqual(
                    embedding_text(f"blue bag {name} red patch", attrs),
                    "description: blue bag red patch\nbrand: Acme",
                )

    def test_hyphenated_products_and_model_punctuation_are_preserved(self):
        for detail in (
            "Ray-Ban", "Hewlett-Packard", "Faber-Castell", "USB-C",
            "T-shirt", "Sony WH-1000XM5", "Acme WH‐1000XM5", "blue–green",
            "A−17 sticker", "lens 18–55 mm", "Wi-Fi", "X-Pro3",
        ):
            with self.subTest(detail=detail):
                attrs = EMPTY.model_copy(update={"brand": detail})
                self.assertEqual(
                    embedding_text(f"{detail}, +1‑202‑555‑0148", attrs),
                    f"description: {detail}\nbrand: {detail}",
                )

    def test_model_suffix_before_a_phone_or_card_is_preserved(self):
        for model in ("Sony WH-1000XM5", "Samsung Galaxy S24", "A−17"):
            for private in ("+1‑202‑555‑0148", "4242–4242–4242–4242"):
                with self.subTest(model=model, private=private):
                    self.assertEqual(
                        embedding_text(f"{model} {private}", EMPTY),
                        f"description: {model}",
                    )

    def test_multiple_identifiers_are_removed_without_losing_item_details(self):
        attrs = ItemAttributes(
            category="bag", color="blue", brand="The North Face, owner: Alice Morgan",
            distinctive_features=(
                "Kırık fermuar; Öğrenci no: 202612345; +90 (532) 555 01 42; "
                "kırmızı yıldız ⭐; kart no: 4111 1111 1111 1111"
            ),
        )
        text = (
            "Ayşe Yılmaz’ın mavi çantası, ayse@example.invalid, "
            "leather strap; passport: U12345678; private/photos/test.jpg"
        )
        expected = (
            "description: mavi çantası leather strap\ncategory: bag\ncolor: blue\n"
            "brand: The North Face\n"
            "distinctive_features: Kırık fermuar kırmızı yıldız ⭐"
        )
        self.assertEqual(embedding_text(text, attrs), expected)
        self.assertEqual(embedding_text(text, attrs), expected)
        self.assertEqual(
            embedding_text("Jane Doe's wallet +1 202 555 0134 red patch", EMPTY),
            "description: wallet red patch",
        )
        self.assertEqual(
            embedding_text("Yırtık askı - öğrenci no 12345 - mavi toka", EMPTY),
            "description: Yırtık askı mavi toka",
        )

    def test_only_private_or_blank_information_has_no_payload(self):
        attrs = ItemAttributes(
            category=" ", color="\t", brand="Alice Morgan",
            distinctive_features="finder: Ada Test; 4111-1111-1111-1111",
        )
        self.assertIsNone(embedding_text(" \n\t ", attrs))
        self.assertIsNone(embedding_text("Ayşe Yılmaz; ayse@example.invalid", attrs))
        self.assertIsNone(
            embedding_text("Jane Doe, a@example.invalid or 555-1234", attrs)
        )

    def test_preserves_product_names_and_unicode_item_details(self):
        for text in (
            "Samsung Galaxy S24", "Nike Air Max", "Apple Watch", "Sony WH-1000XM5",
            "Apple AirPods Pro", "HP Pavilion 15", "Microsoft Surface Pro",
            "Siyah/beyaz çanta", "İşlemeli çiçek 🌸", "A-17 sticker", "id card",
            "赤いかばん", "Kırık sağ menteşe", "Café desenli kılıf",
        ):
            with self.subTest(text=text):
                self.assertEqual(embedding_text(text, EMPTY), f"description: {text}")

    def test_filters_complete_input_before_applying_the_character_limit(self):
        room = 8000 - len("description: ")
        exact = "ç" * room
        self.assertEqual(embedding_text(exact, EMPTY), f"description: {exact}")
        self.assertEqual(
            embedding_text(exact + " extra", EMPTY), f"description: {exact}"
        )
        # The email begins inside the limit but its domain lies beyond it.
        prefix = "ğ" * (room - 6)
        mixed = f"{prefix} synthetic.mail@example.invalid yıldız"
        self.assertEqual(embedding_text(mixed, EMPTY), f"description: {prefix}")
        # Removing the leading metadata must leave room for the final word.
        mixed = f"owner: Ayşe Yılmaz; {prefix} çanta"
        self.assertEqual(embedding_text(mixed, EMPTY), f"description: {prefix} çanta")
        attrs = EMPTY.model_copy(update={"color": "blue"})
        text = embedding_text("x" * (room - len("\ncolor: blue")), attrs)
        self.assertEqual(len(text), 8000)
        self.assertTrue(text.endswith("\ncolor: blue"))


class ApprovalTests(unittest.IsolatedAsyncioTestCase):
    async def test_human_approval_passes_only_filtered_text_to_storage(self):
        draft = SavedDraft.model_validate(fixture("found_draft"))
        request = ReviewedDraft(
            edit_version=draft.edit_version, editable=draft.editable.model_dump()
        )
        workflow = Mock(settings=WorkflowSettings())
        workflow.validate_report = AsyncMock(
            return_value=ValidationResult(can_approve=True, issues=[])
        )
        service = Reports(workflow, ReportAdapters(embedding_text=embedding_text))
        expected = (
            "description: Dark bag with a patch\ncategory: bag\nbrand: Human correction"
        )
        for sensitivity, safe_text in [
            ("UNCLASSIFIED", expected), ("CLEARED", expected), ("SENSITIVE", None)
        ]:
            snapshot = Snapshot(draft, sensitivity, None, "private/image", "image/jpeg")
            with (
                self.subTest(sensitivity=sensitivity),
                patch("backend.database.reports.read_revision", return_value=snapshot),
                patch("backend.database.reports.commit_approval") as commit,
            ):
                await service.approve(
                    "test", draft.report_id, draft.revision_id, request
                )
                commit.assert_awaited_once_with("test", draft, safe_text)


class ProviderTests(unittest.TestCase):
    def sdk_provider(self, respond):
        client = self.enterContext(
            openai.OpenAI(
                api_key="synthetic",
                base_url="https://test.invalid/",
                http_client=httpx2.Client(transport=httpx2.MockTransport(respond)),
            )
        )
        return openai_provider(client)

    def test_one_request_with_exact_text_and_configuration(self):
        settings = EmbeddingSettings(model="synthetic", dimensions=2, timeout=3)
        response = httpx2.Response(200, json={
            "model": settings.model,
            "data": [{"object": "embedding", "index": 0, "embedding": [3, 4]}],
        })
        transport = Mock(return_value=response)
        text = "description: Çanta\ncolor: blue"
        result = embed(text, self.sdk_provider(transport), settings)
        self.assertEqual(result, [3.0, 4.0])
        transport.assert_called_once()
        request = transport.call_args.args[0]
        self.assertEqual(request.extensions["timeout"]["read"], settings.timeout)
        self.assertEqual(json.loads(request.content), {
            "input": text,
            "model": settings.model,
            "dimensions": settings.dimensions,
            "encoding_format": "float",
        })

    def test_bad_settings(self):
        for options in (
            {"timeout": 0}, {"timeout": 120}, {"timeout": float("nan")},
            {"model": " "}, {"dimensions": -1},
        ):
            with self.subTest(options=options), self.assertRaises(ValidationError):
                EmbeddingSettings(**options)

    def test_invalid_vectors_never_reach_storage(self):
        for values in (
            [], None, VECTOR[:-1], VECTOR + [0], [0.0] * 1536,
            *([value] + VECTOR[1:] for value in (
                float("nan"), float("inf"), -float("inf"), 1e100, 1e-100, "1", True,
            )),
        ):
            with self.subTest(first=values and values[0]):
                with self.assertRaisesRegex(EmbeddingError, "^INVALID_VECTOR$"):
                    embed("safe", Mock(return_value=values), SETTINGS)

    def test_unusable_input_skips_provider(self):
        provider = Mock()
        for text in (" \n", "bad\x00", "x" * 8001):
            with self.assertRaisesRegex(EmbeddingError, "NO_SAFE_INPUT"):
                embed(text, provider, SETTINGS)
        provider.assert_not_called()

    def test_malformed_sdk_response(self):
        settings = EmbeddingSettings(dimensions=2)
        item = {"index": 0, "embedding": [1, 0]}
        transport = Mock()
        provider = self.sdk_provider(transport)
        for body in (
            {"model": "unknown", "data": [item]},
            {"model": settings.model, "data": []},
            {"model": settings.model, "data": [item, item]},
            {"model": settings.model, "data": [None]},
            {"model": settings.model, "data": [{**item, "index": 1}]},
            {"model": settings.model, "data": [{**item, "index": False}]},
            {"model": settings.model, "data": [{"index": 0, "embedding": [True, 0]}]},
        ):
            transport.return_value = httpx2.Response(200, json=body)
            with self.subTest(body=body), self.assertRaisesRegex(
                EmbeddingError, "^INVALID_VECTOR$"
            ):
                embed("safe", provider, settings)

    def test_provider_errors_are_safe_and_not_retried_in_process(self):
        for status, code in [
            (408, "TIMEOUT"), (409, "PROVIDER"), (429, "PROVIDER"),
            (500, "PROVIDER"), (503, "PROVIDER"), (400, "PROVIDER_PERMANENT"),
            (401, "PROVIDER_PERMANENT"), (403, "PROVIDER_PERMANENT"),
            (404, "PROVIDER_PERMANENT"), (422, "PROVIDER_PERMANENT"),
        ]:
            transport = Mock(return_value=httpx2.Response(status, text="private"))
            with self.subTest(status=status), self.assertRaisesRegex(
                EmbeddingError, f"^{code}$"
            ):
                embed("safe", self.sdk_provider(transport), SETTINGS)
            transport.assert_called_once()

    def test_permanent_provider_details_do_not_escape_the_adapter(self):
        for status, provider_code in [
            (401, "invalid_api_key"), (404, "model_not_found"),
            (400, "invalid_request_error"), (429, "insufficient_quota"),
        ]:
            response = httpx2.Response(status, json={
                "error": {"message": "synthetic private details", "code": provider_code}
            })
            transport = Mock(return_value=response)
            with self.subTest(status=status), self.assertRaisesRegex(
                EmbeddingError, "^PROVIDER_PERMANENT$"
            ) as caught:
                embed("safe", self.sdk_provider(transport), SETTINGS)
            self.assertTrue(caught.exception.__suppress_context__)
            transport.assert_called_once()

    def test_sdk_connection_and_timeout_errors(self):
        for error, code in [
            (httpx2.ReadTimeout("private"), "TIMEOUT"),
            (httpx2.ConnectError("private"), "PROVIDER"),
        ]:
            transport = Mock(side_effect=error)
            with self.subTest(code=code), self.assertRaisesRegex(
                EmbeddingError, f"^{code}$"
            ):
                embed("safe", self.sdk_provider(transport), SETTINGS)
            transport.assert_called_once()


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.revision, self.token = uuid4(), uuid4()
        self.claim = Mock()
        self.finish = Mock()
        self.claim.execute.return_value.fetchone.return_value = (
            self.revision, self.token, SETTINGS.model, "description: bag", 1
        )
        self.events = []
        connections = iter([self.claim, self.finish])

        @contextmanager
        def transaction():
            self.events.append("begin")
            yield next(connections)
            self.events.append("commit")

        self.enterContext(patch.object(worker, "worker_transaction", transaction))

    def test_commit_before_request_then_finish_the_same_job(self):
        def provider(text, settings):
            self.events.append("provider")
            self.assertEqual(text, "description: bag")
            return VECTOR

        self.assertEqual(worker.process_one(provider, SETTINGS), "recorded")
        self.assertEqual(
            self.events, ["begin", "commit", "provider", "begin", "commit"]
        )
        self.assertEqual(
            self.finish.execute.call_args.args[1],
            (self.revision, self.token, VECTOR, None),
        )

    def test_no_claim_commits_without_calling_provider(self):
        self.claim.execute.return_value.fetchone.return_value = None
        provider = Mock()
        self.assertEqual(worker.process_one(provider, SETTINGS), "unclaimed")
        self.assertEqual(self.events, ["begin", "commit"])
        provider.assert_not_called()
        self.finish.execute.assert_not_called()

    def test_timeout_records_only_the_code(self):
        provider = Mock(side_effect=TimeoutError("private"))
        self.assertEqual(worker.process_one(provider, SETTINGS), "recorded")
        self.assertEqual(
            self.finish.execute.call_args.args[1],
            (self.revision, self.token, None, "TIMEOUT"),
        )

    def test_expired_claim_discards_response(self):
        self.finish.execute.side_effect = psycopg.errors.RaiseException(
            info={ord("M"): b"invalid or expired claim"}
        )
        self.assertEqual(worker.process_one(worker._stub, SETTINGS), "discarded")
        self.finish.execute.assert_called_once()

    def test_late_response_is_discarded_without_resubmission(self):
        self.finish.execute.side_effect = psycopg.errors.RaiseException(
            info={ord("M"): b"obsolete job"}
        )
        provider = Mock(return_value=VECTOR)
        self.assertEqual(worker.process_one(provider, SETTINGS), "discarded")
        provider.assert_called_once()
        self.finish.execute.assert_called_once()

    def test_invalid_vector_records_only_permanent_failure(self):
        outcome = worker.process_one(Mock(return_value=[]), SETTINGS)
        self.assertEqual(outcome, "recorded")
        self.assertEqual(
            self.finish.execute.call_args.args[1],
            (self.revision, self.token, None, "INVALID_VECTOR"),
        )

    def test_permanent_failure_is_recorded_on_the_first_attempt(self):
        response = httpx2.Response(401, text="synthetic private credentials")
        transport = Mock(return_value=response)
        with openai.OpenAI(
            api_key="synthetic",
            base_url="https://test.invalid/",
            http_client=httpx2.Client(transport=httpx2.MockTransport(transport)),
        ) as client:
            outcome = worker.process_one(openai_provider(client), SETTINGS)
        self.assertEqual(outcome, "recorded")
        transport.assert_called_once()
        self.finish.execute.assert_called_once()
        self.assertEqual(
            self.finish.execute.call_args.args[1],
            (self.revision, self.token, None, "PROVIDER_PERMANENT"),
        )

    def test_missing_database_support_does_not_expose_job_details(self):
        self.finish.execute.side_effect = psycopg.errors.CheckViolation("private row")
        provider = Mock(side_effect=EmbeddingError("PROVIDER_PERMANENT"))
        with self.assertRaisesRegex(
            RuntimeError, "^Database rejected PROVIDER_PERMANENT\\.$"
        ) as caught:
            worker.process_one(provider, SETTINGS)
        self.assertTrue(caught.exception.__suppress_context__)
        provider.assert_called_once()
        self.finish.execute.assert_called_once()

    def test_unexpected_provider_details_never_reach_storage(self):
        provider = Mock(side_effect=RuntimeError("private service response"))
        self.assertEqual(worker.process_one(provider, SETTINGS), "recorded")
        self.assertEqual(
            self.finish.execute.call_args.args[1],
            (self.revision, self.token, None, "PROVIDER"),
        )
        provider.assert_called_once()

    def test_provider_cannot_supply_arbitrary_job_error_text(self):
        provider = Mock(side_effect=EmbeddingError("unexpected provider detail"))
        self.assertEqual(worker.process_one(provider, SETTINGS), "recorded")
        self.assertEqual(
            self.finish.execute.call_args.args[1],
            (self.revision, self.token, None, "PROVIDER"),
        )

    def test_incompatible_dimensions_do_not_claim_a_job(self):
        provider = Mock()
        with self.assertRaisesRegex(ValueError, "dimensions"):
            worker.process_one(provider, EmbeddingSettings(dimensions=2))
        self.assertEqual(self.events, [])
        provider.assert_not_called()

    def test_unexpected_database_error_is_not_swallowed(self):
        self.finish.execute.side_effect = psycopg.errors.RaiseException("other")
        with self.assertRaises(psycopg.errors.RaiseException):
            worker.process_one(worker._stub, SETTINGS)

    def test_real_worker_requires_a_nonblank_key_before_claiming(self):
        for env in ({}, {"OPENAI_API_KEY": ""}, {"OPENAI_API_KEY": " \t "}):
            with (
                self.subTest(env=env),
                patch.dict(os.environ, env, clear=True),
                patch("sys.argv", ["worker", "--once"]),
                patch("openai.OpenAI") as client,
            ):
                with self.assertRaises(SystemExit) as error:
                    worker.main()
                self.assertEqual(str(error.exception), "Embedding worker unavailable.")
                client.assert_not_called()
                self.assertEqual(self.events, [])

    def test_local_stub_command_needs_no_api_key(self):
        with (
            patch.dict(
                os.environ, LOC_DATABASE_TEST="1", DB_HOST="127.0.0.1", clear=True
            ),
            patch("sys.argv", ["worker", "--once", "--stub"]),
            patch("openai.OpenAI") as client,
            patch("builtins.print") as output,
        ):
            worker.main()
            client.assert_not_called()
            output.assert_called_once_with("recorded")
        self.assertEqual(self.finish.execute.call_args.args[1][2], VECTOR)

    def test_stub_command_requires_test_environment(self):
        with (
            patch.dict(os.environ, clear=True),
            patch("sys.argv", ["worker", "--once", "--stub"]),
            patch("sys.stderr"),
            self.assertRaises(SystemExit),
        ):
            worker.main()
        self.assertEqual(self.events, [])
