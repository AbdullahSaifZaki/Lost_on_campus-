"""Candidate lookup for an authenticated security officer, outside LangGraph."""

from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import dict_row

from backend.schemas import Candidate


async def rank_candidates(
    db: AsyncConnection, lost_report_id: UUID
) -> list[Candidate]:
    """Use the caller's async_app_transaction and the decision's eligibility query.

    The foundation enforces officer assignment, current compatible embeddings,
    decision history, cosine similarity >= 0.70 and a limit of 20 candidates.
    """
    async with db.cursor(row_factory=dict_row) as cursor:
        await cursor.execute(
            """
            select lost_report_id, found_report_id, lost_revision_id,
                   found_revision_id, similarity_score
              from campus.rank_candidates(%s)
             order by similarity_score desc, found_report_id
            """,
            (lost_report_id,),
        )
        return [Candidate.model_validate(row) for row in await cursor.fetchall()]
