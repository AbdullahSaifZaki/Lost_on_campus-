"""Dashboard queries under the signed actor's row-level policies."""

from typing import Any, LiteralString
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import dict_row

from backend.dashboard_schemas import (
    Account,
    Activity,
    Classification,
    Decision,
    Handover,
    Match,
    MatchDetails,
    Notification,
    Receipt,
    Report,
    Revision,
    Summary,
)
from backend.schemas import EditableRevision, ItemAttributes


class Missing(Exception):
    """Absent and invisible records are indistinguishable."""


class Conflict(Exception):
    """The action no longer applies to the current state."""


async def _rows(
    db: AsyncConnection, query: LiteralString, *params: object
) -> list[dict[str, Any]]:
    async with db.cursor(row_factory=dict_row) as cur:
        await cur.execute(query, params)
        return await cur.fetchall()


async def _one(
    db: AsyncConnection, query: LiteralString, *params: object
) -> dict[str, Any]:
    rows = await _rows(db, query, *params)
    if not rows:
        raise Missing
    return rows[0]


async def account(db: AsyncConnection) -> Account:
    return Account(**await _one(db, "select id,role from users where id=actor_id()"))


# The approved form remains authoritative while a correction is in progress.
_SUMMARY = """
    select r.id as report_id,r.kind,r.status,r.created_at,r.updated_at,
           r.approved_revision_id,d.id as draft_revision_id,v.description,v.event_at,
           v.event_location,r.custody_location,n.collection_location,e.status as embedding_status
      from reports r
      left join report_revisions d on d.report_id=r.id and d.approved_at is null
          and r.status in ('DRAFT','AWAITING_APPROVAL','PENDING','HELD_BY_SECURITY')
      left join report_revisions v on v.id=coalesce(r.approved_revision_id,d.id)
      left join embedding_states e on e.revision_id=r.approved_revision_id
      left join notifications n on n.report_id=r.id and r.status='FOUND'
"""


async def reports(
    db: AsyncConnection,
    kind: str | None,
    status: str | None,
    q: str | None,
    limit: int,
    offset: int,
) -> list[Summary]:
    rows = await _rows(
        db,
        _SUMMARY
        + """
        where (%s::text is null or r.kind=%s) and (%s::text is null or r.status=%s)
          and (%s::text is null or strpos(lower(concat_ws(' ',v.description,
               v.event_location,v.category,v.color,v.brand,v.distinctive_features)),lower(%s))>0)
        order by r.updated_at desc,r.id limit %s offset %s
    """,
        kind,
        kind,
        status,
        status,
        q,
        q,
        limit,
        offset,
    )
    return [Summary(**row) for row in rows]


async def revision(db: AsyncConnection, report_id: UUID, revision_id: UUID) -> Revision:
    row = await _one(
        db,
        """
        select r.kind,v.edit_version,v.approved_at,v.sensitivity,
               v.description,v.event_at,v.event_location,o.finder_info,
               v.category,v.color,v.brand,v.distinctive_features,o.photo_sensitivity,
               coalesce(o.blob_key,p.blob_key) is not null as photo_available
          from reports r join report_revisions v on v.report_id=r.id
          left join officer_details o on o.revision_id=v.id
          left join cleared_photos p on p.revision_id=v.id
         where r.id=%s and v.id=%s
    """,
        report_id,
        revision_id,
    )
    attrs = ItemAttributes(**{k: row.pop(k) for k in ItemAttributes.model_fields})
    fields = {k: row.pop(k) for k in EditableRevision.model_fields if k != "attributes"}
    return Revision(
        report_id=report_id,
        revision_id=revision_id,
        editable=EditableRevision(**fields, attributes=attrs),
        **row,
    )


async def report(db: AsyncConnection, report_id: UUID) -> Report:
    row = await _one(db, _SUMMARY + " where r.id=%s", report_id)
    approved, draft = row["approved_revision_id"], row["draft_revision_id"]
    return Report(
        **row,
        approved=await revision(db, report_id, approved) if approved else None,
        draft=await revision(db, report_id, draft) if draft else None,
    )


async def photo(
    db: AsyncConnection, report_id: UUID, revision_id: UUID
) -> tuple[str, str]:
    row = await _one(
        db,
        """
        select coalesce(o.blob_key,p.blob_key) as key,coalesce(o.mime_type,p.mime_type) as mime
        from report_revisions v
        left join officer_details o on o.revision_id=v.id
        left join cleared_photos p on p.revision_id=v.id
        where v.report_id=%s and v.id=%s and coalesce(o.blob_key,p.blob_key) is not null
    """,
        report_id,
        revision_id,
    )
    return row["key"], row["mime"]


async def classify(
    db: AsyncConnection, report_id: UUID, revision_id: UUID, request: Classification
) -> Revision:
    await db.execute(
        "select classify_draft(%s,%s,%s,%s,%s)",
        (
            report_id,
            revision_id,
            request.edit_version,
            request.sensitivity,
            request.photo_sensitivity,
        ),
    )
    return await revision(db, report_id, revision_id)


async def activity(
    db: AsyncConnection, report_id: UUID, limit: int, offset: int
) -> list[Activity]:
    await _one(db, "select id from reports where id=%s", report_id)
    rows = await _rows(
        db,
        """select action,created_at from report_activity(%s)
        order by created_at desc,event_id desc limit %s offset %s""",
        report_id,
        limit,
        offset,
    )
    return [Activity(**row) for row in rows]


async def pending_loss(db: AsyncConnection, report_id: UUID) -> None:
    row = await _one(
        db,
        """select status from reports where id=%s and kind='LOST'
        and created_by<>actor_id()""",
        report_id,
    )
    if row["status"] != "PENDING":
        raise Conflict


_MATCH = """
    select m.id as match_id,m.lost_report_id,m.found_report_id,m.lost_revision_id,
           m.found_revision_id,m.similarity_score,m.decision,m.collection_location,
           m.reviewed_at,h.returned_at,h.handover_location
    from match_decisions m left join return_records h on h.match_id=m.id
"""


async def matches(
    db: AsyncConnection,
    decision: str | None,
    report_id: UUID | None,
    limit: int,
    offset: int,
) -> list[Match]:
    rows = await _rows(
        db,
        _MATCH
        + """
        where (%s::text is null or m.decision=%s)
          and (%s::uuid is null or %s in (m.lost_report_id,m.found_report_id))
        order by m.reviewed_at desc,m.id limit %s offset %s
    """,
        decision,
        decision,
        report_id,
        report_id,
        limit,
        offset,
    )
    return [Match(**row) for row in rows]


async def match_details(db: AsyncConnection, match_id: UUID) -> MatchDetails:
    row = await _one(db, _MATCH + " where m.id=%s", match_id)
    return MatchDetails(
        **row,
        lost=await revision(db, row["lost_report_id"], row["lost_revision_id"]),
        found=await revision(db, row["found_report_id"], row["found_revision_id"]),
    )


async def decide(db: AsyncConnection, request: Decision) -> Match:
    # The function locks both reports and recomputes eligibility and similarity.
    row = await _one(
        db,
        "select decide_match(%s,%s,%s,%s,%s,%s) as id",
        request.lost_report_id,
        request.found_report_id,
        request.lost_revision_id,
        request.found_revision_id,
        request.decision,
        request.collection_location,
    )
    return Match(**await _one(db, _MATCH + " where m.id=%s", row["id"]))


async def record_return(
    db: AsyncConnection, match_id: UUID, request: Handover
) -> Receipt:
    # Serialize duplicate pickup submissions. The next statement sees the
    # committed receipt, while record_return still locks and checks both reports.
    await _one(
        db,
        """select pg_advisory_xact_lock(hashtextextended(id::text, 1))
                       from match_decisions where id=%s""",
        match_id,
    )
    match = await _one(db, _MATCH + " where m.id=%s", match_id)
    if match["decision"] != "CONFIRMED":
        raise Conflict
    if match["returned_at"] is None:
        await db.execute(
            "select record_return(%s,%s,%s,%s)",
            (
                match_id,
                request.ownership_verified,
                request.handed_over,
                request.handover_location,
            ),
        )
    elif match["handover_location"] != request.handover_location:
        raise Conflict
    return Receipt(
        **await _one(
            db,
            """select id as return_id,match_id,returned_at,handover_location
        from return_records where match_id=%s""",
            match_id,
        )
    )


_ALERT = "id,report_id,type,message,collection_location,is_read,created_at"


async def notifications(
    db: AsyncConnection, unread_only: bool, limit: int, offset: int
) -> list[Notification]:
    rows = await _rows(
        db,
        "select "
        + _ALERT
        + """ from notifications where (not %s or not is_read)
        order by created_at desc,id limit %s offset %s""",
        unread_only,
        limit,
        offset,
    )
    return [Notification(**row) for row in rows]


async def mark_read(db: AsyncConnection, notification_id: UUID) -> Notification:
    return Notification(
        **await _one(
            db,
            "update notifications set is_read=true where id=%s returning " + _ALERT,
            notification_id,
        )
    )
