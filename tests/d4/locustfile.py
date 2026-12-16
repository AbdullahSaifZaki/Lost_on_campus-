"""Use Locust's local runner and export every measured completion, without request data."""

from locust import HttpUser, constant, task
from locust.env import Environment
import locust
import gevent

import csv
import json
import math
import os
from pathlib import Path
import statistics
import sys
import time
import uuid

DURATION = 30
RAMP = 5
LEVELS = (1, 10, 25, 50)
BODY = {"editable": json.loads(Path("tests/fixtures/lost_draft.json").read_text())["editable"]}


class Reporter(HttpUser):
    wait_time = constant(0.5)

    def on_start(self):
        self.client.trust_env = False
        self.client.headers.update(Authorization="Bearer " + next(self.environment.accounts))

    @task
    def create(self):
        with self.client.post("/reports/drafts", json=BODY, timeout=25, allow_redirects=False,
                              headers={"Idempotency-Key": str(uuid.uuid4())}, catch_response=True) as reply:
            if reply.status_code != 200:
                reply.failure(f"HTTP {reply.status_code}")
                return
            try:
                doc = reply.json()
                uuid.UUID(doc["report_id"])
                uuid.UUID(doc["revision_id"])
                if not (doc["edit_version"] == 1 and doc["requires_save"] and doc["can_approve"]
                        and doc["processing_error"] is None and doc["issues"] == []
                        and doc["editable"]["attributes"]["category"] == "headphones"):
                    reply.failure("invalid review")
            except (KeyError, ValueError, TypeError, AttributeError):
                reply.failure("invalid JSON or identifiers")


def measure(count, port, accounts, out):
    env = Environment(user_classes=[Reporter], host=f"http://127.0.0.1:{port}")
    env.accounts = iter(accounts[:count])
    runner = env.create_local_runner()
    samples = []
    start = float("inf")

    @env.events.request.add_listener
    def record(response_time, exception, response, **kwargs):
        elapsed = time.perf_counter() - start
        if 0 <= elapsed < DURATION:
            samples.append((round(elapsed, 6), response_time, int(exception is None),
                            getattr(response, "status_code", 0), runner.user_count))

    try:
        runner.start(count, spawn_rate=RAMP)
        limit = time.monotonic() + 30
        while runner.user_count != count:
            if time.monotonic() > limit:
                raise RuntimeError("Ramp did not complete")
            gevent.sleep(0.05)
        gevent.sleep(1)
        env.stats.reset_all()
        start = time.perf_counter()
        gevent.sleep(DURATION)
        if not samples or runner.exceptions or any(row[-1] != count for row in samples):
            raise RuntimeError("Invalid measurement window")
    finally:
        runner.quit()
    with (out / f"locust-{count}.csv").open("x", newline="", encoding="utf8") as stream:
        csv_out = csv.writer(stream)
        csv_out.writerow(["second", "ms", "success", "http", "users"])
        csv_out.writerows(samples)
    times = sorted(row[1] for row in samples)
    n = len(times)
    ok = sum(row[2] for row in samples)
    within = sum(row[2] and row[1] <= 20000 for row in samples) / n
    p90, p95, p99 = (times[math.ceil(q * n) - 1] for q in (0.90, 0.95, 0.99))
    passed = within >= 0.90 and p95 < 2000 and (n-ok)/n < 0.01 and n/DURATION >= count * 0.5
    result = dict(users=count, total=n, success=ok, failed=n-ok, mean=statistics.mean(times),
                  median=statistics.median(times), p90=p90, p95=p95, p99=p99, minimum=times[0],
                  maximum=times[-1], rps=n/DURATION, error_pct=100*(n-ok)/n,
                  within_pct=100*within, passed=passed)
    print(json.dumps(result), flush=True)
    return result


if __name__ == "__main__":
    if os.getenv("D4_ISOLATED") != "1":
        raise SystemExit("Start with tests/d4/run.py load")
    out = Path(os.environ["D4_OUT"])
    accounts = json.load(sys.stdin)
    print(f"Locust {locust.__version__} | {RAMP} users/s | {DURATION} s per plateau | localhost")
    rows = [measure(n, int(sys.argv[1]), accounts, out) for n in LEVELS]
    summary = dict(branch=os.environ["D4_BRANCH"], base=os.environ["D4_BASE"],
                   duration=DURATION, ramp=RAMP, locust=locust.__version__, levels=rows)
    (out / "load.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf8")
    print("Local threshold result:", "PASS" if all(r["passed"] for r in rows) else "FAIL")
    sys.exit(0 if all(r["passed"] for r in rows) else 2)
