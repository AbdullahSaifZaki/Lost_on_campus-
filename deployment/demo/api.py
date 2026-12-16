"""Only mounted on the isolated demonstration API."""

import os

import jwt

from backend.main import create_app
from backend.services import photos
from backend.services.embeddings import embedding_text
from backend.services.reports import ReportAdapters
from backend.workflow.graph import WorkflowNodes
from backend.workflow.normalizer import normalize_item
from backend.workflow.validator import validate_report

from .suggestions import suggest

if os.environ["POSTGRES_DB"] != "campus_demo" or any(
    os.getenv(name) for name in ("AUTH0_ISSUER", "OPENAI_API_KEY", "BLOB_READ_WRITE_TOKEN")
):
    raise RuntimeError("Demo requires a dedicated database and no external providers")


def demo_subject(token: str) -> str:
    if token not in ("demo-campus", "demo-officer"):
        raise jwt.InvalidTokenError()
    return token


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
