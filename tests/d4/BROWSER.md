# D4 browser verification

The suite runs the twelve dashboard regressions and two journeys reconstructed
from the D4 report. TC-122 checks local validation, a saved but incomplete draft
and the server's approval decision. TC-123 follows a lost and found pair through
ranking, notification and collection. It assigns one officer to both records.
It does not exercise reassignment across shifts.

Use the repository root, Python 3.14 and an activated virtual environment.

```sh
python -m pip install -r tests/d4/requirements.txt playwright==1.62.0
python -m playwright install chromium
```

Choose one of the following runners. Both create a disposable database, use
synthetic identities and offline suggestions, and remove the database on exit.
TC-123 processes two real queue jobs with the demo word-vector function.

## Native PostgreSQL on macOS or Linux

Install PostgreSQL with pgvector and put its command-line programs on PATH.

```sh
python tests/run_integration.py --d4-browser
```

## Docker Desktop with Linux containers

Use a new output directory for each run. The runner saves browser.log there.

```sh
python tests/d4/run.py browser --out d4-browser-results
```

A successful run reports 14 tests with no skips. The original Windows test
source was unavailable. The reconstruction was verified with the native runner.
