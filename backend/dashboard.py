"""Authenticated dashboard, match review and collection endpoints."""

import asyncio
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from psycopg import AsyncConnection

from backend import dashboard_schemas as models
from backend.auth import Token
from backend.database import dashboard as store
from backend.database.connection import async_app_transaction
from backend.schemas import Candidate, FieldIssue, Kind, Review
from backend.services import photos
from backend.services.matching import rank_candidates
from backend.services.reports import AdapterUnavailable, InvalidReport
from backend.workflow import normalizer

router = APIRouter()
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=2_147_483_647)]


async def transaction(token: Token) -> AsyncIterator[AsyncConnection]:
    async with async_app_transaction(token) as db:
        yield db


# Commit before sending a successful HTTP response.
Database = Annotated[AsyncConnection, Depends(transaction, scope="function")]


async def officer(db: Database) -> AsyncConnection:
    if (await store.account(db)).role != "SECURITY_OFFICER":
        raise PermissionError
    return db


Officer = Annotated[AsyncConnection, Depends(officer, scope="function")]


@router.get("/me", tags=["Account"])
async def current_account(db: Database) -> models.Account:
    return await store.account(db)


@router.get("/reports/options", tags=["Reports"])
async def report_options(db: Database) -> models.Options:
    return models.Options(
        version=normalizer.VOCABULARY_VERSION,
        categories=sorted(normalizer.CANONICAL_CATEGORIES),
        colors=sorted(normalizer.CANONICAL_COLORS),
    )


@router.get("/reports", tags=["Reports"])
async def list_reports(
    db: Database,
    kind: Kind | None = None,
    status: models.Status | None = None,
    q: Annotated[
        str | None, Query(min_length=1, max_length=150, pattern=r"^[^\x00]+$")
    ] = None,
    limit: Limit = 25,
    offset: Offset = 0,
) -> list[models.Summary]:
    """Search the current user's losses and the officer's assigned reports."""
    return await store.reports(db, kind, status, q, limit, offset)


@router.get("/reports/{report_id}", tags=["Reports"])
async def get_report(report_id: UUID, db: Database) -> models.Report:
    return await store.report(db, report_id)


@router.delete("/reports/{report_id}", tags=["Reports"], status_code=204)
async def delete_report(report_id: UUID, db: Database) -> Response:
    """Remove the campus user's unresolved lost report from tracking and matching."""
    cursor = await db.execute("select delete_lost_report(%s)", (report_id,))
    row = await cursor.fetchone()
    if not row or not row[0]:
        raise store.Missing
    return Response(status_code=204)


@router.post("/reports/{report_id}/drafts", tags=["Reports"])
async def start_edit(
    report_id: UUID, body: models.Edit, token: Token, request: Request
) -> Review:
    """Open a correction based on the current approval. Save and approve it separately."""
    return await request.app.state.reports.start_edit(
        token, report_id, body.approved_revision_id
    )


@router.put(
    "/reports/{report_id}/drafts/{revision_id}/classification", tags=["Security"]
)
async def classify_draft(
    report_id: UUID, revision_id: UUID, body: models.Classification, db: Officer
) -> models.Revision:
    """Classify the draft and its optional photograph. Refresh the review after this change."""
    return await store.classify(db, report_id, revision_id, body)


@router.put("/reports/{report_id}/custody", tags=["Security"])
async def move_item(report_id: UUID, body: models.Move, db: Officer) -> models.Report:
    await db.execute("select move_item(%s,%s)", (report_id, body.custody_location))
    return await store.report(db, report_id)


@router.get("/reports/{report_id}/activity", tags=["Security"])
async def report_activity(
    report_id: UUID, db: Officer, limit: Limit = 25, offset: Offset = 0
) -> list[models.Activity]:
    return await store.activity(db, report_id, limit, offset)


@router.post(
    "/reports/{report_id}/revisions/{revision_id}/embedding/retry",
    tags=["Security"],
    status_code=202,
)
async def retry_embedding(
    report_id: UUID, revision_id: UUID, db: Officer
) -> models.Report:
    """Requeue a failed job with its existing filtered input."""
    await db.execute("select retry_embedding(%s,%s)", (report_id, revision_id))
    return await store.report(db, report_id)


@router.post("/photos", tags=["Photos"], status_code=201)
async def upload_photo(
    token: Token, file: UploadFile, request: Request
) -> models.Upload:
    """Upload one JPEG, PNG or WebP still. Attach the returned photo_id to a new draft."""
    async with async_app_transaction(token) as db:
        actor = await store.account(db)
    upload = request.app.state.reports.adapters.upload_photo
    if not upload:
        raise AdapterUnavailable
    data = await file.read(photos.MAX_BYTES + 1)
    if len(data) > photos.MAX_BYTES:
        raise HTTPException(413, "Photo exceeds 10 MiB.")
    try:
        return models.Upload(photo_id=await upload(actor.id, data, file.content_type))
    except photos.InvalidImage:
        raise HTTPException(
            415, "Use a valid JPEG, PNG or WebP still image up to 16 megapixels."
        ) from None


@router.get(
    "/reports/{report_id}/revisions/{revision_id}/photo",
    tags=["Photos"],
    response_class=Response,
    responses={
        200: {
            "content": {
                mime: {"schema": {"type": "string", "format": "binary"}}
                for mime in ("image/jpeg", "image/png", "image/webp")
            }
        }
    },
)
async def report_photo(
    report_id: UUID, revision_id: UUID, token: Token, request: Request
) -> Response:
    """Only assigned security staff may view sensitive or unclassified photographs."""
    async with async_app_transaction(token) as db:
        key, mime = await store.photo(db, report_id, revision_id)
    read = request.app.state.reports.adapters.read_photo
    if not read:
        raise AdapterUnavailable
    try:
        async with asyncio.timeout(15):
            data = await read(key)
    except Exception:  # noqa: BLE001 - keep storage errors and private keys internal
        raise AdapterUnavailable from None
    async with async_app_transaction(token) as db:
        if await store.photo(db, report_id, revision_id) != (key, mime):
            raise store.Missing
    return Response(content=data, media_type=mime)


@router.get("/reports/{report_id}/candidates", tags=["Matching"])
async def candidates(report_id: UUID, db: Officer) -> list[Candidate]:
    """Rank up to 20 eligible found items for an assigned pending loss."""
    await store.pending_loss(db, report_id)
    return await rank_candidates(db, report_id)


@router.post("/matches", tags=["Matching"], status_code=201)
async def decide_match(body: models.Decision, db: Officer) -> models.Match:
    """Confirm with a public collection location, or reject without a location."""
    return await store.decide(db, body)


@router.get("/matches", tags=["Matching"])
async def list_matches(
    db: Officer,
    decision: models.Verdict | None = None,
    report_id: UUID | None = None,
    limit: Limit = 25,
    offset: Offset = 0,
) -> list[models.Match]:
    return await store.matches(db, decision, report_id, limit, offset)


@router.get("/matches/{match_id}", tags=["Matching"])
async def collection_details(match_id: UUID, db: Officer) -> models.MatchDetails:
    """Compare the exact linked revisions when checking the claimant's evidence."""
    return await store.match_details(db, match_id)


@router.put("/matches/{match_id}/return", tags=["Matching"])
async def record_collection(
    match_id: UUID, body: models.Handover, db: Officer
) -> models.Receipt:
    issues = []
    if not body.ownership_verified:
        issues.append(
            FieldIssue(
                field="ownership_verified",
                code="required",
                message="Verify ownership before recording collection.",
            )
        )
    if not body.handed_over:
        issues.append(
            FieldIssue(
                field="handed_over",
                code="required",
                message="Complete physical handover before recording collection.",
            )
        )
    if issues:
        raise InvalidReport(issues)
    return await store.record_return(db, match_id, body)


@router.get("/notifications", tags=["Notifications"])
async def list_notifications(
    db: Database, unread_only: bool = False, limit: Limit = 25, offset: Offset = 0
) -> list[models.Notification]:
    return await store.notifications(db, unread_only, limit, offset)


@router.put("/notifications/{notification_id}/read", tags=["Notifications"])
async def read_notification(notification_id: UUID, db: Database) -> models.Notification:
    return await store.mark_read(db, notification_id)
