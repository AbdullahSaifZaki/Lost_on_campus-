"""Normalizer tests: pure function, shared fixtures, no database or API key."""

import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock

from backend.config import WorkflowSettings
from backend.schemas import (
    ExtractionInput,
    ExtractionResult,
    ItemAttributes,
    NormalizationFlag,
    NormalizationResult,
    SavedDraft,
    ValidationResult,
)
from backend.workflow import normalizer
from backend.workflow.graph import ReportWorkflow, WorkflowNodes
from backend.workflow.normalizer import (
    CANONICAL_CATEGORIES,
    CANONICAL_COLORS,
    normalize_item,
)


def fixture(name):
    return json.loads((Path(__file__).parent / "fixtures" / f"{name}.json").read_text())


def attrs(category=None, color=None, brand=None, distinctive_features=None):
    return ItemAttributes(
        category=category,
        color=color,
        brand=brand,
        distinctive_features=distinctive_features,
    )


class VocabularyTests(unittest.TestCase):
    def test_canonical_choices_are_frozensets_in_lookup_form(self):
        for values in (CANONICAL_CATEGORIES, CANONICAL_COLORS):
            self.assertIsInstance(values, frozenset)
            self.assertTrue(values)
            for value in values:
                self.assertEqual(value, " ".join(value.split()).casefold())

    def test_every_canonical_value_maps_to_itself(self):
        for value in CANONICAL_CATEGORIES:
            self.assertEqual(normalize_item(attrs(category=value)).attributes.category, value)
        for value in CANONICAL_COLORS:
            self.assertEqual(normalize_item(attrs(color=value)).attributes.color, value)

    def test_conflicting_aliases_are_rejected(self):
        with self.assertRaises(ValueError):
            normalizer._build_index({"bag": ("tote",), "clothing": ("Tote",)})

    def test_version_is_recorded(self):
        self.assertTrue(normalizer.VOCABULARY_VERSION)


class NormalizeItemTests(unittest.TestCase):
    def test_canonical_values_ignore_case_and_whitespace(self):
        result = normalize_item(attrs(category=" Headphones ", color="BLACK"))
        self.assertEqual(result.attributes.category, "headphones")
        self.assertEqual(result.attributes.color, "black")
        self.assertEqual(result.flags, [])

    def test_aliases_map_to_canonical_values(self):
        result = normalize_item(attrs(category="Headset", color=" Navy\tBlue "))
        self.assertEqual(result.attributes.category, "headphones")
        self.assertEqual(result.attributes.color, "blue")
        self.assertEqual(result.flags, [])

    def test_internal_whitespace_is_collapsed_for_lookup(self):
        result = normalize_item(attrs(category="mobile \n  phone"))
        self.assertEqual(result.attributes.category, "phone")

    def test_unknown_values_are_null_and_flagged_with_the_raw_value(self):
        result = normalize_item(attrs(category="  Unlisted item ", color="unsure"))
        self.assertIsNone(result.attributes.category)
        self.assertIsNone(result.attributes.color)
        self.assertEqual(
            result.flags,
            [
                NormalizationFlag(
                    field="category", reason="unknown", original_value="  Unlisted item "
                ),
                NormalizationFlag(field="color", reason="unknown", original_value="unsure"),
            ],
        )

    def test_missing_and_blank_values_become_null_without_flags(self):
        for blank in (None, "", "   ", "\t\n"):
            with self.subTest(blank=blank):
                result = normalize_item(attrs(blank, blank, blank, blank))
                self.assertEqual(result.attributes, attrs())
                self.assertEqual(result.flags, [])

    def test_display_text_is_trimmed_but_otherwise_preserved(self):
        result = normalize_item(
            attrs(brand=" Sony ", distinctive_features=" A-17 sticker, cracked hinge ")
        )
        self.assertEqual(result.attributes.brand, "Sony")
        self.assertEqual(
            result.attributes.distinctive_features, "A-17 sticker, cracked hinge"
        )

    def test_display_text_keeps_case_spelling_and_inner_spacing(self):
        result = normalize_item(attrs(brand="bang & OLUFSEN", distinctive_features="ID  #4"))
        self.assertEqual(result.attributes.brand, "bang & OLUFSEN")
        self.assertEqual(result.attributes.distinctive_features, "ID  #4")

    def test_input_is_left_unchanged(self):
        raw = attrs(" Headset ", "unsure", " Sony ", " cracked ")
        before = raw.model_dump()
        normalize_item(raw)
        self.assertEqual(raw.model_dump(), before)

    def test_normalizing_twice_is_stable(self):
        for raw in (
            attrs(" Headset ", "GREY", " Sony ", " sticker "),
            attrs("Unlisted item", "unsure", None, "  "),
        ):
            with self.subTest(raw=raw):
                first = normalize_item(raw)
                second = normalize_item(first.attributes)
                self.assertEqual(second.attributes, first.attributes)
                self.assertEqual(second.flags, [])


class FixtureHandoffTests(unittest.TestCase):
    def test_extractor_success_fixture(self):
        raw = ExtractionResult.model_validate(fixture("extraction_success")).attributes
        result = normalize_item(raw)
        self.assertEqual(
            result.attributes,
            attrs("headphones", "black", None, "cracked hinge"),
        )
        self.assertEqual(result.flags, [])

    def test_unknown_extracted_values_fixture(self):
        raw = ExtractionResult.model_validate(fixture("unknown_extracted_values")).attributes
        result = normalize_item(raw)
        self.assertEqual(
            [(f.field, f.original_value) for f in result.flags],
            [("category", "Unlisted item"), ("color", "unsure")],
        )
        self.assertEqual(result.attributes, attrs())


class HandoffFixtureTests(unittest.TestCase):
    """tests/fixtures/normalization_handoff.json: alias, unknown value, repeat run."""

    def setUp(self):
        self.data = fixture("normalization_handoff")

    def test_fixture_matches_current_vocabulary_version(self):
        self.assertEqual(self.data["vocabulary_version"], normalizer.VOCABULARY_VERSION)

    def test_fixture_covers_alias_and_unknown_cases(self):
        self.assertEqual(
            [case["name"] for case in self.data["cases"]],
            ["known_alias", "unknown_values"],
        )

    def test_first_run_matches_expected_result(self):
        for case in self.data["cases"]:
            with self.subTest(case=case["name"]):
                result = normalize_item(ItemAttributes.model_validate(case["raw"]))
                self.assertEqual(
                    result,
                    NormalizationResult.model_validate(case["first_run"]),
                )

    def test_second_run_is_stable_without_flags(self):
        for case in self.data["cases"]:
            with self.subTest(case=case["name"]):
                first = ItemAttributes.model_validate(case["first_run"]["attributes"])
                second = normalize_item(first)
                self.assertEqual(second.attributes, first)
                self.assertEqual(second.flags, [])


class GraphHandoffTests(unittest.IsolatedAsyncioTestCase):
    """The real Normalizer behind the fault boundary, with stubbed neighbours."""

    def workflow(self, extraction):
        nodes = WorkflowNodes(
            AsyncMock(return_value=extraction),
            normalize_item,
            Mock(return_value=ValidationResult(can_approve=True, issues=[])),
        )
        return ReportWorkflow(nodes, WorkflowSettings(retry_delay=0))

    async def test_flags_and_unset_fields_reach_the_review(self):
        draft = SavedDraft.model_validate(fixture("lost_draft"))
        raw = ExtractionResult.model_validate(fixture("unknown_extracted_values"))
        raw = raw.model_copy(
            update={"attributes": raw.attributes.model_copy(update={"category": " Headset "})}
        )
        review = await self.workflow(raw).ainvoke(
            draft, evidence=ExtractionInput(description=draft.editable.description)
        )
        self.assertIsNone(review.processing_error)
        self.assertEqual(review.editable.attributes.category, "headphones")
        self.assertIsNone(review.editable.attributes.color)
        self.assertEqual(
            review.flags,
            [NormalizationFlag(field="color", reason="unknown", original_value="unsure")],
        )
        self.assertTrue(review.requires_save)


if __name__ == "__main__":
    unittest.main()
