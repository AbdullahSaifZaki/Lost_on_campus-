"""Check the archived D4 run and build the case-to-evidence register."""

import csv
import json
import math
from pathlib import Path
import re
from statistics import mean, median

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EV = HERE / "evidence"
MAIN = "23f5f694022dfe8f4546c5b7250eafbd59f68fe2"
BASE = "64d837af8d5cd339288303829ce02b5827c8a4c6"
BRANCH = "test/d4-test-plan-implementation"
REUSED = """text_only_headphones_returns_four_attributes_without_image
photo_only_evidence_is_sent_without_description
timeout_is_retried_then_reopens_draft_for_manual_entry
unknown_values_are_null_and_flagged_with_the_raw_value
second_run_is_stable_without_flags
all_six_issues_return_together
approval_returns_503_when_vocabulary_is_missing
parallel_invocations_have_independent_state
open_circuit_recovers_after_cooldown
private_media_needs_clearance_and_sensitive_edits_stay_restricted
failure_during_job_insert_rolls_back_and_can_be_retried
unicode_phone_and_card_separators_in_every_field
invalid_vectors_never_reach_storage
late_worker_cannot_replace_reclaimed_result
permanent_provider_failure_is_terminal_after_one_attempt
approval_to_ranking
cap_and_tie_break
empty_result
rejection_tracks_both_inputs_and_confirmation_is_final
access
headphones_with_real_model""".splitlines()


def read(name):
    return (EV / name).read_text(encoding="utf8")


def rows(name):
    lines = (HERE / name).read_text(encoding="utf8").splitlines()
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in lines if line.startswith("|")]


def tests(name, total, skipped=0, failed=0):
    log = read(name + ".log")
    revision = MAIN if name in ("baseline", "defect") else BASE
    assert f"{BRANCH} @ {revision}" in log
    if revision == BASE:
        assert "Source changes: none" in log
    if name != "unit":
        assert "t|t|t|t" in log and "down" in log and "Removed" in log
    label = "test" if total == 1 else "tests"
    assert f"Ran {total} {label} in " in log
    log = re.sub(r"(?m)(\.\.\. )Executing [^\n]*\n(?=ok$)", r"\1", log)
    # The ranking test prints its fixture scores before unittest emits the outcome.
    log = re.sub(r"(?m)(\.\.\. )Cosine [^\n]*\n(?=ok$)", r"\1", log)
    entries = re.findall(r"^(test_\w+) \(([^)]*)\) \.\.\. (.*)", log, re.M)
    assert len(entries) == total and len(set(k for _, k, _ in entries)) == total
    assert sum(result.startswith("skipped") for _, _, result in entries) == skipped
    assert all(value in ("ok", "FAIL") or value.startswith("skipped") for _, _, value in entries)
    assert sum(value == "FAIL" for _, _, value in entries) == failed
    if failed:
        assert "FAILED (failures=1)" in log and "AssertionError: 403 != 401" in log
        assert "test_090_oversized_credential" in log and "FAIL | exit 1" in log
    else:
        assert "\nOK" in log and "PASS | exit 0" in log
    return {path: status for _, path, status in entries}


def confirm_load():
    data = json.loads(read("load.json"))
    assert data["branch"] == BRANCH and data["base"] == BASE
    assert data["duration"] == 30 and data["ramp"] == 5
    assert [row["users"] for row in data["levels"]] == [1, 10, 25, 50]
    for row in data["levels"]:
        count = row["users"]
        sample = list(csv.DictReader(read(f"locust-{count}.csv").splitlines()))
        assert all(int(s["users"]) == count and 0 <= float(s["second"]) < 30 for s in sample)
        ms = sorted(float(s["ms"]) for s in sample)
        n = len(ms)
        ok = sum(int(s["success"]) for s in sample)
        assert all(s["http"] == "200" for s in sample if s["success"] == "1")
        within = sum(int(s["success"]) and float(s["ms"]) <= 20000 for s in sample)
        calc = dict(total=n, success=ok, failed=n-ok, mean=mean(ms), median=median(ms),
                    minimum=min(ms), maximum=max(ms), rps=n/30, error_pct=100*(n-ok)/n,
                    within_pct=100*within/n)
        for q in (90, 95, 99):
            calc[f"p{q}"] = ms[math.ceil(n*q/100)-1]
        assert all(math.isclose(value, row[k]) for k, value in calc.items())
        assert row["passed"] == (row["p95"] < 2000 and row["error_pct"] < 1 and
                                 row["rps"] >= 0.5*count and row["within_pct"] >= 90)
    return data["levels"]


def register():
    before = tests("baseline", 166, 6)
    tests("defect", 1, failed=1)
    unit = tests("unit", 20)
    api = tests("api", 39)
    regression = tests("regression", 225, 6)
    assert tests("coverage", 225, 6) == regression
    assert all(regression[name] == status for name, status in before.items())
    assert set(before).issubset(regression)
    delta = {key.removeprefix("tests.") for key in [*unit, *api]}
    assert delta == regression.keys() - before.keys()
    assert "checks PASS | exit 0" in read("checks.log")
    cases = rows("cases.md")[2:]
    assert len(cases) == 110 and all(len(row) == 5 for row in cases)
    routes = json.loads(read("routes.json"))
    assert len(routes) == 22 and set(routes.values()) == {401}
    assert len({route.split()[1] for route in routes}) == 21
    load = confirm_load()
    tracking = {
        69: "roles_dashboard_correction_and_retry",
        106: "roles_dashboard_correction_and_retry",
        107: "roles_dashboard_correction_and_retry",
        108: "found_correction_preserves_private_fields",
        109: "private_photo_and_versioned_classification",
        110: "review_matching_notification_and_collection",
    }
    result = []
    for i, (cid, *_) in enumerate(cases, 1):
        assert cid == f"TC-{i:03}"
        status = "Passed"
        if i in tracking:
            source, evidence = "tracking", "test_" + tracking[i]
            assert regression["test_tracking.Tracking." + evidence] == "ok"
            if i == 69:
                assert regression["test_tracking.Tracking.test_" + tracking[108]] == "ok"
                assert regression["test_tracking.Tracking.test_" + tracking[110]] == "ok"
                assert regression["test_tpi_api.CampusAPI.test_105_returned_loss_locked"] == "ok"
                evidence = "See TC-105, TC-106, TC-108 and TC-110"
        elif i <= 40 or 87 <= i <= 105:
            names = [k for k in delta if f".test_{i:03}_" in k]
            assert len(names) == 1 and regression[names[0]].startswith("ok")
            source = "Unit" if i <= 20 else "API / SQL"
            evidence = names[0].split(".")[-1]
        elif i <= 61:
            names = [k for k in before if k.endswith(".test_" + REUSED[i-41]) and "Draft1FixtureTests" not in k]
            assert len(names) == 1, names
            name = names[0]
            source = name.split(".")[0][5:]
            evidence = name.split(".")[-1]
            if i == 61:
                status, evidence = "Skipped", "Live provider requires a paid call"
                assert regression[name].startswith("skipped")
            else:
                assert not regression[name].startswith("skipped")
        elif i == 62:
            status, source, evidence = "Skipped", "validator", "Real Normalizer present. Five fallback methods gated"
            assert sum("Draft1FixtureTests" in k and v.startswith("skipped") for k,v in regression.items()) == 5
        elif i == 63:
            status = "Passed" if all(r["passed"] for r in load) else "Failed"
            source, evidence = "Locust", "load.json and four locust-*.csv files"
        elif i in (71, 75, 76):
            status, source = "Planned", "Design"
            evidence = {71: "Held-out pairs and approved model required",
                        75: "Awaiting complete UI and independent peer review",
                        76: "Deferred by US-20 for this release"}[i]
        else:
            status, source = "Blocked", "D3"
            evidence = {64: "Hosted sign-in and dashboards missing", 65: "No dashboard session",
                        66: "No browser form or preview", 67: "Live private storage and user interface unverified",
                        68: "No officer dashboard",
                        70: "No tracking view", 72: "No review screen or authorized live provider",
                        73: "No usable browser build", 74: "No deployed dashboards"}.get(
                            i, "Browser journey unavailable on this backend build")
        result.append([cid, status, source, evidence])
    table = [["ID", "Status", "Source", "Method or reason"], ["---"] * 4, *result]
    text = "# Execution register\n\n" + BRANCH + " @ " + BASE + ".\n\n"
    text += "Passed and Failed refer to automation. Planned checks are deferred. Blocked cases require a browser or live services. "
    text += "This is a requirements sample, not a test count. Full method lists are in evidence/regression.log. "
    text += "Existing modules use the test_ prefix. Unit and API / SQL refer to the two test_tpi_* files.\n\n"
    (HERE / "execution.md").write_text(text + "".join("| " + " | ".join(line) + " |\n" for line in table),
                                        encoding="utf8")
    return result


if __name__ == "__main__":
    from collections import Counter
    print(Counter(row[1] for row in register()))
    print("Baseline, regression, delta, case links and Locust samples verified.")
