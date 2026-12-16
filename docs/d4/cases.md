# Project-wide test cases

The cases use synthetic accounts and records. The E2E scenarios define the ten D1 SC1 journeys for D2 NFR-04. They require a complete browser application. See the separate execution register for outcomes.

| ID | Feature | Scenario | Steps | Expected Result |
| --- | --- | --- | --- | --- |
| TC-001 | Identity | Valid application subject | Sign a current RS256 token and resolve the test key. | Return the exact account subject. |
| TC-002 | Identity | Wrong audience or expired token | Sign each invalid claim set with the trusted test key. | Reject before opening a database transaction. |
| TC-003 | Identity | Subject limits | Resolve 255 and 256 characters, whitespace and embedded NUL. | Accept only the 255-character subject. |
| TC-004 | Identity | Key lookup failure | Make the local signing-key lookup unavailable. | Propagate the provider error without resolving an actor. |
| TC-005 | Form | Timestamp offsets | Parse equivalent UTC and +03:00 times, then omit the zone. | Match the same instant and reject the naive timestamp. |
| TC-006 | Form | Reviewed version bounds | Validate complete forms at 1 and 2147483647, then zero, overflow and true. | Accept only the two in-range integers. |
| TC-007 | Photo | Metadata limits | Validate JPEG at 1 byte and 10 MiB, then empty, larger and GIF. | Only supported sizes and types pass. |
| TC-008 | Form | Incomplete replacement | Omit a nullable field from a complete review, then restore null. | Reject omission and preserve the explicit null. |
| TC-009 | Review | Human choices | Offer normalized alternatives to a saved brand and cleared color. | Keep both choices, fill the missing feature and preserve the source. |
| TC-010 | Review | No usable suggestions | Project successful extraction with no normalization result. | Show manual recovery and no unsaved change. |
| TC-011 | Review | Refused extraction | Project refusal with blocking validation issues. | Keep issues, show retry and prevent approval. |
| TC-012 | Workflow | Retry recovers | Return a provider failure then valid extraction under a two-attempt budget. | Recover on call two with the configured token budget. |
| TC-013 | Workflow | Incorrect flag provenance | Return a flag whose original value differs from the extraction. | Discard the untrustworthy normalization result. |
| TC-014 | Workflow | Validator exception | Raise a local exception containing a synthetic marker. | Return a safe blocking issue with no marker. |
| TC-015 | Privacy | Permitted text boundary | Supply a trusted formatter returning exactly 8000 characters. | Return the approved text intact. |
| TC-016 | Privacy | Invalid filtered output | Return oversized, empty, NUL or non-text data, then raise an error. | Block approval with an adapter error. |
| TC-017 | Privacy | Restricted evidence | Offer a sensitive snapshot to configured image and text adapters. | Withhold both inputs without invoking adapters. |
| TC-018 | HTTP errors | Validation issue cap | Map 35 invalid fields containing synthetic private markers. | Return 422 and at most 32 safe issues. |
| TC-019 | HTTP errors | Dependency outage | Map timeout and database failures with a private marker. | Return generic 503 with no internal details. |
| TC-020 | HTTP errors | Credential challenge | Map an invalid signature and an unavailable signing key. | Return 401 and a Bearer challenge. |
| TC-021 | Create | Valid lost report | Post a synthetic loss without a photo, then inspect saved state. | 200 review, normalized suggestions and AWAITING_APPROVAL. |
| TC-022 | Create | Concurrent retry | Send two identical POSTs together with one key, then change the body. | Share one draft and return 409 for the changed body. |
| TC-023 | Create | Required input | Omit the request key or kind, then use an overlong description. | 422 with safe issues and no new report. |
| TC-024 | Create | Role and custody | Request FOUND as a student or omit custody as an officer. | 403 for the student and 422 for missing custody. |
| TC-025 | Access | Anonymous operations | Call create, review, save and approve without credentials. | Each returns 401 and leaves the saved draft intact. |
| TC-026 | Access | Invalid identity | Use expired, wrong-audience and inactive synthetic accounts. | 401 for invalid claims and 403 for inactive access. |
| TC-027 | Review | Retry a saved draft | Call review on an open loss, then check the stored version. | 200 with the same IDs, suggestions and version. |
| TC-028 | Access | Hidden records | Try review, save and approve as a second student or with absent IDs. | 404 for each request without revealing details. |
| TC-029 | Save | Manual correction | PUT a new location and explicit null color, then reopen. | 200, version advances once and both choices persist. |
| TC-030 | Save | Stale writer | Submit two different edits against the same original version. | First succeeds, second gets 409 and first edit remains. |
| TC-031 | Save | Incomplete form | Drop a nullable key, then use version zero. | 422 and original version retained. |
| TC-032 | Approve | Unreviewed suggestion | Approve unsaved suggestions, then save and approve twice. | 409 before save, then one PENDING receipt and one job. |
| TC-033 | Approve | Missing finder | Submit a found draft without finder and attempt approval. | 422 finder issue. Draft remains unapproved without a job. |
| TC-034 | Approve | Officer intake | Review, save and approve a complete found report as security. | 200 HELD_BY_SECURITY with one approval event and job. |
| TC-035 | Review | Closed draft | Reopen and PUT after approval of the same revision. | Both return 409. Approved status persists. |
| TC-036 | Contract | Schema discovery | GET the published schema and check operation IDs, input, auth and outputs. | 200 JSON describing the four secured report operations. |
| TC-037 | Contract | Unsupported method | POST to the schema resource and check allowed methods. | 405 with GET advertised. |
| TC-038 | Decision | Location and confirmation | Rank a seeded pair, try blank location, confirm once and retry. | Reject blank and duplicate, commit a single pair and alert. |
| TC-039 | Alert | Recipient isolation | Read the alert as stranger and owner. Mark it read as the owner. | Only the owner sees the location and retained read state. |
| TC-040 | Collection | Incomplete and repeated pickup | Try both incomplete outcomes, then complete and repeat the handover. | Block incomplete or repeat attempts, return both items and log both events. |
| TC-041 | Extractor | Structured text | Run the headphones fixture through a stubbed SDK response. | Return the four attributes and no image suggestion. |
| TC-042 | Extractor | Photo only | Submit cleared image bytes with no text to the SDK double. | Include only permitted image evidence. |
| TC-043 | Extractor | Timeout recovery | Simulate repeated timeouts through the graph. | Allow manual entry after bounded retries. |
| TC-044 | Normalizer | Unknown values | Normalize the unknown fixture and inspect flags. | Return null for both unknowns with original labels. |
| TC-045 | Normalizer | Stable aliases | Normalize the handoff fixture twice. | Keep canonical values unchanged on the second run. |
| TC-046 | Validator | Multiple corrections | Validate a found draft with six independent problems. | Return all six issues in one response. |
| TC-047 | Validator | Vocabulary missing | Remove vocabulary in a controlled approval test. | 503 prevents approval. |
| TC-048 | Graph | Parallel drafts | Invoke the graph concurrently with different saved drafts. | Keep each output associated with its own input. |
| TC-049 | Graph | Circuit recovery | Exhaust the provider failure threshold and advance past cooldown. | Suppress calls until recovery is permitted. |
| TC-050 | Media | Classification changes | Exercise private photo access before clearance and after sensitive edits. | Read only cleared content and preserve restrictions. |
| TC-051 | Storage | Queue insert failure | Induce job insertion failure during approval, then retry. | Roll back partial writes and allow a clean retry. |
| TC-052 | Embedding | Private numbers | Format synthetic contact and card values with Unicode separators. | Exclude private identifiers across all fields. |
| TC-053 | Embedding | Invalid vectors | Supply malformed dimensions and invalid numeric values. | Reject before persistence. |
| TC-054 | Worker | Expired lease | Reclaim an expired job and deliver the old result late. | Do not replace the new worker result. |
| TC-055 | Worker | Provider permanence | Return a permanent provider error for a fresh job. | Mark FAILED after one attempt. |
| TC-056 | Matching | Threshold and order | Rank eligible and weak vectors around the configured threshold. | Return eligible current pairs in descending score order. |
| TC-057 | Matching | Result cap | Supply more than 20 equal-score candidates. | Return 20 in stable ID order. |
| TC-058 | Matching | No result | Return no rows from the database cursor. | Return an empty candidate list. |
| TC-059 | Matching | Rejection history | Reject a pair, edit matching input and reassess eligibility. | Suppress unchanged inputs and reconsider relevant changes. |
| TC-060 | Access | Database isolation | Exercise application and worker permissions with signed contexts. | Deny restricted tables and out-of-role operations. |
| TC-061 | Extraction | Live description | With budget approval, run the opt-in headphones example. | Real model returns a usable structured response. |
| TC-062 | Validation | Fallback vocabulary | Run the legacy fixture class only when real vocabulary is absent. | Five alternate checks use the provisional vocabulary. |
| TC-063 | Load | Draft submission | Ramp to 1, 10, 25 and 50 users. Measure 30 seconds per level. | Meet the four predeclared local gates at each level. |
| TC-064 | Login | Pre-created users | Sign in with each role, then try incorrect credentials. | Correct dashboards open. Invalid login shows an error. |
| TC-065 | Logout | Protected navigation | Sign out, revisit a protected page and refresh. | Require a new authenticated session. |
| TC-066 | Photos | Lost and found uploads | Select supported, unsupported and absent files in both forms. | Preview valid uploads, reject unsupported files and allow omission. |
| TC-067 | Photos | Sensitive storage | Upload a restricted card photo, then use both roles to retrieve it. | Only authorized officers can see the private object. |
| TC-068 | Dashboard | Found records | Open empty inventory, register an item and open its detail. | Show empty guidance, then time, location, status and description. |
| TC-069 | Edits | Active and closed items | Edit own loss and assigned item. Retry another account and returned record. | Save permitted changes and lock foreign or returned details. |
| TC-070 | Tracking | Owner history | View a pending report again after confirmation and collection. | Show Found with pickup location, then Returned in history. |
| TC-071 | Ranking | Top-five quality | Evaluate 20 held-out pairs against realistic distractors. | Correct match in top five for at least 16 pairs under D1 SC2. |
| TC-072 | Latency | Demo screen | Time 10 live AI submissions from browser submit to editable review. | At least nine reach review within 20 seconds. |
| TC-073 | Usability | Independent trials | Observe five trial users report a loss or intake with no help. | At least four complete a task without assistance. |
| TC-074 | Compatibility | Browser layouts | Complete both dashboard flows on desktop and mobile browsers. | Forms, errors and actions remain usable without a native app. |
| TC-075 | Structure | Peer review | Review UI, application, AI and storage boundaries with another developer. | Separate concerns, documented decisions and relevant tests. |
| TC-076 | Integration | Future mobile entry | Open from YTÜ Mobil in a future release and compare permissions. | Same restrictions. Current release operates independently. |
| TC-077 | E2E 01 | Lost intake | Use the campus dashboard to report a loss and open review. | Persist one editable draft and show the original details. |
| TC-078 | E2E 02 | Found intake | Record a received item with finder and custody at the officer desk. | Display the saved information for officer review. |
| TC-079 | E2E 03 | Correction | Change a suggestion and clear another on the review screen. | Both manual choices survive a reload. |
| TC-080 | E2E 04 | Approval retry | Submit a reviewed loss twice after a simulated connection drop. | Show one Pending confirmation with one queued job. |
| TC-081 | E2E 05 | Matching | Open suggestions for a loss with two ranked eligible items. | Show ordered pairs only to the assigned officer. |
| TC-082 | E2E 06 | Rejection | Reject the first suggestion and refresh the list. | Hide that pair and preserve custody and pending status. |
| TC-083 | E2E 07 | Notification | Confirm an eligible pair with a collection point and sign in as owner. | Show one alert, Found status and the pickup location. |
| TC-084 | E2E 08 | Empty results | Request suggestions when no eligible item exists. | Show an empty state and leave statuses unchanged. |
| TC-085 | E2E 09 | AI failure | Interrupt extraction, correct the retained draft and submit manually. | Keep the input and register the approved revision. |
| TC-086 | E2E 10 | Verified return | Deny an incomplete pickup, then verify ownership and hand over. | Record one return, update both reports and retain audit history. |
| TC-087 | Decision | Stale suggestions | Change eligibility between listing and confirming a candidate. | Reject the stale decision with no status or alert changes. |
| TC-088 | Custody | Move a held item | Move an assigned item as officer, then repeat as an unassigned account. | Persist only the authorized location and log the change. |
| TC-089 | Intake | Unavailable photo storage | Submit a photo ID with an explicitly disabled storage adapter. | Deny the upload reference and persist no draft. |
| TC-090 | Access | Invalid token length | Send an over-limit bearer credential with a valid draft request. | Return the documented 401 invalid-credential response. |
| TC-091 | Report | Read approval | Approve a saved loss and fetch its detail as owner. | Return 200, the current approved fields and no open draft. |
| TC-092 | Report | Private detail | Repeat a detail read as a stranger, without a token and with an unknown ID. | Hide both invisible and missing rows with 404. Challenge absent proof with 401. |
| TC-093 | Candidates | Ranked pair | List a pending loss as assigned officer with ready vectors. | Include the exact approved pair at score 1 in descending order. |
| TC-094 | Candidates | Access and lifecycle | Request an unknown case, a student view and a confirmed loss. | Deny with 404, 403 and 409 respectively. |
| TC-095 | Matching | Confirm | Confirm the exact pair at a designated desk and reopen both records. | Create one 201 decision. Show Found and Ready for collection. |
| TC-096 | Matching | Reject | Reject without pickup details and request candidates again. | Suppress the pair, retain Pending and send no alert. |
| TC-097 | Matching | Invalid decision | Try a stale revision, user role, extra score and blank location. | Reject with 409, 403 or 422 and leave the loss pending. |
| TC-098 | Matching | Concurrent decision | Confirm the same candidate twice concurrently. | Return one 201 and one 409. Persist one decision and one alert. |
| TC-099 | Alerts | Disclosure | Read the confirmation as owner and another user. | Return only public pickup data for that report to its owner. |
| TC-100 | Alerts | Read state | Attempt a foreign read update, then mark twice as owner. | Return 404 to stranger. Remove from unread only once. |
| TC-101 | Return | Required proof | Omit a handover flag, supply false proof, an integer or blank location. | Return 422. Preserve the open collection. |
| TC-102 | Return | Restricted pickup | Try an unknown match, student pickup and rejected decision. | Return 404, 403 and 409. No return is recorded. |
| TC-103 | Return | Receipt and audit | Complete pickup, replay and change the location. Inspect activity. | One receipt, both returned, one event per step. Conflict gives 409. |
| TC-104 | Access | Route inventory | Request every declared operation with real UUID syntax and no token. | All 22 operations require Bearer and return 401. |
| TC-105 | Report | Revision lock | Try to edit a returned loss and read its retained revision. | Deny correction and preserve the approved revision. |
| TC-106 | Dashboard | Filtering and roles | Resolve roles, options, literal query and invalid paging. | Scope results to caller and reject excessive limits. |
| TC-107 | Edits | Embedding retry | Correct a loss and retry a failed job as assigned officer. | Requeue only an eligible revision and return 202. |
| TC-108 | Custody | Found correction | Correct the assigned found revision and inspect the approved form. | Preserve restricted finder information. |
| TC-109 | Photos | Classification | Use a simulated private store and test sensitive and cleared reads. | Enforce officer assignment, classification and version checks. |
| TC-110 | Collection | Linked history | Compare match details, move custody and collect concurrently. | Restrict comparison and record one completed handover. |
