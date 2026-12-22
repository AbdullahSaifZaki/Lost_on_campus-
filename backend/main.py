"""FastAPI composition root for report intake, dashboards and collection."""

import os
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Annotated, cast, get_args
from urllib.parse import urlsplit
from uuid import UUID

import jwt
import psycopg
from fastapi import FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import RequestResponseEndpoint

from backend.auth import Token
from backend.config import WorkflowSettings
from backend.dashboard import router
from backend.database.connection import create_app_pool, request_pool, request_verifier
from backend.database.dashboard import Conflict, Missing
from backend.database.reports import DraftNotFound, StaleReview
from backend.schemas import (
    Approval,
    CreateDraft,
    FieldIssue,
    IssueField,
    IssueResponse,
    Review,
    ReviewedDraft,
)
from backend.services import photos
from backend.services.embeddings import embedding_text, permit_description
from backend.services.reports import (
    AdapterUnavailable,
    InvalidReport,
    ReportAdapters,
    Reports,
)
from backend.workflow.extractor import (
    ExtractorSettings,
    create_openai_client,
    make_extract_item,
)
from backend.workflow.graph import ReportWorkflow, WorkflowNodes
from backend.workflow.normalizer import normalize_item
from backend.workflow.validator import validate_report


async def _default_nodes(stack: AsyncExitStack) -> WorkflowNodes:
    # Require an explicit model choice before sending any permitted evidence.
    extract = None
    if (
        os.getenv("EXTRACTOR_MODEL", "").strip()
        and os.getenv("OPENAI_API_KEY", "").strip()
    ):
        settings = ExtractorSettings.from_env()
        client = await stack.enter_async_context(create_openai_client(settings))
        extract = make_extract_item(client, settings)
    return WorkflowNodes(
        extract_item=extract,
        normalize_item=normalize_item,
        validate_report=validate_report,
    )


def _issues(issues: list[FieldIssue]) -> JSONResponse:
    status = 503 if any(i.code == "validation_unavailable" for i in issues) else 422
    return JSONResponse(
        {"issues": [i.model_dump() for i in issues]}, status_code=status
    )


def _invalid_request(exc: RequestValidationError) -> JSONResponse:
    # Never echo request bodies, unknown key names, tokens or Pydantic internals.
    issues = []
    for error in exc.errors()[:32]:
        field = error["loc"][-1] if error["loc"] else ""
        field = cast(IssueField, field) if field in get_args(IssueField) else "report"
        message = (
            "Enter a date and time with a timezone."
            if field == "event_at"
            else "Check this field and try again."
        )
        issues.append(FieldIssue(field=field, code="invalid", message=message))
    return _issues(issues)


def _error(_: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, RequestValidationError):
        return _invalid_request(exc)
    if isinstance(exc, InvalidReport):
        return _issues(exc.issues)
    if isinstance(exc, jwt.InvalidTokenError | jwt.PyJWKClientError):
        return JSONResponse(
            {"detail": "Invalid credentials."},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )
    if isinstance(exc, PermissionError | psycopg.errors.InsufficientPrivilege):
        return JSONResponse({"detail": "Access denied."}, status_code=403)
    if isinstance(exc, Missing):
        return JSONResponse({"detail": "Record not found."}, status_code=404)
    if isinstance(
        exc, Conflict | psycopg.errors.UniqueViolation | psycopg.errors.RaiseException
    ):
        return JSONResponse(
            {
                "detail": "This action conflicts with the current record. Refresh and retry."
            },
            status_code=409,
        )
    if isinstance(exc, DraftNotFound):
        return JSONResponse({"detail": "Draft not found."}, status_code=404)
    if isinstance(exc, StaleReview):
        return JSONResponse(
            {"detail": "Save or refresh the current review and retry."}, status_code=409
        )
    return JSONResponse(
        {"detail": "Report service unavailable. Please retry."}, status_code=503
    )


def cors_origins(value: str | None = None) -> list[str]:
    """Parse CORS_ORIGINS: comma-separated exact origins, such as a local frontend.

    Unset or blank allows no cross-origin calls, so a same-origin deployment is
    unchanged. Wildcards, paths and credentials in the URL are rejected because
    every API call carries a bearer token.
    """
    raw = os.getenv("CORS_ORIGINS", "") if value is None else value
    origins = []
    for item in raw.split(","):
        origin = item.strip()
        if not origin:
            continue
        parts = urlsplit(origin)
        if (
            parts.scheme not in ("http", "https")
            or not parts.hostname
            or "*" in origin
            or parts.username is not None
            or parts.password is not None
            or origin != f"{parts.scheme}://{parts.netloc}"
        ):
            raise ValueError(
                "CORS_ORIGINS must list exact origins such as http://127.0.0.1:5173"
            )
        origins.append(origin)
    return origins


def create_app(
    nodes: WorkflowNodes | None = None,
    *,
    settings: WorkflowSettings | None = None,
    adapters: ReportAdapters | None = None,
    allowed_origins: Sequence[str] | None = None,
    verify_token: Callable[[str], str] | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            if os.getenv("APP_DB_PASSWORD"):
                app.state.db_pool = await stack.enter_async_context(create_app_pool())
            active_nodes = nodes if nodes is not None else await _default_nodes(stack)
            workflow = ReportWorkflow(active_nodes, settings)
            app.state.reports = Reports(
                workflow,
                adapters
                or ReportAdapters(
                    permit_description=permit_description,
                    embedding_text=embedding_text,
                    upload_photo=photos.upload,
                    resolve_photo=photos.resolve,
                    read_photo=photos.read,
                ),
            )
            yield

    api = FastAPI(
        title="Lost on Campus",
        description="Use an Auth0 API access token. Get the account role from GET /me.",
        lifespan=lifespan,
        responses={
            401: {"description": "Missing or invalid bearer token"},
            403: {"description": "Account, role or action denied"},
            404: {"description": "Record absent or not visible"},
            409: {"description": "Conflicting or stale action"},
            422: {"model": IssueResponse},
            503: {"description": "Service unavailable"},
        },
    )

    def reports() -> Reports:
        return cast(Reports, api.state.reports)

    @api.middleware("http")
    async def request_context(
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        with (
            request_pool.set(getattr(request.app.state, "db_pool", None)),
            request_verifier.set(verify_token),
        ):
            response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    for error in (
        RequestValidationError,
        AdapterUnavailable,
        InvalidReport,
        StaleReview,
        DraftNotFound,
        Missing,
        Conflict,
        PermissionError,
        jwt.PyJWTError,
        psycopg.Error,
        TimeoutError,
        KeyError,
        ValueError,
    ):
        api.add_exception_handler(error, _error)

    @api.post("/reports/drafts", tags=["Reports"])
    async def create_draft(
        request: CreateDraft,
        token: Token,
        idempotency_key: Annotated[UUID, Header()],
    ) -> Review:
        return await reports().create(token, idempotency_key, request)

    draft_path = "/reports/{report_id}/drafts/{revision_id}"

    @api.post(draft_path + "/review", tags=["Reports"])
    async def review(report_id: UUID, revision_id: UUID, token: Token) -> Review:
        return await reports().process_draft(token, report_id, revision_id)

    @api.put(draft_path, tags=["Reports"])
    async def save(
        report_id: UUID,
        revision_id: UUID,
        request: ReviewedDraft,
        token: Token,
        preserve_attributes: bool = False,
    ) -> Review:
        """Keep saved attributes unchanged for autosaves of other draft fields."""
        return await reports().save(
            token, report_id, revision_id, request, preserve_attributes=preserve_attributes
        )

    @api.post(draft_path + "/approve", tags=["Reports"])
    async def approve(
        report_id: UUID,
        revision_id: UUID,
        request: ReviewedDraft,
        token: Token,
    ) -> Approval:
        return await reports().approve(token, report_id, revision_id, request)

    api.include_router(router)

    origins = cors_origins() if allowed_origins is None else list(allowed_origins)
    if origins:
        # Added last so it wraps every response, including errors and preflights.
        # Bearer tokens only: no cookies, so credentials mode stays off.
        api.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST", "PUT", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
            allow_credentials=False,
            max_age=600,
        )
    return api


app = create_app()
