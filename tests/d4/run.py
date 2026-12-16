"""Run the campus suites without using a developer database or cloud account."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
PROJECT = "loc-d4-" + secrets.token_hex(6)
IMAGE = re.search(r"image: (\S+)", (ROOT / "compose.yaml").read_text())[1]
PY = sys.executable
TEST = [PY, "-m", "tests.d4.suite"]
MODES = {
    "defect": TEST + ["tests.test_tpi_api.CampusAPI.test_090_oversized_credential", "-v"],
    "baseline": TEST + ["discover", "-s", "tests", "-v"],
    "unit": [PY, "-m", "coverage", "run", "--source=backend", "-m",
             "tests.d4.suite", "tests.test_tpi_unit", "-v"],
    "browser": TEST + ["tests.d4.browser", "-v"],
    "api": TEST + ["tests.test_tpi_api", "-v"],
    "coverage": [PY, "-m", "coverage", "run", "--source=backend", "-m",
                 "tests.d4.suite", "discover", "-s", "tests", "-v"],
    "load": [PY, "-m", "tests.d4.load"],
    "regression": TEST + ["discover", "-s", "tests", "-v"],
    "checks": [[PY, "-m", "pip", "check"], [PY, "-m", "compileall", "-q", "backend", "tests"]],
}


def revision(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def sandbox():
    # No dotenv, provider, tracing, database or credential settings from the host.
    keep = ("PATH", "SYSTEMROOT", "USERPROFILE", "HOME", "COMSPEC", "TEMP", "TMP",
            "LOCALAPPDATA", "APPDATA", "PATHEXT", "WINDIR", "PROGRAMDATA", "PROGRAMFILES")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env.update(D4_COMPOSE_PROJECT=PROJECT, PYTHONUTF8="1", PYTHONUNBUFFERED="1", NO_PROXY="*",
               COMPOSE_DISABLE_ENV_FILE="1", DB_HOST="127.0.0.1", POSTGRES_DB="campus",
               POSTGRES_USER="postgres", LANGSMITH_TRACING="false", LOC_LIVE_OPENAI="0")
    for key in ("POSTGRES_PASSWORD", "APP_DB_PASSWORD", "WORKER_DB_PASSWORD", "CONTEXT_KEY"):
        env[key] = secrets.token_hex(32)
    return env


def run(mode, out):
    out.mkdir(parents=True, exist_ok=True)
    env = sandbox()
    env.update(D4_MODE=mode, D4_OUT=str(out), D4_BRANCH=revision("branch", "--show-current"),
               D4_BASE=revision("rev-parse", "HEAD"))
    code = 1
    with (out / f"{mode}.log").open("x", encoding="utf8") as log, tempfile.TemporaryDirectory() as tmp:
        def say(line):
            for path, label in ((ROOT, "<repo>"), (Path.home(), "<home>"), (Path(tmp), "<temp>")):
                line = line.replace(str(path), label).replace(path.as_posix(), label)
            print(line, flush=True)
            print(line, file=log, flush=True)

        def execute(args, *, quiet=False):
            display = subprocess.list2cmdline(["python" if a == PY else a for a in args])
            say("$ " + display)
            lines = []
            with subprocess.Popen(args, cwd=ROOT, env=env, text=True, encoding="utf8",
                                  errors="replace", stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT) as child:
                for line in child.stdout:
                    for key in ("POSTGRES_PASSWORD", "APP_DB_PASSWORD", "WORKER_DB_PASSWORD", "CONTEXT_KEY"):
                        line = line.replace(env[key], "[redacted]")
                    line = re.sub(r"eyJ[\w-]+\.[\w-]+\.[\w-]+", "[redacted]", line)
                    line = line.rstrip()
                    lines.append(line)
                    if not quiet:
                        say(line)
                rc = child.wait()
            say(f"exit {rc}")
            if rc:
                raise subprocess.CalledProcessError(rc, display)
            return "\n".join(lines)

        say(f"Lost on Campus / D4 / {mode}")
        say(f"{env['D4_BRANCH']} @ {env['D4_BASE']}")
        changes = revision("status", "--porcelain", "--", "backend", "tests")
        say("Source changes: " + (changes or "none"))
        say("connection.py SHA256 " + hashlib.sha256(
            (ROOT / "backend/database/connection.py").read_bytes()).hexdigest())
        say(f"{datetime.now(timezone.utc).isoformat()} | Python {sys.version.split()[0]}")
        say(f"python tests/d4/run.py {mode} --out {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}")
        compose = ["docker", "compose", "-p", PROJECT]
        owned = False
        try:
            if mode not in ("unit", "checks"):
                endpoint = execute(["docker", "context", "inspect", "--format",
                                    "{{.Endpoints.docker.Host}}"])
                if not endpoint.startswith(("npipe:////./pipe/", "unix:///")):
                    raise RuntimeError("A local Docker context is required")
                label = "label=com.docker.compose.project=" + PROJECT
                for query in (["ps", "-aq"], ["network", "ls", "-q"], ["volume", "ls", "-q"]):
                    if execute(["docker", *query, "--filter", label]):
                        raise RuntimeError("Existing D4 resources detected. Refusing to reuse them.")
                config = Path(tmp) / "compose.json"
                env["COMPOSE_FILE"] = str(config)
                config.write_text(json.dumps({"services": {"db": {
                    "image": IMAGE,
                    "environment": ["POSTGRES_USER", "POSTGRES_DB", "POSTGRES_PASSWORD",
                                    "POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256 --auth-local=scram-sha-256"],
                    "command": ["postgres", "-c", "hba_file=/etc/loc_hba.conf",
                                "-c", "log_parameter_max_length_on_error=0"],
                    "tmpfs": ["/var/lib/postgresql:size=768m"],
                    "volumes": [f"{ROOT.as_posix()}/backend/database/migrations:/migrations:ro",
                                f"{ROOT.as_posix()}/pg_hba.conf:/etc/loc_hba.conf:ro"],
                    "ports": ["127.0.0.1::5432"],
                    "healthcheck": {"test": ["CMD", "pg_isready", "-h", "127.0.0.1",
                                               "-U", "postgres", "-d", "campus"],
                                    "interval": "1s", "timeout": "3s", "retries": 45}
                }}}), encoding="utf8")
                say(IMAGE + " | tmpfs | localhost only")
                owned = True
                execute(compose + ["up", "-d", "--wait", "db"])
                address = execute(compose + ["port", "db", "5432"])
                if not re.fullmatch(r"127\.0\.0\.1:\d+", address):
                    raise RuntimeError("Unexpected database binding")
                env["DB_PORT"] = address.split(":")[1]
                sql = compose + ["exec", "-T", "-e", "APP_DB_PASSWORD", "-e", "WORKER_DB_PASSWORD",
                                 "-e", "CONTEXT_KEY", "db", "sh", "-c",
                                 'PGPASSWORD="$POSTGRES_PASSWORD" exec psql -U postgres -d campus "$@"',
                                 "sh", "-XAtq", "-v", "ON_ERROR_STOP=1"]
                execute(sql + ["-f", "/migrations/install.psql"])
                result = execute(sql + ["-c", "show server_version; select extversion from pg_extension "
                                        "where extname='vector'; select count(*) from campus.users;"])
                if not result.endswith("\n0"):
                    raise RuntimeError("Expected empty campus database")
                objects = execute(sql + ["-c",
                    "select to_regclass('campus.embedding_states') is not null, "
                    "to_regprocedure('campus.start_edit(uuid,uuid)') is not null, "
                    "to_regprocedure('campus.retry_embedding(uuid,uuid)') is not null, "
                    "to_regprocedure('campus.report_activity(uuid)') is not null;"])
                if objects != "t|t|t|t":
                    raise RuntimeError("Migration 007 is incomplete")
                env.update(LOC_DATABASE_TEST="1", D4_ISOLATED="1")
            env["COVERAGE_FILE"] = str(Path(tmp) / ".coverage")
            if mode == "checks":
                for check in MODES[mode]:
                    execute(check)
            else:
                execute(MODES[mode])
            if mode in ("unit", "coverage"):
                execute([PY, "-m", "coverage", "report", "-m"])
                execute([PY, "-m", "coverage", "json", "-o", str(out / f"{mode}.json")])
            code = 0
        except subprocess.CalledProcessError as exc:
            code = exc.returncode
        finally:
            if owned:
                execute(compose + ["down"])
            say(f"{mode} {'PASS' if code == 0 else 'FAIL'} | exit {code}")
    return code


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=MODES)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    sys.exit(run(args.mode, args.out.resolve()))
