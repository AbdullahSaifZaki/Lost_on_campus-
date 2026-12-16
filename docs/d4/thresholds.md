# Pre-execution criteria

Use Locust locally against one Uvicorn process and a clean, migrated PostgreSQL instance. Submit a new synthetic lost draft per request with a distinct request key. Require an HTTP 200 editable review with a saved ID, valid normalized suggestions and no processing error. Use one synthetic user identity per virtual user, signed locally, a fixed extraction result, real normalization, validation and database writes. No external traffic or approval.

Measure 1, 10, 25 and 50 virtual users in ascending order. Ramp at 5 users/s up to each level. Record a 30-second steady interval per level, with 0.5 s between requests per user. Exclude ramp-up completions and report the measured window. Treat HTTP, transport and response-contract failures as errors. Retain raw response times, including errors. Report arithmetic mean, median, nearest-rank P90/P95/P99, range, completions per second and error percentage.

D2 NFR-01 requires at least 90% of AI-assisted submissions to reach the review screen within 20 s. Use successful reviews within 20 s divided by all completions as a local proxy only. Additional proposed gates per level are P95 below 2000 ms, errors below 1%, and at least 0.5 completed requests per second per virtual user. A level must meet all four gates. A DB role limit of 30 simultaneous connections makes the 50-user step a stress condition. Do not change it. Report breaches separately from test harness errors.

The proposed unit target is at least 80% statement coverage per selected module. Report coverage for the isolated D4 unit suite and the whole regression suite separately. A functional pass requires no unexpected failures. Existing gated cases retain their original skip conditions.
