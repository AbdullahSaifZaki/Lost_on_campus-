"""Offline text suggestions for the shared demo. Only copy recognized item phrases."""

import re

from backend.schemas import ExtractionInput, ExtractionResult, ItemAttributes
from backend.workflow.normalizer import CATEGORY_ALIASES, COLOR_ALIASES


def _aliases(vocabulary):
    return {term: key for key, names in vocabulary.items() for term in (key, *names)}


def _terms(names):
    # Prefer complete compounds such as "laptop bag" and "navy blue".
    return "|".join(re.escape(term) for term in sorted(names, key=len, reverse=True))


_ITEMS = {
    **_aliases(CATEGORY_ALIASES),
    "laptop bag": "bag", "laptop backpack": "bag", "school bag": "bag",
    "duffel bag": "bag", "bookbag": "bag", "back pack": "bag",
    "phone charger": "charger", "laptop charger": "charger",
    "iphone": "phone", "samsung galaxy": "phone", "macbook": "laptop",
    "galaxy tab": "tablet", "samsung galaxy tab": "tablet", "galaxy buds": "headphones",
    "samsung galaxy buds": "headphones", "galaxy watch": "watch", "samsung galaxy watch": "watch",
    "airpods": "headphones", "air pods": "headphones", "ear pods": "headphones",
    "apple watch": "watch", "smart watch": "watch", "sweatshirt": "clothing",
    "t shirt": "clothing", "trousers": "clothing", "jeans": "clothing",
    "key fob": "keys", "pencil": "stationery", "student id card": "id card",
}
_COLORS = _aliases(COLOR_ALIASES)
_BRANDS = {brand.casefold(): brand for brand in (
    "Nike", "Adidas", "Puma", "JanSport", "Eastpak", "The North Face", "Herschel",
    "Under Armour", "Samsonite", "Fjällräven", "Apple", "Samsung", "Google", "Huawei",
    "Xiaomi", "Sony", "JBL", "Bose", "Beats", "Lenovo", "Dell", "HP", "Asus", "Acer",
    "Logitech", "Casio", "Seiko", "Garmin", "Ray Ban", "Stanley", "Hydro Flask",
)}
_ITEM = re.compile(rf"\b(?:{_terms(_ITEMS)})\b", re.I)
_COLOR = re.compile(rf"\b(?:{_terms(_COLORS)})\b", re.I)
_BRAND = re.compile(rf"\b(?:{_terms(_BRANDS)})\b", re.I)
_BOUNDARY = re.compile(
    r"\b(?:with|without|has|having|featuring|containing|contains|inside|carrying|near|at)\b|[.!;]",
    re.I,
)
_NEGATIVE = re.compile(r"\b(?:no|not|without)(?: an?| any| the)? $", re.I)

# A bounded vocabulary keeps unrelated prose, finder names and numbers out of features.
_POSITION = r"(?:(?:left|right|upper|lower|top|bottom|back|front|inner|outer|side|middle|corner) ){0,3}"
_DAMAGE = r"cracked|broken|missing|scratched|torn|ripped|damaged|dented|faded|chipped|bent|frayed|stained"
_MODIFIER = (
    rf"{_COLOR.pattern}(?: (?:and|&) {_COLOR.pattern})?|{_DAMAGE}|dark|light|bright|small|large|"
    r"big|tiny|long|short|one|two|three|double|colored|coloured|shoulder|laptop|outermost|"
    r"left|right|upper|lower|top|bottom|back|front|inner|outer|side|middle|zippered|zipped|"
    r"leather|metal|plastic|rubber|silicone|mesh|reflective|striped|floral|round|square|"
    rf"star|heart|flower|cat|fox|dog|butterfly|smiley|rainbow|{_BRAND.pattern}"
)
_PART = (
    r"pockets?|zippers?(?: pulls?)?|zips?|straps?|handles?|buckles?|compartments?|patch(?:es)?|"
    r"logos?|stickers?|keychains?|keyrings?|charms?|tags?|pins?|badges?|patterns?|stripes?|"
    r"cases?|covers?|screens?|hinges?|bands?|buttons?|lids?|caps?|corners?|"
    r"scratches|scratch|cracks?|dents?|stains?|marks?|holes?|tears?|engravings?"
)
_DETAIL = re.compile(
    rf"\b(?:(?:{_MODIFIER}) ){{0,6}}(?:{_PART})"
    rf"(?: (?:on|at|in) (?:(?:the|its) )?{_POSITION}(?:side|front|back|top|bottom|corner|pocket|strap|lid|screen))?"
    rf"(?: (?:is|are|that is|that's|colored|coloured|in) (?:{_DAMAGE}|{_COLOR.pattern}))?\b",
    re.I,
)
_BODY_DETAIL = re.compile(
    rf"\b(?:{_COLOR.pattern} (?:and|&) {_COLOR.pattern}|"
    r"leather|canvas|denim|nylon|suede|striped|plaid|floral|"
    r"iphone(?: \d{1,2})?(?: pro max| pro| plus| mini)?|galaxy [as]\d{1,2}(?: ultra)?|"
    r"macbook(?: air| pro)?|ipad(?: air| pro| mini)?|airpods(?: pro| max)?(?: [1-4])?)\b", re.I,
)


def _primary(text):
    # Skip preambles such as "At the library, I lost ..." and stop at the
    # first accessory or contents clause following the main item.
    for clause in _BOUNDARY.split(text):
        if _ITEM.search(clause):
            return clause
    return _BOUNDARY.split(text, maxsplit=1)[0]


def _first(pattern, text, labels):
    for match in pattern.finditer(text):
        if not _NEGATIVE.search(text[:match.start()]):
            return labels[match.group().casefold()]
    return None


async def suggest(evidence: ExtractionInput, *, max_output_tokens: int) -> ExtractionResult:
    text = " ".join(
        word for word in (evidence.description or "").split()
        if "@" not in word and not word.lower().startswith(("http://", "https://", "www."))
    )
    text = re.sub(r"[\s‐‑–-]+", " ", text).strip()
    # A second item inside the first, or a color on an attachment, isn't the subject.
    primary = _primary(text)
    category = _first(_ITEM, primary, _ITEMS)
    brand = _first(_BRAND, primary, _BRANDS)
    body = _DETAIL.sub(" ", primary)
    color = _first(_COLOR, body, _COLORS)
    if re.search(rf"{_COLOR.pattern} (?:and|&) {_COLOR.pattern}", body, re.I):
        color = "multicolor"

    details = {}
    for pattern, source in ((_BODY_DETAIL, body), (_DETAIL, text)):
        for match in pattern.finditer(source):
            if len(details) >= 8:
                break
            if not _NEGATIVE.search(source[:match.start()]):
                details.setdefault(match.group().casefold(), match.group())

    return ExtractionResult(
        attributes=ItemAttributes(
            category=category, color=color, brand=brand,
            distinctive_features=", ".join(details.values()) or None,
        ),
        suggested_is_sensitive=category in {"id card", "keys", "phone", "tablet", "laptop"},
        suggested_has_sensitive_info=None,
    )
