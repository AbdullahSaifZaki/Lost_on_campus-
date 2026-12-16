"""Application boundary for review and explicit human approval."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

from opentelemetry import trace

from backend.database import reports as store
from backend.schemas import (
    Approval,
    ClearedImage,
    CreateDraft,
    EditableRevision,
    ExtractionInput,
    FieldIssue,
    ItemAttributes,
    PrivatePhoto,
    Review,
    ReviewedDraft,
)
from backend.workflow.graph import ReportWorkflow


class AdapterUnavailable(Exception):
    """An essential storage or privacy adapter could not finish safely."""


class InvalidReport(Exception):
    def __init__(self, issues: list[FieldIssue]):
        self.issues = issues
        super().__init__("Report needs correction")


@dataclass(frozen=True, slots=True)
class ReportAdapters:
    # Trusted backend code only. No client-controlled clearance or storage paths.
    permit_description: Callable[[str], str | None] | None = None
    resolve_photo: Callable[[UUID, UUID], Awaitable[PrivatePhoto]] | None = None
    read_photo: Callable[[str], Awaitable[bytes]] | None = None
    embedding_text: Callable[[str | None, ItemAttributes], str | None] | None = None
    upload_photo: Callable[[UUID, bytes, str | None], Awaitable[UUID]] | None = None


def _check_fields(editable: EditableRevision) -> None:
    if editable.kind == "LOST" and editable.finder_info is not None:
        raise InvalidReport(
            [
                FieldIssue(
                    field="finder_info",
                    code="invalid",
                    message="Only found items have finder details.",
                )
            ]
        )


class Reports:
    def __init__(self, workflow: ReportWorkflow, adapters: ReportAdapters):
        self.workflow = workflow
        self.adapters = adapters

    async def create(self, token: str, key: UUID, request: CreateDraft) -> Review:
        _check_fields(request.editable)
        kind = request.editable.kind
        if (kind == "FOUND" and not (request.custody_location or "").strip()) or (
            kind == "LOST" and request.custody_location is not None
        ):
            raise InvalidReport(
                [
                    FieldIssue(
                        field="custody_location",
                        code="invalid",
                        message="Provide a custody location for found items only.",
                    )
                ]
            )
        photo = None
        if request.photo_id is not None:
            if self.adapters.resolve_photo is None:
                raise PermissionError
            actor = await store.photo_owner(token, kind)
            try:
                async with asyncio.timeout(self.workflow.settings.image_timeout):
                    photo = PrivatePhoto.model_validate(
                        await self.adapters.resolve_photo(actor, request.photo_id)
                    )
            except PermissionError:
                raise
            except Exception:  # noqa: BLE001 - hide storage paths and provider errors
                raise AdapterUnavailable from None
        saved = await store.create_draft(token, key, request, photo)
        return await self._review(token, saved)

    async def process_draft(
        self, token: str, report_id: UUID, revision_id: UUID
    ) -> Review:
        saved = await store.open_draft(token, report_id, revision_id)
        return await self._review(token, saved)

    async def _description(self, saved: store.Snapshot) -> str | None:
        text = saved.draft.editable.description
        if not text or not self.adapters.permit_description:
            return text if saved.sensitivity == "CLEARED" else None
        try:
            async with asyncio.timeout(self.workflow.settings.local_timeout):
                permitted = await asyncio.to_thread(
                    self.adapters.permit_description, text
                )
                return ExtractionInput(description=permitted).description
        except Exception:  # noqa: BLE001 - no raw fallback on filter failure
            trace.get_current_span().add_event("description_withheld")
            return None

    async def _image(self, saved: store.Snapshot) -> ClearedImage | None:
        if (
            not self.adapters.read_photo
            or saved.sensitivity != "CLEARED"
            or not saved.photo_key
            or not saved.photo_type
        ):
            return None
        try:
            async with asyncio.timeout(self.workflow.settings.image_timeout):
                data = await self.adapters.read_photo(saved.photo_key)
                return ClearedImage(mime_type=saved.photo_type, data=data)
        except Exception:  # noqa: BLE001 - missing private storage permits text only
            trace.get_current_span().add_event("image_withheld")
            return None

    async def _evidence(self, saved: store.Snapshot) -> ExtractionInput:
        if saved.sensitivity == "SENSITIVE" or not self.workflow.has_extractor:
            return ExtractionInput()
        description, image = await asyncio.gather(
            self._description(saved), self._image(saved)
        )
        return ExtractionInput(description=description, image=image)

    async def _review(self, token: str, saved: store.Snapshot) -> Review:
        draft = saved.draft
        review = await self.workflow.ainvoke(
            draft, evidence=await self._evidence(saved)
        )
        # Recheck assignment and version after slow external work.
        current = await store.read_revision(token, draft.report_id, draft.revision_id)
        if (
            current.approved_at is not None
            or current.draft.edit_version != draft.edit_version
        ):
            raise store.StaleReview
        return review

    async def save(
        self,
        token: str,
        report_id: UUID,
        revision_id: UUID,
        request: ReviewedDraft,
        *,
        preserve_attributes: bool = False,
    ) -> Review:
        _check_fields(request.editable)
        saved = await store.save_review(
            token, report_id, revision_id, request, preserve_attributes=preserve_attributes
        )
        return await self.workflow.manual_review(saved.draft)

    async def _embedding_text(self, saved: store.Snapshot) -> str | None:
        build = self.adapters.embedding_text
        if saved.sensitivity == "SENSITIVE" or build is None:
            return None
        editable = saved.draft.editable
        try:
            async with asyncio.timeout(self.workflow.settings.local_timeout):
                text = await asyncio.to_thread(
                    build, editable.description, editable.attributes
                )
        except Exception:  # noqa: BLE001 - withhold unfiltered content on any failure
            raise AdapterUnavailable from None
        if text is not None and (
            not isinstance(text, str)
            or not text.strip()
            or len(text) > 8000
            or "\x00" in text
        ):
            raise AdapterUnavailable
        return text

    async def approve(
        self, token: str, report_id: UUID, revision_id: UUID, request: ReviewedDraft
    ) -> Approval:
        saved = await store.read_revision(token, report_id, revision_id)
        draft = saved.draft
        if (
            draft.edit_version != request.edit_version
            or draft.editable != request.editable
        ):
            raise store.StaleReview
        cleared_text = None
        if saved.approved_at is None:
            validation = await self.workflow.validate_report(draft.editable)
            if not validation.can_approve:
                raise InvalidReport(validation.issues)
            cleared_text = await self._embedding_text(saved)
        return await store.commit_approval(token, draft, cleared_text)

    async def start_edit(self, token: str, report_id: UUID, base: UUID) -> Review:
        saved = await store.start_edit(token, report_id, base)
        return await self.workflow.manual_review(saved.draft)
