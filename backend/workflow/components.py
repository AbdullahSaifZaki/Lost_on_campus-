"""Component interfaces and fault boundaries. No model, database or storage clients."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic
from typing import Protocol

from opentelemetry import trace
from pydantic import TypeAdapter, ValidationError

from backend.config import WorkflowSettings
from backend.schemas import (
    EditableRevision,
    ExtractionError,
    ExtractionInput,
    ExtractionResult,
    FieldIssue,
    ItemAttributes,
    NormalizationResult,
    ValidationResult,
)

type Extraction = ExtractionResult | ExtractionError
_extraction = TypeAdapter(Extraction)
_tracer = trace.get_tracer(__name__)


class Extractor(Protocol):
    async def __call__(
        self, evidence: ExtractionInput, /, *, max_output_tokens: int
    ) -> Extraction: ...


@dataclass(frozen=True, slots=True)
class WorkflowNodes:
    extract_item: Extractor | None = None
    normalize_item: Callable[[ItemAttributes], NormalizationResult] | None = None
    validate_report: Callable[[EditableRevision], ValidationResult] | None = None


class Components:
    """One instance per application event loop. Only failure counters span requests."""

    def __init__(self, nodes: WorkflowNodes, settings: WorkflowSettings):
        self.nodes = nodes
        self.settings = settings
        self._failures = 0
        self._blocked_until = 0.0

    async def extract(self, evidence: ExtractionInput) -> Extraction:
        if not (evidence.description or "").strip() and evidence.image is None:
            return ExtractionError(code="no_input")
        extract_item = self.nodes.extract_item
        if extract_item is None or monotonic() < self._blocked_until:
            return ExtractionError(code="unavailable")

        result: Extraction = ExtractionError(code="unavailable")
        for attempt in range(self.settings.max_attempts):
            if attempt:
                await asyncio.sleep(self.settings.retry_delay * 2 ** (attempt - 1))
                if monotonic() < self._blocked_until:
                    return ExtractionError(code="unavailable")
            with _tracer.start_as_current_span(
                "workflow.extract", record_exception=False
            ) as span:
                try:
                    async with asyncio.timeout(self.settings.attempt_timeout):
                        result = _extraction.validate_python(
                            await extract_item(
                                evidence,
                                max_output_tokens=self.settings.max_output_tokens,
                            )
                        )
                except TimeoutError:
                    result = ExtractionError(code="timeout")
                except ConnectionError:
                    result = ExtractionError(code="provider")
                except ValidationError:
                    result = ExtractionError(code="invalid_output")
                except Exception:  # noqa: BLE001 - never expose provider exceptions
                    result = ExtractionError(code="unavailable")
                span.set_attribute("workflow.attempt", attempt + 1)
                span.set_attribute(
                    "workflow.outcome",
                    result.code if isinstance(result, ExtractionError) else "ok",
                )
            if isinstance(result, ExtractionResult) or result.code not in {
                "timeout",
                "provider",
            }:
                break

        if isinstance(result, ExtractionError) and result.code in {
            "timeout",
            "provider",
            "unavailable",
        }:
            self._failures += 1
            if self._failures >= self.settings.failure_threshold:
                self._blocked_until = monotonic() + self.settings.cooldown
                self._failures = 0
        else:
            self._failures = 0
        return result

    async def normalize(self, raw: ItemAttributes) -> NormalizationResult | None:
        if self.nodes.normalize_item is None:
            return None
        try:
            async with asyncio.timeout(self.settings.local_timeout):
                result = NormalizationResult.model_validate(
                    await asyncio.to_thread(self.nodes.normalize_item, raw)
                )
                if any(getattr(raw, f.field) != f.original_value for f in result.flags):
                    return None
                return result
        except Exception:  # noqa: BLE001 - discard failed component output
            trace.get_current_span().add_event("normalization_unavailable")
            return None

    async def validate(self, editable: EditableRevision) -> ValidationResult:
        if self.nodes.validate_report is not None:
            try:
                async with asyncio.timeout(self.settings.local_timeout):
                    return ValidationResult.model_validate(
                        await asyncio.to_thread(self.nodes.validate_report, editable)
                    )
            except Exception:  # noqa: BLE001 - approval must fail closed
                trace.get_current_span().add_event("validation_unavailable")
        return ValidationResult(
            can_approve=False,
            issues=[
                FieldIssue(
                    field="report",
                    code="validation_unavailable",
                    message="Validation is unavailable. Save your changes and retry.",
                )
            ],
        )
