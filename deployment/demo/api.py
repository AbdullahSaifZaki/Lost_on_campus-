"""Only mounted on the isolated demonstration API."""

import os
import re

import jwt

from backend.main import create_app
from backend.schemas import ExtractionResult, ItemAttributes
from backend.services import photos
from backend.services.embeddings import embedding_text
from backend.services.reports import ReportAdapters
from backend.workflow.graph import WorkflowNodes
from backend.workflow.normalizer import CATEGORY_ALIASES, COLOR_ALIASES, normalize_item
from backend.workflow.validator import validate_report

if os.environ["POSTGRES_DB"] != "campus_demo" or any(
    os.getenv(name) for name in ("AUTH0_ISSUER", "OPENAI_API_KEY", "BLOB_READ_WRITE_TOKEN")
):
    raise RuntimeError("Demo requires a dedicated database and no external providers")


def demo_subject(token: str) -> str:
    if token not in ("demo-campus", "demo-officer"):
        raise jwt.InvalidTokenError()
    return token


async def suggest(evidence, *, max_output_tokens):
    """Recognize common item words locally. No photo or text leaves the host."""
    description = (evidence.description or "").casefold()

    def first_match(vocabulary):
        for label, aliases in vocabulary.items():
            if any(re.search(r"\b" + re.escape(word) + r"\b", description) for word in (label, *aliases)):
                return label
        return None

    return ExtractionResult(
        attributes=ItemAttributes(
            category=first_match(CATEGORY_ALIASES), color=first_match(COLOR_ALIASES),
            brand=None, distinctive_features=None,
        ),
        suggested_is_sensitive=False, suggested_has_sensitive_info=None,
    )


app = create_app(
    WorkflowNodes(suggest, normalize_item, validate_report),
    verify_token=demo_subject,
    adapters=ReportAdapters(
        permit_description=lambda text: text,
        embedding_text=embedding_text,
        upload_photo=photos.upload,
        resolve_photo=photos.resolve,
        read_photo=photos.read,
    ),
)
