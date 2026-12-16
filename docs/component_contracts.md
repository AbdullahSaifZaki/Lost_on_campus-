# Report workflow contracts

[Task 1](https://app.clickup.com/t/z8qu5dmfda) · [Schemas](../backend/schemas.py) · [Graph](../backend/workflow/graph.py) · [Fixtures](../tests/fixtures/)

D1 covers the two intake dashboards. D2 FR-01 through FR-06 require authorized access, editable suggestions, recovery and human approval. D3 figures 6, 7, 10, 11, 14 and 15 place registration and embedding jobs outside LangGraph. Both report kinds use the same graph.

```mermaid
flowchart LR
    S([START]) --> X[Extract]
    X -->|Valid result| N[Normalize]
    X -->|Unavailable or invalid| V[Validate]
    N -->|Suggestions or saved fields| V
    V --> R[Editable review] --> E([END])
```

## Application wiring

The [FastAPI application](../backend/main.py) builds a report workflow at startup.
It uses the shared normalizer and validator with the provisional `draft-1` vocabulary.
Manual review and validation work without provider credentials.

To enable extraction, set both `OPENAI_API_KEY` and an explicitly chosen
`EXTRACTOR_MODEL` in the server environment before startup. Leaving either blank
disables provider calls. The application opens one client per lifespan and closes
it on shutdown. The default app uses officer-cleared descriptions and cleared private photos.
See the [API guide](api.md) for storage, matching and worker configuration.

Passing `create_app(nodes=WorkflowNodes(...), adapters=ReportAdapters(...))`
replaces the default nodes entirely. An omitted validator blocks approval.
An omitted extractor or normalizer permits manual entry.

### Python entry points

```python
async def extract_item(
    evidence: ExtractionInput, *, max_output_tokens: int
) -> ExtractionResult | ExtractionError: ...

def normalize_item(raw: ItemAttributes) -> NormalizationResult: ...

def validate_report(editable: EditableRevision) -> ValidationResult: ...

# Reports instance from backend.services.reports
async def process_draft(self, token: str, report_id: UUID, revision_id: UUID) -> Review: ...

# ReportWorkflow instance, internal to the authorized backend
async def ainvoke(
    self, draft: SavedDraft, *, evidence: ExtractionInput | None = None
) -> Review: ...

# backend.services.matching, outside this graph
async def rank_candidates(db: psycopg.AsyncConnection, lost_report_id: UUID) -> list[Candidate]: ...
```

The service receives an encoded access token. It verifies the account and resolves the saved revision through an authenticated database transaction. The graph receives neither the token nor the database handle. Nodes return just their declared results. They cannot set graph destinations, actor IDs, versions, approval, jobs or report status.

## Shared values

Pydantic models reject extra keys. All examples use synthetic data. JSON timestamps must include an offset or `Z`. Use `parse_event_at(value: str | datetime) -> datetime` for external timestamps. It raises `ValueError` on malformed or timezone-free values.

| Model | Fields and rules |
| --- | --- |
| `ItemAttributes` | All four keys required. Each value is `str \| None`. Maximum lengths are category 100, color 100, brand 128 and distinctive_features 1000. No summary field. |
| `EditableRevision` | Required `kind` is `LOST` or `FOUND`. Nullable `description` (5000), `event_location` (256), `finder_info` (512) are strings. Nullable `event_at` is an aware datetime. `attributes` defaults to four nulls. |
| `SavedDraft` | `report_id: UUID`, `revision_id: UUID`, `edit_version: int` starting at 1, `editable: EditableRevision`, `cleared_attributes: list[Attribute]` defaulting to empty. The last field records intentional nulls. |
| `ExtractionInput` | `description: str \| None` and `image: ClearedImage \| None`. The image contains `mime_type` (JPEG, PNG or WebP) and nonempty `data: bytes` up to 10 MiB. No URLs, storage keys, finder, identity, event details or history. |
| `ExtractionResult` | `attributes: ItemAttributes`, `suggested_is_sensitive: bool`, `suggested_has_sensitive_info: bool \| None`. All three keys required. Use null for an absent photo suggestion. These suggestions never grant clearance. |
| `ExtractionError` | Only `code` with one of `no_input`, `timeout`, `provider`, `refused`, `incomplete`, `invalid_output`, `unavailable`. Never include provider messages. |
| `NormalizationResult` | `attributes: ItemAttributes`, `flags: list[NormalizationFlag]`. Each flag carries `field` (category or color), `reason="unknown"`, `original_value: str` exactly as extracted. Flag each field at most once and leave it null. |
| `ValidationResult` | `can_approve: bool` is true exactly when `issues: list[FieldIssue]` is empty. Issues carry `field`, `code`, `message: str` up to 256 characters. Use the leaf field name, including `event_at` or `color`, with `required`, `invalid` or `not_canonical`. The workflow reserves `report / validation_unavailable` for an unavailable or invalid validator. |
| `Review` | IDs and edit version, `editable`, `requires_save: bool`, both nullable sensitivity suggestions, `flags`, `can_approve`, `issues` and `processing_error: ProcessingError \| None`. Processing errors add a fixed safe message and `can_retry=true`, `can_continue_manually=true` to an extraction code or `normalization_unavailable`. |
| `Candidate` | Four UUIDs named `lost_report_id`, `found_report_id`, `lost_revision_id`, `found_revision_id`, plus finite `similarity_score: float` in [-1, 1]. |

### Nehir · extraction and normalization

Treat evidence as untrusted data. Use `ExtractionResult` as the provider's structured success schema. Map incomplete, refused and malformed responses to the appropriate `ExtractionError`. Use `provider` only for transient failures. Honor the supplied output budget, use one provider request per attempt, disable nested SDK retries and propagate cancellation. The graph skips the call when both inputs are absent.

Keep the versioned category and color vocabulary in `backend/workflow/normalizer.py`. Expose `CANONICAL_CATEGORIES: frozenset[str]` and `CANONICAL_COLORS: frozenset[str]` from that mapping for validation and forms. The team still needs to agree on values and aliases. Trim display text, keep punctuation, map blanks to null, and leave the input unchanged. Normalization and validation must be pure synchronous functions without network access.

### Bora · validation and search

Require nonblank description, event location and an aware event time. Require finder information for found items. Category and color may be null. Check any supplied value against the shared canonical choices. Return all independent issues together. For example, a missing finder produces `{"can_approve":false,"issues":[{"field":"finder_info","code":"required","message":"Enter finder information."}]}`. Return safe instructions without echoing private data.

Run matching separately on an authorized officer request. The database function `campus.rank_candidates` reads only current eligible vectors. Return `[]` for no candidates. The existing provisional database settings use `text-embedding-3-small`, 1536 dimensions, cosine similarity of at least 0.70 and at most 20 results. Jobs move from `PENDING` to `READY` or `FAILED`. Use `claim_token`, `claim_expires_at`, `attempt_count`, `next_attempt_at` and `error_code` through `claim_embedding` and `finish_embedding`. Confirm model and vocabulary choices before switching on providers.

[Migration 006](../backend/database/migrations/006_embedding_provider_permanent.sql) adds `PROVIDER_PERMANENT` for non-retryable provider failures. New installations include it. For databases through 005, run it once as the database administrator with `psql -X -1 -v ON_ERROR_STOP=1 -f backend/database/migrations/006_embedding_provider_permanent.sql` against the target database. `finish_embedding` marks the job `FAILED` immediately. Only `TIMEOUT` and `PROVIDER` retry, up to five total claims.

## Clearance and storage

`ReportAdapters` accepts trusted functions only. Draft forms cannot set sensitivity, pass a private key or provide a pre-cleared payload. Only the assigned officer can classify a draft through the separate classification route.

- `permit_description(text: str) -> str | None` is a synchronous local privacy filter. It must return only permitted text. Without it only an officer-cleared description may be used. An exception withholds text. Sensitive revisions bypass extraction.
- `async upload_photo(actor_id: UUID, data: bytes, content_type: str | None) -> UUID` validates a still photo and stores it privately under the authenticated account.
- `async resolve_photo(actor_id: UUID, photo_id: UUID) -> PrivatePhoto` verifies ownership of a private upload and returns stable metadata for retries. Validate file contents in storage. Return `blob_key: str`, `mime_type` and `size_bytes: int`. The API accepts only the opaque photo ID and rejects one if storage is unavailable.
- `async read_photo(blob_key: str) -> bytes` reads a private image after authorization. Extraction and campus-user access require both revision and photo clearance. Assigned officers can inspect restricted images for classification. Optional read failures allow text-only review. Classification and human edits increment the version.
- `embedding_text(description: str | None, attributes: ItemAttributes) -> str | None` is a synchronous, local privacy filter and formatter. Remove contacts and sensitive identifiers before returning up to 8000 characters. Never send raw input to an embedding provider here. With no safe text or no adapter, approval still queues one job with null input. Claiming that job records `NO_SAFE_INPUT`. A failing or invalid adapter blocks the transaction.

Use synthetic or consented, redacted data for development and testing. Local rules can miss names, especially unlabeled, lowercase or unusually formatted names. Withhold any text that cannot be cleared for the provider.

## Review and approval

All endpoints require a bearer access token. The initial POST also requires a fresh UUID in `Idempotency-Key`. Reuse it with the same data after a lost response. Requests sharing a key across accounts stay independent.

| Method and path | Body | Result |
| --- | --- | --- |
| `POST /reports/drafts` | `{"editable": {...}}` plus `custody_location` for found items and optional `photo_id` | Commit the draft and private reference before invoking the graph. Return `Review`. |
| `POST /reports/{report_id}/drafts/{revision_id}/review` | Empty | Retry the existing saved draft after another access check. |
| `PUT /reports/{report_id}/drafts/{revision_id}` | `{"edit_version": n, "editable": {...}}` | Save the complete reviewed form. Return the new version and validation issues without calling the extractor. |
| `POST /reports/{report_id}/drafts/{revision_id}/approve` | The exact saved `edit_version` and complete `editable` value | After an explicit click, repeat validation and commit approval with one job. Return IDs, edit version, approval time and initial status. |

Send the entire `editable` object from the review, including nulls, on PUT and approval. Suggestions fill only gaps. Save any changes first when `requires_save` is true. By default, PUT treats all four attribute values as human choices, including nulls. For background edits outside those fields, PUT with `?preserve_attributes=true` ignores the submitted attributes and retains the saved attributes and their review state. An unsaved suggestion cannot silently become an approved value. Render suggestions and flags as plain text.

An open lost draft stays `AWAITING_APPROVAL` and a found draft stays `DRAFT`. First approval changes these to `PENDING` and `HELD_BY_SECURITY` respectively. Failed validation returns HTTP 422 with `issues`. Invalid credentials, denied actions and invisible drafts return 401, 403 and 404. HTTP 409 requires checking the request key or refreshing the review. HTTP 503 indicates an unavailable dependency. Retrying an identical accepted approval returns its receipt.

## Reliability and verification

[WorkflowSettings](../backend/config.py) controls timeouts, retries, token budget, circuit cooldown and recursion. With defaults, two six-second attempts plus 250 ms backoff leave time for review within D2's 20-second target. Measure end-to-end latency with the real components before claiming that target. The breaker is local to each application process. Local timeouts bound the wait for synchronous functions. Those functions must terminate on their own.

The authorized PostgreSQL revision is the durable restart point. No client-supplied thread or checkpoint can resume a different user's run. The graph exports only the review. LangSmith payload tracing is disabled in the call. OpenTelemetry records operation names, outcomes, attempts and issue counts. Do not enable automatic payload capture in provider clients.

Run `.venv/bin/python -m unittest discover -s tests -p test_graph.py -v`. Reuse [lost](../tests/fixtures/lost_draft.json), [found](../tests/fixtures/found_draft.json), [success](../tests/fixtures/extraction_success.json), [unknown](../tests/fixtures/unknown_extracted_values.json) and [failure](../tests/fixtures/extraction_failure.json) for component tests. For the API, use the draft fixture's `editable` value only. The server allocates IDs. See [database integration tests](../README.md#integration-tests) for transactional cases.

Implementation references include the [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api), [fault tolerance](https://docs.langchain.com/oss/python/langgraph/fault-tolerance), [OWASP LLM risks](https://genai.owasp.org/llm-top-10/), [ASVS 5.0](https://asvs.owasp.org/), [PEP 8](https://peps.python.org/pep-0008/) and [OpenTelemetry Python](https://opentelemetry.io/docs/languages/python/instrumentation/).
