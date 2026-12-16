"""Short authenticated transactions. Never keep one open during AI calls."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, get_args
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from backend.database.connection import async_app_transaction, async_approve_revision
from backend.schemas import (
    Approval,
    Attribute,
    CreateDraft,
    EditableRevision,
    ImageType,
    ItemAttributes,
    PrivatePhoto,
    ReviewedDraft,
    SavedDraft,
)


class DraftNotFound(Exception):
    """Missing and inaccessible records have the same public response."""


class StaleReview(Exception):
    """The request no longer refers to the version that can be acted on."""


@dataclass(frozen=True, slots=True)
class Snapshot:
    draft: SavedDraft
    sensitivity: Literal["CLEARED", "SENSITIVE", "UNCLASSIFIED"]
    approved_at: datetime | None
    photo_key: str | None = field(repr=False)
    photo_type: ImageType | None


async def _read(db: AsyncConnection, report_id: UUID, revision_id: UUID) -> Snapshot:
    # RLS handles officer assignment. Even assigned officers cannot edit a user's loss.
    async with db.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(
            """
            select r.kind, v.edit_version, v.approved_at, v.sensitivity, v.attributes_reviewed,
                   v.description, v.event_at, v.event_location, o.finder_info,
                   v.category, v.color, v.brand, v.distinctive_features,
                   coalesce(p.blob_key, case when o.photo_sensitivity='CLEARED'
                                              then o.blob_key end) as photo_key,
                   coalesce(p.mime_type, o.mime_type) as photo_type
              from reports r join report_revisions v on v.report_id=r.id
              left join officer_details o on r.kind='FOUND' and o.revision_id=v.id
              left join cleared_photos p on p.revision_id=v.id
             where r.id=%s and v.id=%s
               and ((r.kind='LOST' and r.created_by=actor_id())
                     or (r.kind='FOUND' and officer() and o.revision_id is not null))
        """,
            (report_id, revision_id),
        )
        row = await cursor.fetchone()
    if not row:
        raise DraftNotFound
    attrs = ItemAttributes(**{key: row.pop(key) for key in ItemAttributes.model_fields})
    reviewed = row.pop("attributes_reviewed")
    draft = SavedDraft(
        report_id=report_id,
        revision_id=revision_id,
        edit_version=row["edit_version"],
        editable=EditableRevision(
            kind=row["kind"],
            description=row["description"],
            event_at=row["event_at"],
            event_location=row["event_location"],
            finder_info=row["finder_info"],
            attributes=attrs,
        ),
        cleared_attributes=[
            name
            for name in get_args(Attribute)
            if reviewed and getattr(attrs, name) is None
        ],
    )
    return Snapshot(
        draft,
        row["sensitivity"],
        row["approved_at"],
        row["photo_key"],
        row["photo_type"],
    )


def _fields(editable: EditableRevision) -> Jsonb:
    data = editable.model_dump(mode="json", exclude={"kind", "attributes"})
    data.update(editable.attributes.model_dump())
    # PostgreSQL stores absent optional values as NULL, including blank form inputs.
    for name, value in data.items():
        if isinstance(value, str) and not value.strip():
            data[name] = None
    return Jsonb(data)


async def _open(db: AsyncConnection, report_id: UUID, revision_id: UUID) -> Snapshot:
    current = await _read(db, report_id, revision_id)
    if current.approved_at is not None:
        raise StaleReview
    await db.execute("select open_review(%s)", (report_id,))
    return current


async def photo_owner(token: str, kind: str) -> UUID:
    async with async_app_transaction(token) as db:
        cursor = await db.execute("select actor_id(), officer()")
        row = await cursor.fetchone()
        if not row:
            raise PermissionError
        actor, officer = row
        if not isinstance(actor, UUID) or (kind == "FOUND" and not officer):
            raise PermissionError
        return actor


async def create_draft(
    token: str, key: UUID, request: CreateDraft, photo: PrivatePhoto | None
) -> Snapshot:
    async with async_app_transaction(token) as db:
        cursor = await db.execute(
            "select * from create_draft_once(%s,%s,%s,%s,%s)",
            (
                key,
                request.editable.kind,
                request.custody_location,
                _fields(request.editable),
                Jsonb(photo.model_dump()) if photo else None,
            ),
        )
        row = await cursor.fetchone()
        if not row:
            raise DraftNotFound
        return await _open(db, row[0], row[1])


async def open_draft(token: str, report_id: UUID, revision_id: UUID) -> Snapshot:
    async with async_app_transaction(token) as db:
        return await _open(db, report_id, revision_id)


async def read_revision(token: str, report_id: UUID, revision_id: UUID) -> Snapshot:
    async with async_app_transaction(token) as db:
        return await _read(db, report_id, revision_id)


async def save_review(
    token: str,
    report_id: UUID,
    revision_id: UUID,
    request: ReviewedDraft,
    *,
    preserve_attributes: bool = False,
) -> Snapshot:
    async with async_app_transaction(token) as db:
        current = await _read(db, report_id, revision_id)
        if (
            current.approved_at is not None
            or current.draft.edit_version != request.edit_version
            or current.draft.editable.kind != request.editable.kind
        ):
            raise StaleReview
        await db.execute(
            "select save_draft_details(%s,%s,%s,%s)"
            if preserve_attributes
            else "select save_draft(%s,%s,%s,%s)",
            (report_id, revision_id, request.edit_version, _fields(request.editable)),
        )
        return await _open(db, report_id, revision_id)


async def commit_approval(
    token: str, draft: SavedDraft, cleared_text: str | None
) -> Approval:
    # The SQL function locks both rows and repeats authorization and version checks.
    async with async_app_transaction(token) as db:
        await async_approve_revision(
            db,
            draft.report_id,
            draft.revision_id,
            draft.edit_version,
            cleared_text=cleared_text,
        )
        recorded = await _read(db, draft.report_id, draft.revision_id)
        if recorded.approved_at is None:
            raise StaleReview
        return Approval(
            report_id=draft.report_id,
            revision_id=draft.revision_id,
            edit_version=draft.edit_version,
            approved_at=recorded.approved_at,
            status="PENDING" if draft.editable.kind == "LOST" else "HELD_BY_SECURITY",
        )


async def start_edit(token: str, report_id: UUID, base: UUID) -> Snapshot:
    """Copy the approved version once, or reopen the existing correction."""
    async with async_app_transaction(token) as db:
        cursor = await db.execute("select start_edit(%s,%s)", (report_id, base))
        row = await cursor.fetchone()
        if not row:
            raise DraftNotFound
        return await _open(db, report_id, row[0])
