"""Run all tests in a disposable, private native PostgreSQL cluster on macOS/Linux."""

import argparse
import os
import secrets
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def run_suite(directory: str, *, browser: bool = False, d4_browser: bool = False) -> None:
    # No TCP listener. The new, owner-only directory is also the socket directory.
    data = Path(directory) / "data"
    env = {
        "PATH": os.environ["PATH"],
        "HOME": os.environ["HOME"],
        "PGHOST": directory,
        "PGUSER": "postgres",
        "PGPASSWORD": secrets.token_hex(32),
        "PGPORT": "5432",
        "PGDATABASE": "campus",
        "POSTGRES_DB": "campus",
        "DB_HOST": directory,
        "DB_PORT": "5432",
        "APP_DB_PASSWORD": secrets.token_hex(32),
        "WORKER_DB_PASSWORD": secrets.token_hex(32),
        "CONTEXT_KEY": secrets.token_hex(32),
        "LOC_TEST_SOCKET": directory,
        "LOC_DATABASE_TEST": "1",
    }

    def run(*command: str, stdin: str | None = None) -> None:
        subprocess.run(command, env=env, cwd=ROOT, input=stdin, text=True, check=True)

    run(
        "initdb",
        "-D",
        str(data),
        "-U",
        "postgres",
        "--locale=C",
        "--encoding=UTF8",
        "-A",
        "scram-sha-256",
        "--pwfile=/dev/stdin",
        stdin=env["PGPASSWORD"] + "\n",
    )
    ctl = ("pg_ctl", "-D", str(data), "-w")
    run(
        *ctl,
        "-l",
        str(Path(directory) / "postgres.log"),
        "-o",
        f"-h '' -k {directory} -c log_parameter_max_length_on_error=0",
        "start",
    )
    try:
        run("createdb", "-h", directory, "campus")
        run(
            "psql",
            "-Xq",
            "-v",
            "ON_ERROR_STOP=1",
            "-f",
            "backend/database/migrations/install.psql",
        )
        run(
            "psql",
            "-XAt",
            "-c",
            "show server_version; select extversion from pg_extension where extname='vector';",
        )
        if browser or d4_browser:
            module = "tests.d4.browser" if d4_browser else "tests.browser"
            run(sys.executable, "-m", "unittest", module, "-v")
        else:
            run(sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v")
    finally:
        run(*ctl, "-m", "fast", "stop")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--d4-browser", action="store_true", help="run the dashboard suite plus TC-122 and TC-123"
    )
    modes.add_argument(
        "--browser", action="store_true", help="run the Chromium dashboard suite"
    )
    args = parser.parse_args()
    # Keep the Unix socket path short even on macOS.
    with TemporaryDirectory(prefix="campus-test-", dir="/tmp") as temporary:
        run_suite(temporary, browser=args.browser, d4_browser=args.d4_browser)
