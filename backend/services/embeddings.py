"""Local approval-time text filtering and a single-attempt embedding adapter."""

import math
import re
import unicodedata
from array import array
from collections.abc import Callable
from typing import Literal, get_args

import openai
from pydantic import BaseModel, ConfigDict, Field

from backend.schemas import ItemAttributes

FOUNDATION_DIMENSIONS = 1536


class EmbeddingSettings(BaseModel):
    """Keep the model and dimensions in sync with the foundation migration."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    model: str = Field(default="text-embedding-3-small", pattern=r"^\S+$")
    dimensions: int = Field(default=FOUNDATION_DIMENSIONS, gt=0, strict=True)
    timeout: float = Field(default=10.0, gt=0, lt=120)


# EXHAUSTED is assigned by claim_embedding, never by a provider.
Failure = Literal[
    "NO_SAFE_INPUT", "TIMEOUT", "PROVIDER", "PROVIDER_PERMANENT", "INVALID_VECTOR"
]
type Provider = Callable[[str, EmbeddingSettings], list[float]]


class EmbeddingError(Exception):
    """Only a fixed database error code crosses the provider boundary."""

    def __init__(self, code: Failure):
        # An injected provider may not have been type-checked.
        if code not in get_args(Failure):
            code = "PROVIDER"
        self.code = code
        super().__init__(code)


# Drop labelled personal metadata through the end of its clause. Values such as
# addresses and names may contain several words or have no distinctive format.
_METADATA = re.compile(
    r"\b(?:"
    r"(?:contact|finder)(?:[ _-]?info)?|found[ _-]?by|owner|belongs to|my name|"
    r"(?:full |first |last )?name|address|date of birth|dob|username|"
    r"adım|ad[ıi]?[ _-]soyad[ıi]?|isim|ismim|sahibi|bulan(?: kişi)?|iletişim|"
    r"adres(?:im)?|doğum tarihi|kullanıcı adı|özel fotoğraf|"
    r"student[ _-]?(?:id|number|no)|id[ _-](?:number|no)|"
    r"öğrenci[ _-]?(?:id|no|numara(?:sı|m)?)|passport|pasaport|"
    r"telefon numara(?:sı|m)?|phone number|"
    r"(?:credit|debit|bank) card|(?:kredi|banka) kartı|kart no|"
    r"imei|serial|ssn|(?:t\.?c\.?\s*)?kimlik|tckn|iban|seri no|"
    r"blob[_ -]?key|(?:private[_ -]?)?photo[_ -]?(?:id|key|ref|reference)|"
    r"fotoğraf (?:anahtarı|bağlantısı|referansı)|instagram|telegram|whatsapp"
    r")\b|"
    r"\b(?:phone|mobile|photo|fotoğraf|id|sn|tel|telefon|e-?posta|e-?mail)"
    r"\s*[:#=-]|"
    r"\bid\s+\d",
    re.IGNORECASE,
)
_CLAUSE_END = re.compile(r"[,;|\n!?]|\s[-–—]\s|(?<!\b[A-ZÇĞİÖŞÜ])\.(?=\s|$)")

# NFKC preserves several dash and minus signs. Match them in numeric runs
# without rewriting punctuation in the item description or model name.
_DASH = r"\-\u2010-\u2015\u2043\u2212\u2e3a\u2e3b"
# Punctuation people place between digit groups. This includes clause separators,
# because clauses are rejoined and would otherwise carry the whole number through.
_DIGIT_GAP = rf"\s_*~:,;|\u00b7\u2022{_DASH}"

# Match whole values before splitting or shortening the output, including
# international numbers, grouped card digits and unlabelled document numbers.
_PRIVATE_VALUE = re.compile(
    r"(?:https?://|www\.|s3://|file:|blob:|(?:private|photos?|uploads?)/)[^\s,;|]+"
    r"|(?<!\S)(?:[^\s/\\]*[\\/]){2}\S+|(?<!\S)\S*\\\S+"
    r"|(?<!\S)\S+\.(?:jpe?g|png|webp)\b"
    r"|(?<![\w.+-])(?:(?:mail|e-?mail|e-?posta)[: ]+\s*)?[\w.+-]+\s*@\s*[\w.-]+"
    r"|@[\w.-]+|(?<![\w.+-])[\w.+-]+\s*(?:\bat\b|\[at\]|\(at\))"
    r"\s*[\w.-]+\s*(?:\bdot\b|\[dot\]|\(dot\))\s*\w+"
    r"|\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b"
    r"|\btr\d{2}(?:[ -]?\d){22}\b"
    r"|\b[a-z]{1,5}[-_]?\d{4,}\b"
    r"|(?:\b(?:call(?: me)?|phone(?: number)?|tel|telefon(?: numarası)?)[: ]+)?"
    # Keep a short model suffix, or a short number ending its clause, before a
    # complete phone or grouped card.
    rf"(?:(?P<model>(?:(?<=[a-z])|(?<=[a-z][{_DASH}]))\d{{1,3}}(?=\s)"
    rf"|(?<!\d)\d{{1,3}}(?=\s*[,;|]))[\s,;|]+"
    rf"(?=\+|\d{{4}}(?:[{_DIGIT_GAP}]*\d{{4}}){{3}}"
    rf"|\(?\d(?:[\s().+_*~:\u00b7\u2022{_DASH}]*\d){{9,}}))?"
    rf"(?:\+\s*)?\(?\d(?:[().+{_DIGIT_GAP}]*\d){{5,}}",
    re.IGNORECASE,
)

# Item terms interrupt a run of capitalized words in title-cased descriptions.
# This is a privacy heuristic, not a second normalization vocabulary.
_COLORS = frozenset(
    "black white blue green red brown gray grey pink yellow dark light navy "
    "siyah beyaz mavi yeşil kırmızı gri lacivert sarı mor pembe".split()
)
_ITEM_WORDS = frozenset(
    "bag backpack wallet headphones phone case watch laptop keys bottle "
    "çanta cüzdan kulaklık telefon saat anahtar kılıf "
    "leather canvas zip zipper patch strap sticker broken cracked "
    "deri fermuar askı etiket kırık çizik "
    "air max pro galaxy balance north face packard pavilion surface airpods "
    "sony nike apple samsung microsoft".split()
)
_WORD = re.compile(rf"\b[^\W\d_]+(?:[-\u2010'’][^\W\d_]+)*\b(?![{_DASH}]\d)")
_POSSESSIVE = re.compile(r"['’](?:s|n?[ıiuü]n)$", re.IGNORECASE)
# Capitalization alone would also match brands such as Ray-Ban. Restrict
# standalone compounds to a small set of common Turkish and English given names.
_COMPOUND_NAME = re.compile(
    r"(?:Ahmet|Ali|Ayşe|Elif|Emre|Fatma|Mehmet|Özge|Zeynep|"
    r"Alice|Anne|David|Emma|Jane|John|Mary|Michael|Sarah)"
    r"[-\u2010][A-ZÇĞİÖŞÜ][^\W\d_]+"
)


def _without_names(text: str) -> str:
    """Remove likely unlabelled names, including Turkish possessive forms."""
    pieces = []
    start = end = count = kept = 0
    for word in _WORD.finditer(text):
        token = word.group()
        gap = text[end:word.start()]
        adjacent = count and (gap.isspace() or gap == ". ")
        if not token[0].isupper() or token.lower() in _ITEM_WORDS:
            continue
        # A color after a likely first name may be a surname.
        if not adjacent and token.lower() in _COLORS:
            continue
        compound = _COMPOUND_NAME.fullmatch(token)
        # A complete name in a separate clause need not absorb the brand before it.
        if not adjacent or (compound and gap == "\n"):
            if count >= 2:
                pieces.append(text[kept:start])
                kept = end
            start, count = word.start(), 0
        end = word.end()
        count += 2 if _POSSESSIVE.search(token) or compound else 1
    if count >= 2:
        pieces.append(text[kept:start])
        kept = end
    pieces.append(text[kept:])
    return " ".join(pieces)


def _safe_value(value: str | None) -> str | None:
    if not value:
        return None
    text = unicodedata.normalize("NFKC", value)
    if any(unicodedata.category(c).startswith("C") and not c.isspace() for c in text):
        return None
    text = _PRIVATE_VALUE.sub(r"\g<model> ", text)
    if "@" in text:
        return None
    clauses = []
    for clause in _CLAUSE_END.split(text):
        marker = _METADATA.search(clause)
        if marker:
            clause = clause[:marker.start()]
        if clause.strip():
            clauses.append(clause.strip())
    # Join wrapped names before checking capitalization.
    safe = " ".join(_without_names("\n".join(clauses)).split()).strip(" :-–—()[]")
    if not any(c.isalnum() or unicodedata.category(c) == "So" for c in safe):
        return None
    if all(
        part.lower() in {"or", "and", "ve", "veya", "please"} for part in safe.split()
    ):
        return None
    return safe


def permit_description(text: str) -> str | None:
    """Filter an unclassified description locally before extraction.

    Uses the same prototype filter as ``embedding_text``, with the same limits:
    it can miss personal information, so use only synthetic or consented,
    redacted demo data. Returns None when nothing safe remains. Officers still
    clear or restrict photos; this permits text only.
    """
    return _safe_value(text)


def embedding_text(description: str | None, attributes: ItemAttributes) -> str | None:
    """Filter locally before limiting the exact payload signed and hashed at approval.

    This local, rule-based filter is approved for the current prototype only.
    Use synthetic data for development and testing unless the people involved
    have consented to that use and the data has been redacted.

    The filter cannot guarantee detection of all personally identifiable
    information (PII). It can miss unlabeled or lowercase personal names,
    unusual name formats and names in unfamiliar scripts (false negatives).
    Names can resemble brands, colors or other item characteristics, so the
    filter can also remove legitimate item details (false positives).

    Never fall back to the original field after filtering. Evaluate stronger
    name detection and privacy safeguards before deploying to production
    with real user data.
    """
    fields = (
        ("description", description),
        ("category", attributes.category),
        ("color", attributes.color),
        ("brand", attributes.brand),
        ("distinctive_features", attributes.distinctive_features),
    )
    lines = []
    remaining = 8000
    for name, value in fields:
        safe = _safe_value(value)
        prefix = f"{name}: "
        room = remaining - len(prefix) - bool(lines)
        if not safe or room <= 0:
            continue
        if len(safe) > room:
            # Never include a partial identifier or an empty label.
            safe = safe[: room + 1].rpartition(" ")[0]
        if safe:
            remaining = room - len(safe)
            lines.append(prefix + safe)
    return "\n".join(lines) or None


def openai_provider(client: openai.OpenAI) -> Provider:
    """Bind a client with SDK retries disabled. The job owns the retry budget."""
    embeddings = client.with_options(max_retries=0).embeddings.with_raw_response

    def request(text: str, settings: EmbeddingSettings) -> list[float]:
        try:
            response = embeddings.create(
                input=text,
                model=settings.model,
                dimensions=settings.dimensions,
                encoding_format="float",
                timeout=settings.timeout,
            )
            # Inspect JSON before the SDK can coerce booleans to numeric values.
            body = response.http_response.json()
            data = body["data"]
            if (
                body["model"] != settings.model
                or not isinstance(data, list)
                or len(data) != 1
            ):
                raise EmbeddingError("INVALID_VECTOR")
            index = data[0]["index"]
            if type(index) is not int or index != 0:
                raise EmbeddingError("INVALID_VECTOR")
            return data[0]["embedding"]
        except openai.APITimeoutError:
            raise EmbeddingError("TIMEOUT") from None
        except openai.APIConnectionError:
            raise EmbeddingError("PROVIDER") from None
        except openai.APIStatusError as exc:
            if exc.status_code == 408:
                raise EmbeddingError("TIMEOUT") from None
            if exc.status_code == 429 and exc.code == "insufficient_quota":
                raise EmbeddingError("PROVIDER_PERMANENT") from None
            if exc.status_code in (409, 429) or exc.status_code >= 500:
                raise EmbeddingError("PROVIDER") from None
            raise EmbeddingError("PROVIDER_PERMANENT") from None
        except (openai.APIResponseValidationError, KeyError, TypeError, ValueError):
            raise EmbeddingError("INVALID_VECTOR") from None

    return request


def embed(text: str, provider: Provider, settings: EmbeddingSettings) -> list[float]:
    """Send queued text unchanged and check the vector at PostgreSQL real precision."""
    if not text.strip() or len(text) > 8000 or "\x00" in text:
        raise EmbeddingError("NO_SAFE_INPUT")
    try:
        values = provider(text, settings)
    except EmbeddingError:
        raise
    except TimeoutError:
        raise EmbeddingError("TIMEOUT") from None
    except Exception:  # noqa: BLE001 - keep unexpected provider details private
        raise EmbeddingError("PROVIDER") from None
    if (
        not isinstance(values, list)
        or len(values) != settings.dimensions
        or any(type(value) not in (int, float) for value in values)
    ):
        raise EmbeddingError("INVALID_VECTOR")
    try:
        vector = array("f", values)
    except (OverflowError, ValueError):
        raise EmbeddingError("INVALID_VECTOR") from None
    if not all(map(math.isfinite, vector)) or not any(vector):
        raise EmbeddingError("INVALID_VECTOR")
    return vector.tolist()
