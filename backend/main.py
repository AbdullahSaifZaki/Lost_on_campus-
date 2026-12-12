"""FastAPI composition root. Supply real components here as they become available."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, cast, get_args
from uuid import UUID

import jwt
import psycopg
from fastapi import FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.base import RequestResponseEndpoint

from backend.auth import Token
from backend.config import WorkflowSettings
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
from backend.services.reports import (
    AdapterUnavailable,
    InvalidReport,
    ReportAdapters,
    Reports,
)
from backend.workflow.graph import ReportWorkflow, WorkflowNodes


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
    if isinstance(exc, DraftNotFound):
        return JSONResponse({"detail": "Draft not found."}, status_code=404)
    if isinstance(exc, StaleReview | psycopg.errors.RaiseException):
        return JSONResponse(
            {"detail": "Save or refresh the current review and retry."}, status_code=409
        )
    return JSONResponse(
        {"detail": "Report service unavailable. Please retry."}, status_code=503
    )


def create_app(
    nodes: WorkflowNodes | None = None,
    *,
    settings: WorkflowSettings | None = None,
    adapters: ReportAdapters | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        workflow = ReportWorkflow(nodes or WorkflowNodes(), settings)
        app.state.reports = Reports(workflow, adapters or ReportAdapters())
        yield

    api = FastAPI(
        title="Lost on Campus",
        lifespan=lifespan,
        responses={422: {"model": IssueResponse}},
    )

    def reports() -> Reports:
        return cast(Reports, api.state.reports)

    @api.middleware("http")
    async def privacy_headers(
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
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
        PermissionError,
        jwt.PyJWTError,
        psycopg.Error,
        TimeoutError,
        KeyError,
        ValueError,
    ):
        api.add_exception_handler(error, _error)

    @api.post("/reports/drafts")
    async def create_draft(
        request: CreateDraft,
        token: Token,
        idempotency_key: Annotated[UUID, Header()],
    ) -> Review:
        return await reports().create(token, idempotency_key, request)

    draft_path = "/reports/{report_id}/drafts/{revision_id}"

    @api.post(draft_path + "/review")
    async def review(report_id: UUID, revision_id: UUID, token: Token) -> Review:
        return await reports().process_draft(token, report_id, revision_id)

    @api.put(draft_path)
    async def save(
        report_id: UUID,
        revision_id: UUID,
        request: ReviewedDraft,
        token: Token,
    ) -> Review:
        return await reports().save(token, report_id, revision_id, request)

    @api.post(draft_path + "/approve")
    async def approve(
        report_id: UUID,
        revision_id: UUID,
        request: ReviewedDraft,
        token: Token,
    ) -> Approval:
        return await reports().approve(token, report_id, revision_id, request)

    return api


app = create_app()
