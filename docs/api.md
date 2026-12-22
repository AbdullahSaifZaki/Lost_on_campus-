# Lost on Campus API

FastAPI exposes 23 authenticated operations. Open [Swagger UI](http://127.0.0.1:8000/docs) or [OpenAPI JSON](http://127.0.0.1:8000/openapi.json) on the running server for request and response schemas.

## Setup

From the repository root, install the pinned packages in the project's Python 3.14 virtual environment.

```sh
.venv/bin/python -m pip install -r requirements.txt
```

Use a private `.env` based on [the template](../.env.example). Use distinct strong passwords and a random 64-character lowercase hex `CONTEXT_KEY`. Keep all credentials out of source control. For a fresh, dedicated Compose database, run the installer once.

```sh
docker compose up -d --wait db
(
  set -a
  . ./.env
  set +a
  docker compose exec -T -e APP_DB_PASSWORD -e WORKER_DB_PASSWORD -e CONTEXT_KEY db \
    sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" exec psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f /migrations/install.psql'
)
```

For an existing database, apply only the missing migrations in order as the database administrator. If the database is at 005, start with [006](../backend/database/migrations/006_embedding_provider_permanent.sql) and [007](../backend/database/migrations/007_dashboard.sql). For a database at 007, the following commands install [report deletion](../backend/database/migrations/008_delete_lost_report.sql) and [draft autosave](../backend/database/migrations/009_draft_details.sql) together.

With a configured native administrator connection, run

```sh
psql -X -1 -v ON_ERROR_STOP=1 -d campus \
  -f backend/database/migrations/008_delete_lost_report.sql \
  -f backend/database/migrations/009_draft_details.sql
```

With Compose, run

```sh
docker compose exec -T db sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" exec psql -X -1 -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f /migrations/008_delete_lost_report.sql -f /migrations/009_draft_details.sql'
```

### Accounts and assignments

Auth0 hosts sign-in and logout for pre-created accounts. The browser sends an API access token in `Authorization: Bearer <token>` and clears its local credentials on logout. Set `AUTH0_ISSUER` to the tenant HTTPS origin with trailing slash and `AUTH0_AUDIENCE` to the API identifier. The API verifies the token and resolves the active account, role and record access in PostgreSQL.

Provision verified subjects as an administrator. A found item is automatically assigned to its registering officer. **Assign the loss to the same officer** before classification or matching. The administrator can do this when the draft first appears. Replace the example subjects and the psql variable with real values.

```sql
SET ROLE loc_admin;
INSERT INTO campus.users(auth0_sub,role) VALUES
  ('auth0|student-example','CAMPUS_USER'),
  ('auth0|officer-example','SECURITY_OFFICER');

-- Set lost_report_id in psql with \set lost_report_id '...'
UPDATE campus.reports AS r SET assigned_officer_id=u.id
FROM campus.users AS u
WHERE r.id=:'lost_report_id'::uuid AND r.kind='LOST' AND r.created_by<>u.id
  AND u.auth0_sub='auth0|officer-example' AND u.role='SECURITY_OFFICER' AND u.active;
RESET ROLE;
```

### API and worker

Run the API with only its own credentials. For private local photos, set `PHOTO_ROOT` to the absolute path of an existing, writable directory outside the web root. Use the physical path without symbolic links (`pwd -P` on macOS or Linux). Use a separate directory per deployment and include it in backups. When unset, the photo adapter uses a private Vercel Blob store with `BLOB_READ_WRITE_TOKEN`. Optional extraction requires both a model choice and an API key. Manual entry and approval work without either integration.

```sh
(
  . ./.env
  export DB_HOST DB_PORT POSTGRES_DB APP_DB_PASSWORD CONTEXT_KEY AUTH0_ISSUER AUTH0_AUDIENCE
  export PHOTO_ROOT BLOB_READ_WRITE_TOKEN OPENAI_API_KEY EXTRACTOR_MODEL
  unset POSTGRES_PASSWORD WORKER_DB_PASSWORD
  .venv/bin/python -m uvicorn backend.main:app --reload
)
```

Each API process reuses up to eight PostgreSQL connections. Up to 128 requests can wait for a connection for five seconds. Excess requests receive HTTP 503. Keep the total across processes and replicas below the `loc_app` limit of 30 connections. Three API processes use at most 24. Each transaction checks the database role and binds the current signed identity again.

Each approval queues one job. Run the separate worker once per job, or have a process scheduler invoke it repeatedly. Use only synthetic or consented, redacted demo data. The prototype's [local filter](../backend/services/embeddings.py) can miss personal information. Sensitive revisions skip provider input. Extraction receives a description after the same local filter removes contact details, ID numbers and likely names; nothing is sent if no safe text remains. Only officer-cleared photos are eligible for extraction.

```sh
(
  . ./.env
  export DB_HOST DB_PORT POSTGRES_DB WORKER_DB_PASSWORD OPENAI_API_KEY
  unset POSTGRES_PASSWORD APP_DB_PASSWORD CONTEXT_KEY BLOB_READ_WRITE_TOKEN
  .venv/bin/python -m backend.database.embedding_worker --once
)
```

Matching uses current READY vectors of the same model, initially `text-embedding-3-small` with 1536 dimensions. A missing safe payload produces a failed job. Correct and approve a new revision in that case. A provider failure with retained filtered input can be retried by the assigned officer.

## Endpoint guide

All IDs are UUIDs. List routes accept `limit` (1–100, default 25) and `offset` (default 0) and return arrays. Candidate ranking is capped at 20. A search with no results returns `[]`. Render all user-entered text as plain text.

### Reports and photographs

| Method and path | Purpose |
| --- | --- |
| `GET /me` | Resolve the current account ID and role for dashboard selection. |
| `GET /reports/options` | Load the versioned category and color vocabulary. |
| `GET /reports` | List own losses and assigned cases. Filter by `kind`, `status` or literal search text `q`. |
| `GET /reports/{report_id}` | Get current status, collection information, approved form and any active draft. |
| `DELETE /reports/{report_id}` | Remove your own lost draft or pending report from tracking and matching. Returns 204 on success, 404 for missing or ineligible records and 409 if the item was found or returned. |
| `POST /photos` | Send multipart field `file`. Returns an opaque, uploader-scoped `photo_id` with 201. |
| `GET /reports/{report_id}/revisions/{revision_id}/photo` | Read authorized image bytes. Use the revision's `photo_available` flag. |
| `POST /reports/drafts` | Start a report with a fresh UUID `Idempotency-Key` header. Only officers register found items. |
| `POST /reports/{report_id}/drafts` | Open or resume a correction with `{"approved_revision_id":"…"}`. |
| `POST /reports/{report_id}/drafts/{revision_id}/review` | Retry processing or reload a review after classification. |
| `PUT /reports/{report_id}/drafts/{revision_id}` | Save the complete edited form and its current `edit_version`. Pass `?preserve_attributes=true` to save only non-attribute fields and keep the existing attribute choices. |
| `POST /reports/{report_id}/drafts/{revision_id}/approve` | Explicitly approve the exact saved form and version after human review. |

Deletion is a terminal status change. It removes the assignment and hides the report, its revisions and photos from both dashboards and direct access. The database retains the records for auditing. The server locks the report before checking its status so a confirmed match cannot be deleted.

For example, send this body to `POST /reports/drafts`.

```json
{
  "editable": {
    "kind": "LOST",
    "description": "Blue canvas bag with a broken zipper",
    "event_at": "2026-12-10T14:30:00+03:00",
    "event_location": "Library"
  }
}
```

For a found item, set `kind` to `FOUND`, supply `editable.finder_info` and add a top-level `custody_location`. For either kind, optionally add a top-level `photo_id` from the upload response. Original uploads are single-use. The API accepts still JPEG, PNG and WebP files up to 10 MiB and 16 megapixels, subject to the host's request limits. It strips metadata and stores a private JPEG. Only assigned officers can see restricted photos. Owners can see a lost-item photo when both the photo and revision are cleared. Configure cleanup for abandoned uploads separately, retaining all referenced keys.

Follow the [review contract](component_contracts.md#review-and-approval) for the complete form. Reuse the initial request key only for the same submission. A correction preserves the original approval and photo until a replacement is approved. The active version remains eligible for matching during corrections. Confirmation locks both reports against further edits.

### Assigned officers

| Method and path | Purpose |
| --- | --- |
| `PUT /reports/{report_id}/drafts/{revision_id}/classification` | Send `edit_version`, `sensitivity` and `photo_sensitivity`. Use `CLEARED`, `SENSITIVE` or `UNCLASSIFIED`. Classification increments the version. |
| `PUT /reports/{report_id}/custody` | Update `custody_location` before match confirmation. |
| `GET /reports/{report_id}/activity` | Read approval, location, decision and handover events. |
| `POST /reports/{report_id}/revisions/{revision_id}/embedding/retry` | Requeue a failed current job with safe input. Returns 202. |
| `GET /reports/{report_id}/candidates` | Rank eligible found reports for a pending loss by cosine similarity of at least 0.70. |
| `POST /matches` | Submit a decision for a current candidate. Returns 201 and a `match_id`. |
| `GET /matches` | List assigned decisions. Filter by `report_id` or `decision`. |
| `GET /matches/{match_id}` | Compare the two reviewed revisions and see any recorded handover. |
| `PUT /matches/{match_id}/return` | Record a verified physical collection, updating both reports together. |

Compare candidate details using the two report IDs. Submit only the candidate's four IDs plus the decision and optional location. The database recomputes the score. To reject, send `REJECTED` and omit the location. To confirm, send a public pickup location without private details.

```json
{
  "lost_report_id": "…",
  "found_report_id": "…",
  "lost_revision_id": "…",
  "found_revision_id": "…",
  "decision": "CONFIRMED",
  "collection_location": "Library security desk"
}
```

Confirmation sets the loss to `FOUND` and the item to `READY_FOR_COLLECTION`, then creates one in-app notification in the same transaction. At pickup, verify ownership in person and complete the handover before sending the following body. Both booleans must be true. Identical retries return the same receipt.

```json
{"ownership_verified":true,"handed_over":true,"handover_location":"Library security desk"}
```

### Notifications

| Method and path | Purpose |
| --- | --- |
| `GET /notifications` | Read the caller's alerts. Add `unread_only=true` for the inbox. |
| `PUT /notifications/{notification_id}/read` | Mark an owned notification read with an empty body. |

### Failures and retries

HTTP 401 indicates missing or invalid credentials. HTTP 403 denies the account or action. HTTP 404 covers absent and invisible resources. HTTP 409 requires refreshing state, including after stale or duplicate decisions. HTTP 413 and 415 cover oversized and invalid photos. HTTP 422 returns field `issues`. HTTP 503 indicates a dependency failure. After an uncertain write, reload the report or match before repeating it. Upload retries create fresh photo IDs. Never retry a decision or job request blindly.

## Verification

The [native runner](../tests/run_integration.py) creates and removes a private disposable database. It requires PostgreSQL 18 with pgvector and pgcrypto. The suite uses synthetic identities, mock storage and test vectors.

```sh
PATH="$HOME/.local/share/lost-on-campus/pg/bin:$PATH" .venv/bin/python tests/run_integration.py
```
