# Lost on Campus | Feature inventory and verification scope

Reviewed 15 December 2026. Source baseline 23f5f694022dfe8f4546c5b7250eafbd59f68fe2 (PR #7 integrated). All paths below are relative to backend/ unless stated. Test names abbreviate tests/test_<name>.py. F refers to the D3 figure. Coverage here means scenarios observed in source, independent of measured execution.

| Feature | Source | Status and testability | Existing tests | D4 scenarios and remaining dependencies | D2 and D3 |
| --- | --- | --- | --- | --- | --- |
| Account session | auth.py, database/connection.py | Partial. Bearer and JWT checks are runnable | database, reports | Signed claim boundaries, Auth0 login and logout UI | FR-01, US-01..03, F4 |
| Roles and scope | database/migrations/002_security.sql | Active. Signed contexts and RLS are runnable | database, matching | Inactive account, alert isolation | FR-01, NFR-02, section 4.2 |
| Intake and retry | main.py, database/reports.py, migrations 001, 005 | Active. Two kinds share a POST | reports | Concurrent first submission, changed key data | FR-02/03/06, F7/11 |
| HTTP contract | main.py, schemas.py | Active. 22 protected operations and public schema in main.py and dashboard.py | reports, validator, tracking | Method and schema drift, safe errors and headers | FR-05/06, F7 |
| Forms and dates | schemas.py, database/reports.py | Active. Closed models and JSONB | validator, reports | Length and version edges, offset conversion | FR-02/03/05, section 4.3 |
| Photographs | services/photos.py, dashboard.py, dashboard_schemas.py | Upload, metadata, retrieval and classification implemented. SDK replaced in tests | tracking, reports, extractor | Sensitive access and clearance covered offline. Hosted store and preview unverified | US-05/09/19, F11 |
| AI extraction | workflow/extractor.py | Opt-in. SDK boundary testable offline | extractor, workflow_wiring | Live quality and latency require approved access | FR-04/06, F6/10 |
| Vocabulary | workflow/normalizer.py | Active. Provisional draft-1 | normalizer | Final vocabulary sign-off | FR-04/05, F6 |
| Field checks | workflow/validator.py | Active. Both report kinds | validator | UI correction feedback | FR-05, F7 |
| Workflow | config.py, workflow/{components,graph,state}.py | Active. Async retries and manual path | graph, extractor | Corrupt flag provenance and retry recovery | FR-04/06, F6 |
| Review | workflow/review.py, services/reports.py | Active. Edit version and intentional clears | graph, reports | Explicit projection and post-approval retry | FR-05/06, F7 |
| Approval | database/reports.py, migrations 002..005 | Active. Receipt, job and audit commit together | database, reports | Complete route denial matrix and stale save | FR-05/06, F10/11 |
| Approved edits | database/reports.py, migrations/007_dashboard.sql | HTTP correction, copy and revision locking | tracking, tpi_api | Test owner and officer edits, check returned locks. UI unavailable | US-07/11, F2/15 |
| Embedding privacy | services/embeddings.py, services/reports.py | Filtering before enqueueing | embeddings, reports | Adapter length edges, real provider evaluation | FR-07, section 4.2 |
| Queue worker | database/embedding_worker.py, migrations 001/002/006 | Active. Claim and finish runnable | matching, embeddings, database | Deployment scheduling, live provider | FR-07, F6/10 |
| Ranking | services/matching.py, 002_security.sql | HTTP, SQL and Python | matching, tracking, tpi_api | Real recall set and officer assignment API | FR-07, US-13, F8 |
| Match decisions | 002_security.sql, 003_triggers.sql | Decision, list and details APIs. Assigned synthetic pair | database, matching, tracking, tpi_api | Invalid location rollback and decision UI | FR-08, section 4.4 |
| Tracking and alerts | 001_schema.sql, 002_security.sql | HTTP detail, history, confirmation and read state | database, tracking, tpi_api | Cross-account read and status dashboards | FR-09, F3/14 |
| Custody and handover | 002_security.sql, 003_triggers.sql | HTTP custody and return, physical handover is external | database, tracking, tpi_api | Incomplete handover, duplicate pickup, UI | FR-08/10, F9/13 |
| Activity | 004_audit.sql | Triggers and activity API | database, tracking, tpi_api | Verify paired handover events and resource IDs | FR-10, F5/13 |
| Dashboard data | dashboard.py, database/dashboard.py, migrations/007_dashboard.sql | Role, vocabulary, list, search, filters and detail endpoints | tracking, tpi_api | No interactive dashboard or hosted login | FR-01/09, F2/3 |
| Manual retry | dashboard.py, migrations/007_dashboard.sql | Assigned officer can requeue eligible failures | tracking | No deployed worker timing evidence | FR-07, F6/10 |
| Dashboards and hosting | Backend only | Planned. Browser work blocked | None | Desktop/mobile, usability, Vercel and end-to-end trials | NFR-01/03/04/06, F1 |
| Review latency | main.py, services/reports.py | API load runnable with local substitutes | None | Real demo and browser remain unmeasured | NFR-01, F7 |
| Structure and reviews | root docs/component_contracts.md, tests/ | Partial. Module and PR history visible | workflow_wiring | UI separation, documented peer acceptance | NFR-05, F1 |

The graph stops at review. The report service validates before a signed SQL approval. One queue entry feeds the separate worker. Ranking depends on current compatible vectors and assignment. Confirmation updates both records and emits one alert. The officer verifies ownership and physical handover before recording a return. No public registration, user profile management, deletion, email delivery or university identity integration is specified for this release. D2 US-20 is deferred.


## API scope

The OpenAPI operation set includes 21 distinct paths. The methods on /matches share one path. Every operation below is challenged without a token in TC-104 and in the existing Routes test. The response codes are in evidence/routes.json. The table describes additional behavior covered in the combined run. The nine selected operations are marked with an asterisk.

| Operation or group | Functional evidence |
| --- | --- |
| POST /reports/drafts * | TC-021 to TC-026, TC-089 to TC-090 |
| POST draft review *, PUT draft *, POST draft approve * | TC-025, TC-027 to TC-035 |
| GET /reports/{report_id} * | TC-091 to TC-092, TC-095, TC-103, TC-105 |
| GET /reports/{report_id}/candidates * | TC-093 to TC-094, TC-096, TC-110 |
| POST /matches * | TC-095 to TC-098 |
| GET /notifications * | TC-099 to TC-100 |
| PUT /matches/{match_id}/return * | TC-101 to TC-103, TC-110 |
| GET /me, GET /reports/options, GET /reports | TC-106 |
| POST report drafts for correction, POST revision embedding retry | TC-069, TC-105, TC-107 to TC-108 |
| POST /photos, GET revision photo, PUT draft classification | TC-109 with simulated SDK responses |
| PUT report custody, GET report activity | TC-103, TC-110 |
| GET /matches, GET /matches/{match_id} | TC-101 to TC-102, TC-110 |
| PUT /notifications/{notification_id}/read | TC-100 |

OpenAPI schema retrieval and method rejection are separate TC-036 and TC-037 contracts. They do not count towards the nine business operations. No test assumes assignment, real identity login or physical transfer can be completed using these routes alone.
