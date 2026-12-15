"""Public dashboard contracts. Private storage and worker identifiers stay internal."""

from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    StrictBool,
    StringConstraints,
    model_validator,
)

from backend.schemas import (
    Candidate,
    Contract,
    EditableRevision,
    EditVersion,
    Kind,
    RevisionRef,
)

Status = Literal[
    "DRAFT",
    "AWAITING_APPROVAL",
    "PENDING",
    "HELD_BY_SECURITY",
    "FOUND",
    "READY_FOR_COLLECTION",
    "RETURNED",
]
Sensitivity = Literal["UNCLASSIFIED", "SENSITIVE", "CLEARED"]
Verdict = Literal["CONFIRMED", "REJECTED"]
Place = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=256,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    ),
]


class Account(Contract):
    id: UUID
    role: Literal["CAMPUS_USER", "SECURITY_OFFICER"]


class Options(Contract):
    version: str
    categories: list[str]
    colors: list[str]


class Upload(Contract):
    photo_id: UUID


class Summary(Contract):
    report_id: UUID
    kind: Kind
    status: Status
    created_at: AwareDatetime
    updated_at: AwareDatetime
    approved_revision_id: UUID | None
    draft_revision_id: UUID | None
    description: str | None
    event_at: AwareDatetime | None
    event_location: str | None
    custody_location: str | None
    collection_location: str | None
    embedding_status: Literal["PENDING", "READY", "FAILED"] | None


class Revision(RevisionRef):
    editable: EditableRevision
    approved_at: AwareDatetime | None
    sensitivity: Sensitivity
    photo_sensitivity: Sensitivity | None
    photo_available: bool


class Report(Summary):
    approved: Revision | None
    draft: Revision | None


class Edit(Contract):
    approved_revision_id: UUID


class Classification(Contract):
    edit_version: EditVersion
    sensitivity: Sensitivity
    photo_sensitivity: Sensitivity


class Move(Contract):
    custody_location: Place


class Activity(Contract):
    action: str
    created_at: AwareDatetime


class Decision(Contract):
    lost_report_id: UUID
    found_report_id: UUID
    lost_revision_id: UUID
    found_revision_id: UUID
    decision: Verdict
    collection_location: Place | None = None

    @model_validator(mode="after")
    def require_collection_location(self) -> Self:
        if (self.decision == "CONFIRMED") != (self.collection_location is not None):
            raise ValueError("Only confirmed matches require a collection location.")
        return self


class Match(Candidate):
    match_id: UUID
    decision: Verdict
    collection_location: str | None
    reviewed_at: AwareDatetime
    returned_at: AwareDatetime | None
    handover_location: str | None


class MatchDetails(Match):
    lost: Revision
    found: Revision


class Handover(Contract):
    ownership_verified: StrictBool
    handed_over: StrictBool
    handover_location: Place


class Receipt(Contract):
    return_id: UUID
    match_id: UUID
    returned_at: AwareDatetime
    handover_location: str


class Notification(Contract):
    id: UUID
    report_id: UUID
    type: str
    message: str
    collection_location: str
    is_read: bool
    created_at: AwareDatetime
