# PERF-001 · Draft submission under 50 concurrent users

**Open, medium priority.** The measured application is [64d837a](https://github.com/AbdullahSaifZaki/Lost_on_campus-/commit/64d837af8d5cd339288303829ce02b5827c8a4c6). Locust sent repeated POST requests to /reports/drafts. The service and clients shared one host. See [criteria](thresholds.md), [workload](../../tests/d4/locustfile.py), [log](evidence/load.log) and [all results](evidence/load.json).

| Users | Valid / timed | Mean ms | P95 ms | RPS | RPS floor | Result |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 40 / 40 | 256.66 | 350.79 | 1.33 | 0.5 | Pass |
| 10 | 273 / 273 | 589.01 | 833.39 | 9.10 | 5 | Pass |
| 25 | 454 / 454 | 1,137.71 | 1,527.97 | 15.13 | 12.5 | Pass |
| 50 | 477 / 477 | 2,670.68 | 3,276.87 | 15.90 | 25 | Fail |

All 1,244 timed responses returned HTTP 200 with valid drafts. The slowest completed in 3,555.05 ms. The local 20-second review proxy passed at every level. Live AI inference, internet transport and screen rendering were excluded. The measurement cannot establish D2 NFR-01 in a browser.

## Investigation

The 50-user plateau missed two predeclared local targets. The P95 ceiling is 2,000 ms and the throughput floor is 0.5 completions per user per second. The load command returned exit 2 after saving all four levels. The database contained 1,476 drafts when the driver finished, including traffic outside the timed windows. The phase log records successful cleanup.

Every measured 50-user request exceeded two seconds. Every measured 25-user request finished below two seconds. Splitting the [50-user samples](evidence/locust-50.csv) by completion time gives the following non-overlapping intervals.

| Interval in seconds | Completions | RPS | Mean ms | P95 ms |
| --- | --- | --- | --- | --- |
| [0, 5) | 78 | 15.6 | 2,747.07 | 3,024.51 |
| [5, 10) | 66 | 13.2 | 3,142.17 | 3,460.28 |
| [10, 15) | 86 | 17.2 | 2,675.46 | 3,005.33 |
| [15, 20) | 77 | 15.4 | 2,515.39 | 2,647.75 |
| [20, 25) | 86 | 17.2 | 2,489.05 | 2,639.16 |
| [25, 30) | 84 | 16.8 | 2,552.68 | 2,768.84 |

Doubling the client population from 25 to 50 increased throughput by about 5.1%. The slowdown persisted across the full window. Each submission uses multiple transactions. The role retains its 30-connection limit. There were no recorded connection errors, and the raw client data cannot identify a bottleneck. Profile application scheduling, connection establishment, database waits and transaction durations separately. Repeat the same workload with an independent load host before drawing capacity conclusions. No threshold was changed after measurement.
