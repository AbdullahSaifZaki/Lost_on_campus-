"""Deterministic normalization of extracted item attributes.

``normalize_item`` is pure and synchronous: no network, no I/O, no mutation of
its input. Category and color are mapped onto a shared, versioned vocabulary.
A nonblank value with no match becomes null and gets a review flag carrying the
value exactly as extracted. Brand and distinctive features are display text:
outer whitespace is trimmed, everything else is kept.

The Validator and review forms import ``CANONICAL_CATEGORIES`` and
``CANONICAL_COLORS`` from here, so the vocabulary has exactly one home.
"""

from collections.abc import Mapping
from typing import Literal

from backend.schemas import ItemAttributes, NormalizationFlag, NormalizationResult

# PROVISIONAL: the team has not agreed the vocabulary yet (see
# docs/component_contracts.md). Bump the version whenever a canonical value or
# alias changes so stored reviews can be traced to the mapping that made them.
# Open for team review: no "other" category; "notebook" left unmapped; power
# bank under charger; "id card" as a category; sunglasses/smartwatch grouping;
# US spelling for canonical values; Turkish display labels in the form.
VOCABULARY_VERSION = "draft-1"

# canonical value -> approved aliases. Canonical values are lowercase, single-spaced.
CATEGORY_ALIASES: Mapping[str, tuple[str, ...]] = {
    "headphones": ("headset", "earphones", "earbuds"),
    "phone": ("mobile phone", "smartphone", "cell phone", "cellphone"),
    "laptop": ("notebook computer",),
    "tablet": ("ipad",),
    "charger": ("charging cable", "power adapter", "power bank"),
    "keys": ("key", "keyring", "key ring", "keychain"),
    "wallet": ("purse", "card holder", "cardholder"),
    "bag": ("backpack", "handbag", "tote bag", "rucksack"),
    "id card": ("student card", "student id", "identity card"),
    "bottle": ("water bottle", "flask", "thermos"),
    "umbrella": (),
    "glasses": ("eyeglasses", "sunglasses", "spectacles"),
    "watch": ("wristwatch", "smartwatch"),
    "jewelry": ("jewellery", "ring", "necklace", "bracelet", "earring", "earrings"),
    "clothing": ("jacket", "coat", "scarf", "hat", "sweater", "hoodie"),
    "book": ("textbook",),  # "notebook" is ambiguous (paper or laptop): flag it
    "stationery": ("pen", "pencil case", "calculator"),
}

COLOR_ALIASES: Mapping[str, tuple[str, ...]] = {
    "black": (),
    "white": (),
    "gray": ("grey",),
    "silver": (),
    "gold": ("golden",),
    "red": (),
    "orange": (),
    "yellow": (),
    "green": (),
    "blue": ("navy", "navy blue"),
    "purple": ("violet",),
    "pink": (),
    "brown": ("tan",),
    "beige": ("cream",),
    "transparent": ("clear",),
    "multicolor": ("multicolored", "multicolour", "multicoloured", "multi-colored"),
}

CANONICAL_CATEGORIES: frozenset[str] = frozenset(CATEGORY_ALIASES)
CANONICAL_COLORS: frozenset[str] = frozenset(COLOR_ALIASES)


def _lookup_key(value: str) -> str:
    """Collapse all whitespace runs and case-fold, for matching only."""
    return " ".join(value.split()).casefold()


def _build_index(aliases: Mapping[str, tuple[str, ...]]) -> dict[str, str]:
    index: dict[str, str] = {}
    for canonical, names in aliases.items():
        if _lookup_key(canonical) != canonical:
            raise ValueError(f"Canonical value {canonical!r} is not in lookup form")
        for name in (canonical, *names):
            key = _lookup_key(name)
            if index.setdefault(key, canonical) != canonical:
                raise ValueError(f"Alias {name!r} maps to two canonical values")
    return index


_INDEXES: dict[Literal["category", "color"], dict[str, str]] = {
    "category": _build_index(CATEGORY_ALIASES),
    "color": _build_index(COLOR_ALIASES),
}


def _display_text(value: str | None) -> str | None:
    """Trim outer whitespace; blank becomes null. Case and punctuation are kept."""
    if value is None:
        return None
    return value.strip() or None


def _canonical(
    field: Literal["category", "color"], value: str | None
) -> tuple[str | None, NormalizationFlag | None]:
    if value is None or not value.strip():
        return None, None
    match = _INDEXES[field].get(_lookup_key(value))
    if match is not None:
        return match, None
    # original_value must equal the raw extracted value exactly: the workflow
    # discards a result whose flag does not match what the Extractor returned.
    return None, NormalizationFlag(field=field, reason="unknown", original_value=value)


def normalize_item(raw: ItemAttributes) -> NormalizationResult:
    """Return canonical attributes and review flags. Never raises on valid input."""
    category, category_flag = _canonical("category", raw.category)
    color, color_flag = _canonical("color", raw.color)
    return NormalizationResult(
        attributes=ItemAttributes(
            category=category,
            color=color,
            brand=_display_text(raw.brand),
            distinctive_features=_display_text(raw.distinctive_features),
        ),
        flags=[flag for flag in (category_flag, color_flag) if flag is not None],
    )
