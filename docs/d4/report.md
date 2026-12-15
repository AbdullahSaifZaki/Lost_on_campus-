# 1. Introduction

## Purpose and scope

Campus users report losses and security officers register found items. The main risk is a change of state without sufficient authority or evidence. This plan follows both records from intake to collection.

The backend exposes 22 authenticated operations across 21 paths. Nine receive detailed business tests. Existing regression and authentication checks cover additional routes. The plan also identifies browser and hosted acceptance trials.

## Architecture under test

FastAPI validates credentials and forms. A signed database transaction stores the draft. LangGraph prepares suggestions for human review. Approval queues the embedding job. Officers decide matches and record verified handovers.

@table 136,371
Layer | Current implementation
Intake and review | Four draft operations in main.py and 18 dashboard operations in dashboard.py share signed transactions.
AI and validation | The workflow package owns the graph, extractor, provisional vocabulary, validator and review projection.
Persistence and search | Seven migrations, a pgvector query, the embedding worker and signed transactions support the record lifecycle.
Browser and cloud | The photo API has a private Blob adapter. Storage calls use doubles. No browser dashboard or hosted session was exercised.
@end

@caption Project inventory. The full file, requirement and coverage map is in docs/d4/inventory.md.

## Tools used

Python unittest and TestClient drive the tests. Docker hosts PostgreSQL with pgvector. Coverage.py measures statements and Locust loads Uvicorn. Section 8 lists versions.

## References

@references

> Use the links or the Attachments panel in a compatible PDF reader. D3 also includes the development plan, D1 v1.3 of 21 October 2026.

---

# 2. Test strategy

## 2.1 Unit testing strategy

Each case arranges a fixture or controlled dependency, calls the actual component, then asserts both output and important side effects. Assertions cover normal values, exact bounds, malformed input, authorization failures and unavailable collaborators. A local RSA key makes verification repeatable without contacting Auth0. Fixed JSON fixtures supply extraction results. Test doubles isolate the component from its collaborators, including the provider, key lookup and failing callbacks.

The target is 80% statement coverage per selected module. The isolated run measures only the 20 new unit tests. The combined run measures every discovered test. Section 5 reports both. Coverage includes imports and excludes SQL, third-party libraries and unimplemented UI code. It does not measure all possible branches.

## 2.2 Integration/API testing strategy

Start a fresh database on a random loopback port. Apply install.psql with migrations 001 to 007. Check versions, an empty user table and four migration 007 objects. Seed synthetic roles. TestClient enters the real application lifespan and exercises bearer parsing, RS256 verification, service calls, workflow transitions, signed transactions and row-level security. A local key replaces the remote key lookup.

Use fresh UUIDs for requests and separate accounts for ownership checks. Confirm states through authenticated reads. The administrator is limited to synthetic setup, fault injection and independent observations. Exercise concurrent retries and rollback. Close clients, stop the disposable Compose service and release its in-memory data after each suite. A unique Compose project isolates every run.

### Acceptance and recovery

For D2 NFR-02 every defined unauthorized request and incomplete handover must be denied. A hidden record and a missing one must be indistinguishable. A failed approval must leave the draft intact without a queue entry. Repeating an accepted request must preserve a single outcome. Review both responses and persisted state before classifying a failure.

The existing matching and tracking tests substitute token decoding for selected fixtures. The D4 HTTP tests verify signed claims and the real access rules together. A fixed extraction response replaces the paid model. The tracking tests substitute the Blob SDK. In-app notifications use the actual database.

## 2.3 Performance testing strategy

POST /reports/drafts is the implemented write path closest to D2 NFR-01. It includes two authenticated database transactions and an editable review. A Locust user submits a fresh synthetic loss, waits 0.5 seconds and repeats. The client validates the payload as well as HTTP status. A 30-second window starts after ramp-up and one second of settling. Section 4.3 gives the gates selected before execution.

> Release evidence requires successful assertions and no unexplained skips. Real paid inference, third-party load, trial users and physical handover are outside this execution.

---

# 3. Test cases

## Coverage model

The five-column catalogue defines expected outcomes before execution. One case can require several assertions or reuse several methods. A separate register identifies the actual method, blocker or skip reason. Test totals count unique unittest methods. Locust samples and repeated runs never increase those totals.

@table 98,198,211
Requirement | Test focus | Case references
FR-01 / NFR-02 | Identity, roles and isolation | 001-004, 018-020, 024-026, 028, 060, 064-065, 090, 092, 104, 106
FR-02 and FR-03 | Lost and found intake, custody | 005-008, 021-024, 033-034, 066-067, 077-078, 088-089, 108-109
FR-04 and FR-05 | Extraction, correction, approval | 009-014, 027, 029-035, 041-049, 061-062, 069, 079-080, 105, 107-108
FR-06 / NFR-04 | Saved drafts, retry and rollback | 019, 022, 030, 043, 050-051, 077-086
FR-07 | Embeddings and ranking | 015-017, 052-059, 071, 081, 084, 093-094, 107
FR-08 | Decisions and ownership | 038, 040, 082-083, 086-087, 095-098, 101-103
FR-09 | Alerts and tracking | 039, 068, 070, 083-084, 091-092, 099-100, 106
FR-10 | Custody, handover and audit | 034, 040, 086, 088, 101-103, 110
NFR-01 / NFR-03 | Time to review and usability | 063, 072-073
NFR-05 / NFR-06 | Structure and browser support | 036-037, 074-076
@end

@caption Table 1. Requirements sampled by case ID. Numbers include the TC- prefix in the catalogue.

## Interpreting the lifecycle

A draft may be incomplete. An approved report may not. A lost draft opens for review as AWAITING_APPROVAL. A found draft stays DRAFT until an officer approves it. Registration produces PENDING or HELD_BY_SECURITY. Only confirmation records a collection location. A verified handover changes both records to RETURNED.

> TC-077 to TC-086 define ten browser journeys for D1 SC1 and D2 NFR-04. They remain blocked even when their database steps pass. US-20 is deferred. University identity integration and automatic ownership verification are excluded by D2.

---

@cases

---

@register

---

# 4. Test implementation

## 4.1 Unit tests • identity and form contracts

### Identity resolution

@path backend/database/connection.py   /   _subject   /   TC-001 to TC-004

The transaction layer maps a signed access token to a subject. These cases use PyJWT and a temporary RSA key. They exercise a valid subject, an expired claim, the wrong audience, the 255-character limit, invalid characters and failed key retrieval. Only discovery of the public key is substituted.

@snippet 002

@caption Listing 1. The same trusted signer isolates two invalid claim sets.

### Reviewed form contract

@path backend/schemas.py   /   ReviewedDraft and PrivatePhoto   /   TC-005 to TC-008

Pydantic enforces complete replacements and strict edit versions. The cases also compare equivalent UTC offsets and cover a photograph at the byte limit. Removing an optional field from a reviewed form is different from clearing it explicitly.

@snippet 008

@caption Listing 2. The second construction restores an explicit empty choice.

## Fixture design

Both form and identity checks execute without a database. The verifier receives only the signer’s public key. Negative claim tests use the same signing key as the positive test, which isolates the audience and expiry checks. The form cases use the saved lost-item fixture and replace one field at a time.

> All code excerpts show the actual test methods. Each method arranges inputs, invokes the component and verifies its result or expected exception.

---

# 4.1 Unit tests

## Review projection and workflow recovery

### Preserving an editor’s choices

@path backend/workflow/review.py   /   merge_suggestions   /   TC-009 to TC-011

The pure projection takes a saved draft and suggestions. It fills a genuine gap, preserves an edited brand and respects a cleared color. Other cases check refusal, missing normalization and validation issues. The draft is the durable recovery point and must remain unchanged.

@snippet 009

@caption Listing 3. The source fixture has a human brand and an intentionally cleared color.

### Bounded recovery

@path backend/workflow/components.py   /   Components   /   TC-012 to TC-014

The component boundary validates node results, limits retries and blocks invalid approvals. A deterministic provider sequence tests recovery without a network call. Separate cases discard a flag that misquotes its input and prevent a validator exception from exposing private text.

@snippet 012

@caption Listing 4. Both extraction attempts must receive the configured output budget.

---

# 4.1 Unit tests

## Privacy and public error handling

### Report service

@path backend/services/reports.py   /   Reports   /   TC-015 to TC-017

The service decides which evidence can reach extraction and which text can enter a job. Tests use controlled formatter and image callbacks. Exactly 8,000 permitted characters are accepted. Empty strings, NUL, oversized values, wrong types and exceptions fail safely. Restricted evidence bypasses both adapters.

@snippet 017

@caption Listing 5. An empty result alone would miss a private storage read.

### HTTP exception mapping

@path backend/main.py   /   _error and _invalid_request   /   TC-018 to TC-020

The HTTP boundary maps dependency failures and invalid credentials to stable public responses. The request-validation test checks the issue cap and proves the private marker is absent. Additional tests verify a generic 503 and the 401 bearer challenge.

@snippet 018

@caption Listing 6. A synthetic invalid request exercises the 32-issue limit.

> All six listings come from tests/test_tpi_unit.py. Fixture construction appears in setUp or setUpClass where shared. Existing extractor, normalizer, validator, graph, embedding, worker and matching tests remain in the regression suite.

---

# 4.2 Integration/API tests

## Report intake and review

@path POST /reports/drafts

A complete synthetic loss yields a 200 Review, normalized headphone suggestions and a durable AWAITING_APPROVAL revision. Two simultaneous requests reuse a UUID and obtain one identical review. A changed payload under that UUID returns 409. The database count increases once. An officer must provide custody details. A student cannot register a found item.

@evidence 021,022,023,024,026,089,090

@caption Evidence 1. Request key, role, authentication, size and storage controls.

@path POST /reports/{report_id}/drafts/{revision_id}/review

A review retry has no body. The same user sees the same draft IDs and edit version. A different user and a nonexistent record both receive 404. Reopening an approved revision returns 409. The same privacy check applies when a different student attempts approval.

@evidence 025,027,028,035

@caption Evidence 2. Retries, missing credentials and invisible records.

## Shared controls

TC-025 calls all four report operations without a credential and checks the 401 challenge. TC-028 exercises review, save and approval for a stranger and for missing IDs. Every checked response must disable caching and MIME sniffing. No endpoint, workflow, validator or database transaction is replaced in these D4 requests.

> Evidence excerpts retain the method name and outcome from evidence/api.log. The full runner output and screenshot appear in the evidence archive. Request bodies use tests/fixtures/lost_draft.json and synthetic found-item fields.

---

# 4.2 Integration/API tests

## Editing and final registration

@path PUT /reports/{report_id}/drafts/{revision_id}

The complete form includes edit_version, editable and explicit nulls. A 200 response advances the version. Reopening preserves the corrected location and cleared color. A second writer using the old version receives 409. Omitting a nullable field or submitting version zero returns 422.

@evidence 029,030,031

@caption Evidence 3. Replacement, conflict and schema checks.

@path POST /reports/{report_id}/drafts/{revision_id}/approve

Approval requires the exact saved values. Unsaved suggestions produce 409. An incomplete found record returns a 422 finder issue with no job. A successful 200 Approval includes the status and timestamp. Retrying a valid approval returns the same receipt. Independent queries confirm the queue and audit effects.

@evidence 032,033,034

@caption Evidence 4. Registration of lost and found items.

@path GET /openapi.json

FastAPI publishes the application schema. TC-036 checks the four operation identifiers, secured routes, required header, request models and 200 response models. TC-037 checks that POST returns 405 with GET allowed. This public resource has no authentication or database side effects.

@evidence 036,037

@caption Evidence 5. A real framework contract endpoint.

> The OpenAPI document is supplementary evidence. Nine business operations are tested across this section. The authentication inventory is recorded independently in evidence/routes.json.

---

# 4.2 Integration/API tests

## Approved detail, ranking and decisions

@path GET /reports/{report_id}

TC-091 creates, saves and approves a loss before reading it as its owner. The 200 response contains the approved revision ID, the complete saved form, PENDING status and no active draft. The same report returns 404 to another student, indistinguishable from a missing ID. A request without credentials returns 401 and a Bearer challenge.

@evidence 091,092

@caption Evidence 6. The authorized read and two privacy boundaries.

@path GET /reports/{report_id}/candidates

The assigned officer requests an approved loss after both embeddings become READY. The response must include the exact pair of report and revision IDs with cosine similarity near 1.0. Scores must be at least 0.70, ordered highest first, with at most 20 results. A student receives 403, an unknown ID gives 404 and a confirmed loss returns 409.

@evidence 093,094

@caption Evidence 7. Ranking and eligibility at the HTTP boundary.

@path POST /matches

An officer confirms two current revisions with a public collection point. A 201 decision changes the two states to FOUND and READY_FOR_COLLECTION. Rejection removes the suggestion without notifying the owner. An outdated revision, an unauthorized role, a client-supplied score and a blank location all fail. In a concurrent confirmation, one request returns 201 and the other 409. A database read verifies one decision and the owner sees one alert.

@evidence 095,096,097,098

@caption Evidence 8. State changes, invalid inputs and duplicate decisions.

> Synthetic vectors make eligibility deterministic. The application calculates the similarity and enforces all decision rules. The test does not estimate the accuracy of a live embedding model.

---

# 4.2 Integration/API tests

## Notifications and verified collection

@path GET /notifications

After confirmation the owner receives a single unread alert for the selected loss. Its public fields include the collection point. Neither a private finder value nor the corresponding found ID appears. Another user sees no matching row and receives 404 when attempting to mark the message read. The owner can repeat the read update. The message remains in history and disappears from the unread filter.

@evidence 099,100

@caption Evidence 9. Recipient scope, public fields and durable read state.

@path PUT /matches/{match_id}/return
A valid request requires an officer, a confirmed decision, two true Boolean values and a handover location. Invalid evidence yields 422 and leaves the decision open. Unknown, unauthorized and rejected matches give 404, 403 and 409 respectively. A successful 200 response contains a receipt and timestamp. An identical retry returns that receipt. A different location conflicts.

The test reads both reports again and counts MATCH_CONFIRMED, OWNERSHIP_VERIFIED and ITEM_RETURNED once each in both activity histories. A returned loss cannot be reopened for correction.

@evidence 101,102,103,105

@caption Evidence 10. Handover controls, replay, activity history and edit lock.

## Authentication across the application

TC-104 enumerates the OpenAPI methods, supplies syntactically valid UUIDs and omits the bearer token. All 22 operations across 21 paths declare HTTPBearer and respond with 401 and a Bearer challenge. This checks the authentication boundary only. The existing tracking suite also exercises filters, custody, failed-job retry, correction, classification and private image retrieval with simulated storage.

@evidence 104

@caption Evidence 11. The per-operation status register is in evidence/routes.json.

---

# 4.2 Integration/API tests

## From a possible match to collection

The database functions enforce eligibility, read scope and physical custody beneath the HTTP layer. TC-038 to TC-040 and TC-087 to TC-088 exercise that layer directly. They use the actual database roles for the application and signed synthetic user contexts.

@table 120,187,200
Operation | Controlled condition | Observed outcome
rank_candidates | Two approved revisions with the same seeded vector and an assigned officer | One eligible result for the selected pair
decide_match | Blank collection point, valid confirmation and repeated confirmation | Invalid and duplicate actions rejected. One confirmed pair and one alert
notifications | Second student reads and attempts a change, then owner marks the message read | Stranger sees no row. Owner sees Shelf A and the read state persists
record_return | Missing verification or incomplete handover, then valid and repeated pickup | Both incomplete cases blocked. One receipt, two RETURNED states and two handover events
decide_match | Found embedding becomes PENDING after listing | No decision, alert or change of custody
move_item | Assigned officer moves the item. A student tries another location | Only Cabinet persists and the audit includes LOCATION_UPDATED
@end

@caption Table 3. Additional SQL integration evidence for FR-07 to FR-10.

@evidence 038,039,040,087,088

## Fixture boundaries

The setup uses administrative SQL to assign an officer and seed READY vectors for the specific revisions. The scoring query, authorization rules, decisions, notifications and return transactions run unchanged. The existing test_matching suite independently exercises the real worker with synthetic vectors. It checks threshold inclusion, tie order, the 20-result limit and failure recovery. These tests do not establish retrieval quality on real item descriptions.

---

# 4.3 Performance test

## One critical write flow

Locust runs Python users in a separate environment. It supports the same JSON fixtures as unittest and exports completion timings through request events. Each user presents a locally signed test credential and posts a fresh loss to one Uvicorn process on loopback. The load driver uses no external host and follows no redirects.

The service stores the draft, runs LangGraph and rereads the authorized revision. The extractor returns the same headphone attributes for exactly the permitted synthetic description. The production normalizer and validator process the result. A successful sample requires HTTP 200, valid UUIDs, version 1, a review that requires saving, approval eligibility, the expected category and no processing or field errors.

## Workload and acceptance gates

Four consecutive plateaus used 1, 10, 25 and 50 virtual users. Locust added up to five users per second. After one settling second, each measurement window lasted 30 seconds. Each virtual user waited 0.5 seconds after a response. The timeout was 25 seconds. A new idempotency key prevented unintended reuse.

@load

@caption Tables 4 and 5. Locust completions and latency in milliseconds. RPS is completed requests per second. The median uses the central value or central pair. Other percentiles use nearest rank.

The D2 proxy required at least 90% of all completions to be successful reviews within 20 seconds. Proposed local limits were P95 below 2,000 ms, errors below 1% and throughput of at least 0.5 RPS per user. All responses qualified within 20 seconds. The 50-user level missed both the P95 and throughput targets.

> The 1,244 timed requests had a weighted mean of 1,576.77 ms. The database contained 1,476 drafts including ramp, settling and drain traffic. Only completions inside the four timed windows enter these tables.

---

# 5. Test execution report

## 5.1 Automated test logs

The final regression discovered 225 distinct methods. The table partitions that run by source. The earlier baseline, focused reruns, coverage run and load samples are excluded from the total.

@table 165,58,58,55,60,111
Test category | Total | Passed | Failed | Skipped | Execution status
Existing tests | 166 | 160 | 0 | 6 | Passed with skips
New unit tests | 20 | 20 | 0 | 0 | Passed
New HTTP integration | 34 | 34 | 0 | 0 | Passed
New SQL workflows | 5 | 5 | 0 | 0 | Passed
Final regression | 225 | 219 | 0 | 6 | Passed with skips
@end

@caption Table 6. Non-overlapping counts. SQL workflow cases use HTTP setup and count only once.

The pre-change baseline also recorded 160 passes and six skips. One optional live extractor test requires external spend. Five alternate vocabulary tests are gated because the real normalizer is installed. The real-vocabulary cases passed. No new test was skipped. A separate run reproduced BUG-001 on the baseline.

## Measured statement coverage

@coverage

@caption Table 7. Covered statements divided by executable statements. The last row includes all backend Python modules. The two columns measure different suites.

Only the schema and review modules met the 80% target with the 20 new unit methods alone. The combined suite exceeded it for all six. Fifty-six statements remained unexecuted across 11 modules, including photo handling, connection setup and worker code. SQL coverage was assessed through behavior alone.

---

# 5.1 Automated test logs

## Unit test execution

@shot unit

@caption Figure 1. Python console during the focused D4 unit run. The display selects test and summary lines from the running process. The original output is in evidence/unit.log.

## How to read the evidence

The number following test_ links each new method to the five-column catalogue. For example, TC-017 verifies that a sensitive record never reaches the configured description or image callbacks. A successful assertion checks the call history as well as the returned data.

@log unit

@caption Log 1. Summary extracted from the archived run. Coverage of the isolated suite appears in Table 7.

> All post-fix runs identify the tested Git commit and the digest of connection.py. The baseline and defect logs identify the parent revision. Section 5.3 compares the two results.

---

# 5.1 Automated test logs

## HTTP and database execution

@shot api

@caption Figure 2. Python console showing selected methods and the result of all 39 focused HTTP and SQL cases. The unabridged output is in evidence/api.log.

@log api

## Independent regression

@log regression

@caption Logs 2 and 3. The last run repeated discovery on a newly migrated database after load testing.

Dependency checks and bytecode compilation exited successfully. The repository defines no dedicated lint, type-check, frontend build or packaging command. Compilation checks syntax and importable bytecode generation only.

---

# 5.2 Performance graphs

## Response Time vs. Concurrent Users

@graph 1

@caption Figure 3. Mean and P95 latency from Locust request events. The x-axis uses the measured user levels. The lines join observations from separate plateaus.

## Throughput vs. Concurrent Users

@graph 2

@caption Figure 4. All timed requests succeeded. The throughput calculation divides completions by 30 seconds.

From 25 to 50 users, throughput rose only 5.1% while P95 more than doubled. All 477 responses at 50 users took over two seconds. The six consecutive five-second intervals delivered 13.2 to 17.2 RPS, below the 25 RPS target throughout. This sustained slowdown explains the failed level. Separate transaction, connection and application timings would help identify its cause.

> Both processes shared one Windows host. The database used memory-backed storage and the application role retained its 30-connection limit. These short, single-run samples exclude live inference and browser rendering. D2 NFR-01 remains unverified end to end.

---

# 5.3 Defect report

## BUG-001   Incorrect status for an invalid credential

@table 118,389
Field | Finding
Severity and status | Low. Fixed in the tested commit and covered by TC-090. Access was denied in both versions.
Component | backend/database/connection.py, _subject. FastAPI maps the exception in backend/main.py.
Affected request | POST /reports/drafts with a valid loss and UUID request key.
Reproduction | Start the isolated API suite. TC-090 submits a synthetic bearer value one character longer than the 16,384-character limit.
Expected | HTTP 401 with a Bearer challenge, consistent with the invalid-credentials response in docs/api.md.
Observed | The original guard raised PermissionError, which the HTTP layer translates to 403 for denied actions. The test failed with 403 instead of 401.
Resolution | The guard now raises InvalidTokenError for an absent or overlong credential. The existing handler issues the challenge. Missing audience configuration and permission checks retain their separate behavior.
Verification | The same test checked status and challenge in the rerun. The focused suite, coverage run and independent regression passed with the documented skips.
@end

@caption Table 8. Confirmed response-contract defect on the integrated main revision 23f5f69.

@defect

@caption Log 4. The original assertion and its unchanged post-fix rerun. Full output is in evidence/defect.log and evidence/api.log.

## PERF-001   Open performance finding

Medium priority. At 50 users P95 reached 3,276.87 ms and throughput was 15.90 RPS. Both local limits were missed. All responses were valid. The load driver recorded exit 2 after the four measurements. The measurements cannot identify the bottleneck. Profile connection setup and transaction time before tuning.

---

# 6. Adapting for different project types

## A browser application with asynchronous processing

For this project, component tests cover deterministic transformations and failure boundaries. HTTP tests verify role checks, closed request models, error mapping and persistence. Database cases cover the underlying SQL functions and row permissions. Worker tests separate lease handling from external inference. The load driver measures a user-facing write operation.

Browser acceptance will require desktop and mobile layouts, real session changes, private photo access, assisted review and verified return. A separate trial must observe at least four of five users completing a report without help. Native device and game-engine metrics do not apply to the standalone web release.

## 7. Required deliverables checklist

@table 161,89,257
Deliverable | Status | Evidence or remaining work
Project-wide strategy | Complete | Sections 1 to 3, inventory and thresholds
Case table and traceability | Complete | 110 cases with a separate execution register
Unit implementation | Complete | Six components, 20 new methods and six listings
Five key API endpoints | Complete | Nine business operations with test output plus separate OpenAPI checks
Critical flow and charts | Complete | Four Locust levels and two charts. PERF-001 remains open.
Results and defect report | Complete | Summary, measured coverage, screenshots, BUG-001 and PERF-001
Test source in repository | Complete | Section 9 links directly to the tested source revision on GitHub.
One named PDF | Complete | LostOnCampus_D4_TPI.pdf for Team 9
@end

@caption Table 9. Assignment deliverables and supporting evidence.

> Academic disclosure. Generative AI assisted with test design, implementation, execution and report preparation. The recorded measurements come from actual runs. Synthetic fixtures and substituted dependencies are identified throughout.

---

# 8. Tools used

## Execution environment

@table 137,129,241
Tool | Version | Role in this assessment
Windows 10 Home | 10.0.19045, x64 | Host with Intel Core i7-7700HQ and eight logical processors
Docker Engine / Compose | 29.10.1 / 5.8.1 | Local Linux engine on WSL 2 with eight CPUs and about 7.7 GiB available to the engine
CPython / unittest | 3.14.11 | Application, fixtures, isolated async tests and regression discovery
FastAPI / Starlette | 0.168.0 / 1.10.0 | HTTP routes, middleware and TestClient
Pydantic / LangGraph | 2.14.4 / 1.3.3 | Form contracts and asynchronous report processing
PyJWT / cryptography | 2.15.1 / 51.0.1 | Local RSA signing and application token checks
PostgreSQL / pgvector | 18.7 / 1.0.0 | Migrations, role isolation, approvals, vector search and audit
Psycopg / pgvector client | 3.3.10 / 0.5.1 | Synchronous and asynchronous database access
OpenAI Python SDK | 3.68.0 | Provider adapter contract tests with doubles
Coverage.py | 7.18.0 | Statement counts and JSON export
Locust / Uvicorn | 2.48.0 / 0.56.0 | Virtual users and local HTTP service
Git | 2.56.1.windows.2 | Branch and merge ancestry verification
ReportLab / pypdf | 4.4.10 / 6.21.4 | PDF generation, embedded references and link checks
PDFium binding / Poppler | 5.13.0 / 26.11.0 | Graph export and visual proofing
@end

@caption Table 10. Installed versions used for execution and reporting.

The database image was pinned by the digest in compose.yaml. The run used CPython’s selector event loop on Windows as described in tests/test_matching.py. Locust ran in a separate virtual environment to keep its runtime changes outside the application process.

## Configuration and isolation

The test launcher supplies POSTGRES_DB, DB_HOST and DB_PORT for each run and generates separate temporary database credentials and a context signing key. The tests set AUTH0_ISSUER and AUTH0_AUDIENCE in memory. The launcher excludes local provider keys and disables live extraction and tracing.

The runner mounts the repository’s migrations and pg_hba.conf read-only. Each database uses temporary memory-backed storage. Each database-backed run records its Compose teardown in the phase log.

---

# 9. Submission information

## Repository and tested revision

@repo https://github.com/AbdullahSaifZaki/Lost_on_campus-

@revision 64d837af8d5cd339288303829ce02b5827c8a4c6

The source commit includes the tests and BUG-001 correction on top of main revision 23f5f69. Subsequent report and evidence updates are documentation only. The links below select the tested source.

@sources

## Reproduction

Run from the repository root in PowerShell with Docker Desktop in Linux mode. Each database run creates a fresh Compose project, applies migrations 001 through 007, then releases its own resources. No provider credentials or .env file are required.

@commands

## Source and evidence map

@table 161,346
Location | Contents
tests/test_tpi_unit.py | TC-001 to TC-020
tests/test_tpi_api.py | TC-021 to TC-040 and TC-087 to TC-105
tests/test_tracking.py | Dashboard, role, matching, correction and private storage tests
tests/d4/ | Runner, offline identities, local service and Locust workload
docs/d4/ | Manuscript, cases, register, inventory, matrix and PDF tools
docs/d4/evidence/ | Logs, screenshots, coverage JSON, Locust samples and charts
@end

@caption Table 11. Paths relative to the repository root. See docs/d4/README.md for baseline and PDF reproduction.
