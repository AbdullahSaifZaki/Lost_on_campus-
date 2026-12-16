# Lost on Campus · D4 verification

Team 9 · Yıldız Technical University · 15 December 2026

The tested source is [64d837af8d5cd339288303829ce02b5827c8a4c6](https://github.com/AbdullahSaifZaki/Lost_on_campus-/commit/64d837af8d5cd339288303829ce02b5827c8a4c6) on `test/d4-test-plan-implementation`. Its parent is the PR #7 merge `23f5f694022dfe8f4546c5b7250eafbd59f68fe2`. Later documentation changes preserve the code under test. Use the branch for the report sources and evidence.

## Evidence guide

- [Report manuscript](report.md), [case catalogue](cases.md), [execution register](execution.md), [requirements](traceability.md), [feature inventory](inventory.md), [predefined thresholds](thresholds.md) and [environment review](environment.md).
- [Unit tests](../../tests/test_tpi_unit.py), [HTTP and SQL workflows](../../tests/test_tpi_api.py), [tracking regression](../../tests/test_tracking.py), [runner](../../tests/d4/run.py) and [Locust workload](../../tests/d4/locustfile.py).
- The archived [regression](evidence/regression.log) includes every test method once. Focused, baseline and coverage runs rerun methods. The 110-case register maps requirements to selected methods and deferred trials. Several cases share a method.
- [Baseline](evidence/baseline.log) and [defect reproduction](evidence/defect.log) use the parent application. TC-090 deliberately fails on that revision. [API results](evidence/api.log) verify its correction. The [authentication inventory](evidence/routes.json) records each anonymous response. The schema is separate from the nine business operations.
- [Unit coverage](evidence/unit.json) and [combined coverage](evidence/coverage.json) both use the backend package as denominator. Code reached at import time counts. Neither measure covers SQL statements or browser behavior.
- [Locust results](evidence/load.json) and four `locust-*.csv` files contain steady-window completions. Times use milliseconds. Only the measured plateau enters percentiles and throughput. The separate database row count includes ramp, settling and drain. [Latency](evidence/response-time.png) and [throughput](evidence/throughput.png) are exports of the event data.

## Run the suites

Use a fresh checkout with CPython 3.14, Git, Docker Desktop in Linux mode and Compose v2 or later. Run from the repository root in PowerShell. Use the pinned image in compose.yaml. The test runner creates separate projects on random loopback ports with memory-backed database storage. Do not supply cloud or database credentials. The child process runs without host database settings or provider keys. It checks the initial schema and application database before discovery.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python -m pip install -r tests/d4/requirements.txt
py -3.14 -m venv .venv/load
.\.venv\load\Scripts\python -m pip install -r tests/d4/requirements-load.txt
.\.venv\load\Scripts\python -m pip check
$out = Join-Path $env:TEMP ("campus-" + [guid]::NewGuid())
foreach ($mode in 'unit','api','coverage','load','regression','checks') {
    .\.venv\Scripts\python tests/d4/run.py $mode --out $out
    if ($LASTEXITCODE) { Write-Warning "See $out for $mode" }
}
```

Log creation is exclusive. Use a fresh output directory when repeating a phase. The default Git branch label in a detached checkout may be empty. The commit hash in each run header identifies the revision. For this report, the application and test paths were clean on the source commit. Later reruns will have different timings.

The unit suite runs offline. The API and database-backed discovery modes exercise PostgreSQL and pgvector through migrations 001–007. D4 signs credentials in memory and replaces remote key lookup. The HTTP tests use fixed extraction output, permitted synthetic descriptions, production normalization and validation, real database authorization and actual transactions. Administrative SQL provides officer assignment and matching vectors. Existing tracking cases substitute the token subject and Blob SDK. The worker suite uses synthetic provider vectors. No hosted system is required. The only skips in the full run are one opt-in live model check and five provisional vocabulary checks disabled when the real normalizer is present.

Locust runs in a separate environment against a loopback Uvicorn server with a fixed extractor. Run it without simultaneous load tests. The four proposed gates are evaluated independently at each level. An exit of 2 with a completed load summary means that a gate failed. The archived 50-user level missed the 2 s P95 ceiling and 25 RPS floor. See [PERF-001](performance.md). All 1,244 timed submissions produced valid reviews.

## Reproduce the parent and BUG-001

From the D4 checkout, make a separate clone in a new temporary directory. Copy only the test launcher, the updated test database project selector and, after the baseline, the defect case module. Leave the parent backend untouched.

```powershell
$base = Join-Path $env:TEMP ("campus-base-" + [guid]::NewGuid())
$out = Join-Path $env:TEMP ("campus-comparison-" + [guid]::NewGuid())
git clone --no-hardlinks --no-checkout . $base
git -C $base checkout --detach 23f5f694022dfe8f4546c5b7250eafbd59f68fe2
Copy-Item tests/d4 "$base/tests/" -Recurse
Copy-Item tests/test_database.py "$base/tests/"
.\.venv\Scripts\python "$base/tests/d4/run.py" baseline --out $out
Copy-Item tests/test_tpi_api.py "$base/tests/"
.\.venv\Scripts\python "$base/tests/d4/run.py" defect --out $out
```

The final command should report `403 != 401` on the parent. The unchanged TC-090 must pass in the D4 API run. Invalid credentials produce a Bearer challenge. Missing audience configuration and insufficient permissions retain their separate behavior.

## Validate the archive and rebuild the report

Use a separate Python 3.12 environment on Windows with Calibri, Georgia and Consolas. Run with the original D2 and D3 files. The generator embeds the two supplied PDFs and links to them from the introduction. The submission copy stays outside the public repository because those documents contain team information. Some viewers require opening the embedded files through the Attachments panel.

```powershell
py -3.12 -m venv .venv/report
$py = ".\.venv\report\Scripts\python.exe"
& $py -m pip install -r docs/d4/requirements.txt
& $py docs/d4/evidence.py
& $py docs/d4/build_report.py --d2 "Lost On Campus_SRS_D2.pdf" --d3 "LostOnCampus_D3_SDD.pdf"
& $py docs/d4/check_report.py
```

The editable manuscript uses page separators and directives for measured tables, source listings, screenshots, charts and links. The build reproduces the issued report from the archived evidence. The checker expects those exact results. The generator writes `output/pdf/LostOnCampus_D4_TPI.pdf` and exports the charts. The unit and API images are genuine console captures of selected live output lines. Full unfiltered test names and outcomes are in the corresponding logs. Inspect all rendered pages when preparing a new edition. Each team member should upload the same issued PDF.
