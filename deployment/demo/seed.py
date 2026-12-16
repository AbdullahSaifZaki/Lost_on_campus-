"""Populate a fresh demo through the real approval and match APIs."""
import json
import os
import time
from datetime import UTC, datetime, timedelta
from urllib.request import Request, urlopen
from uuid import uuid4


def call(path, body=None, *, officer=True, method=None):
    request = Request(
        "http://127.0.0.1:8000" + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Authorization": "Bearer demo-officer" if officer else "Bearer demo-campus",
            "Idempotency-Key": str(uuid4()),
            "Content-Type": "application/json",
        },
        method=method,
    )
    with urlopen(request, timeout=15) as response:
        return json.load(response)


def report(description, location, hours, *, found=False):
    fields = dict(
        kind="FOUND" if found else "LOST", description=description, event_location=location,
        event_at=(datetime.now(UTC) - timedelta(hours=hours)).isoformat(),
    )
    body = dict(editable=fields)
    if found:
        fields["finder_info"] = "Demo library staff"
        body["custody_location"] = "Main desk · Locker 4"
    draft = call("/reports/drafts", body, officer=found)
    path = f"/reports/{draft['report_id']}/drafts/{draft['revision_id']}"
    form = {k: draft[k] for k in ("editable", "edit_version")}
    if draft["requires_save"]:
        saved = call(path, form, officer=found, method="PUT")
        form = {k: saved[k] for k in form}
    call(path + "/approve", form, officer=found)
    return draft["report_id"]


if __name__ == "__main__":
    if os.environ["POSTGRES_DB"] != "campus_demo":
        raise SystemExit("Demo database required")
    lost = report("Blue backpack", "Library", 48)
    report("Blue backpack", "Library", 43, found=True)
    for _ in range(30):
        pairs = call(f"/reports/{lost}/candidates")
        if pairs:
            pair = pairs[0]
            pair.pop("similarity_score")
            call("/matches", dict(pair, decision="CONFIRMED", collection_location="Main security desk"))
            break
        time.sleep(1)
    else:
        raise RuntimeError("Demo matching worker did not produce the sample pair")
    report("Green water bottle", "Sports centre", 24)
    report("Black umbrella", "Student centre", 18, found=True)
    report("Red headphones", "Science building", 8)
    report("Red headphones", "Science building", 6, found=True)
