"""Validate the issued PDF and its evidence without launching the application."""

from collections import Counter
import hashlib
import json
from pathlib import Path
import re

import pdfplumber
from pypdf import PdfReader

from evidence import BASE, BRANCH, EV, ROOT, confirm_load, read, register

FILE = ROOT / "output/pdf/LostOnCampus_D4_TPI.pdf"


def main():
    cases = register()
    assert Counter(row[1] for row in cases) == {"Passed": 85, "Skipped": 2, "Blocked": 19, "Planned": 3, "Failed": 1}
    assert "load FAIL | exit 2" in read("load.log")
    assert "Committed synthetic drafts including ramp and drain: 1476" in read("load.log")
    assert [row[0] for row in cases if row[1] == "Failed"] == ["TC-063"]
    print("Verified unique baseline and regression methods, archived outcomes and 110 case links.")
    levels = confirm_load()
    assert sum(r["total"] for r in levels) == 1244 and sum(r["failed"] for r in levels) == 0
    assert [r["users"] for r in levels if not r["passed"]] == [50]
    assert levels[-1]["minimum"] > 2000 and levels[-2]["maximum"] < 2000
    print("Recomputed latency, throughput, error rates and gate outcomes from the recorded Locust samples.")
    digest = hashlib.sha256((ROOT / "backend/database/connection.py").read_bytes()).hexdigest()
    for mode in ("unit", "api", "coverage", "load", "regression", "checks"):
        assert digest in read(mode + ".log")
        assert f"{BRANCH} @ {BASE}" in read(mode + ".log")
    for name, hits in [("unit", 613), ("coverage", 1245)]:
        total = json.loads(read(name + ".json"))["totals"]
        assert total["covered_lines"] == hits and total["num_statements"] == 1301
    print("Verified post-fix source digest and both coverage denominators.")
    routes = json.loads(read("routes.json"))
    assert all(v == 401 for v in routes.values())
    assert "test_104_all_bearer_challenges" in read("api.log")
    doc = PdfReader(FILE)
    assert len(doc.pages) == len(doc.outline) == 37
    pages = [page.extract_text() for page in doc.pages]
    assert BASE in pages[0] and BRANCH in pages[0]
    case_text = "".join(pages[5:16])
    trace_text = "".join(pages[16:20])
    for cid, state, *_ in cases:
        assert cid in case_text and re.search(cid + r"\s+" + state, trace_text)
    for page in pages[5:16]:
        assert "ID Feature Scenario Steps Expected Result" in " ".join(page.split())
    assert all(f"Listing {i}." in "".join(pages[20:23]) for i in range(1,7))
    assert all(f"Evidence {i}." in "".join(pages[23:27]) for i in range(1,12))
    for row in levels:
        for key in ("mean", "median", "p90", "p95", "p99", "minimum", "maximum", "rps"):
            assert f"{row[key]:.2f}" in pages[28]
    assert "95.70%" in pages[29] and "47.12%" in pages[29]
    assert "PERF-001" in pages[33] and "Ran 225 tests" in pages[31] and "403 != 401" in pages[33]
    for i in (30,31):
        assert len(doc.pages[i].images) == 1
    toc = doc.pages[1]["/Annots"]
    assert len(toc) == 15
    refs = [doc.pages[n-1].indirect_reference.idnum for n in
            [3,4,5,6,17,21,24,29,30,31,33,34,35,36,37]]
    assert [a.get_object()["/Dest"].raw_get(0).idnum if hasattr(a.get_object()["/Dest"], "raw_get")
            else a.get_object()["/Dest"][0].idnum for a in toc] == refs
    assert len(doc.attachments) == 2
    for annotation in doc.pages[2]["/Annots"]:
        action = annotation.get_object()["/A"]
        assert action["/S"] == "/GoToE" and action["/T"]["/N"] in doc.attachments
    assert doc.pages[-1]["/Annots"][0].get_object()["/A"]["/URI"] == (
        "https://github.com/AbdullahSaifZaki/Lost_on_campus-")
    repo = "https://github.com/AbdullahSaifZaki/Lost_on_campus-"
    paths = ["tests/test_tpi_unit.py", "tests/test_tpi_api.py", "tests/test_tracking.py",
             "tests/d4/run.py", "tests/d4/locustfile.py"]
    assert [a.get_object()["/A"]["/URI"] for a in doc.pages[-1]["/Annots"]] == (
        [repo] + [f"{repo}/blob/{BASE}/{file}" for file in paths])
    print("Verified 37 pages, 15 contents links, two embedded references and six GitHub links.")
    with pdfplumber.open(FILE) as pdf:
        for page in pdf.pages:
            assert all(ch["x0"] > 20 and ch["x1"] < page.width-20 and
                       ch["top"] > 12 and ch["bottom"] < page.height-15 for ch in page.chars)
            assert all("\ufffd" not in ch["text"] for ch in page.chars)
    print("All report glyph bounds inside pages. The screenshots and charts also require visual inspection.")
    patterns = [rb"-----BEGIN (?:RSA )?PRIVATE KEY-----", rb"eyJ[\w-]+\.[\w-]+\.[\w-]+",
                rb"\bsk-[a-zA-Z0-9_-]{24,}", rb"(?:TOKEN|PASSWORD|API_KEY|CONTEXT_KEY)=[a-zA-Z0-9_-]{12,}"]
    for file in EV.rglob("*"):
        if file.is_file() and file.suffix in (".csv", ".json", ".log"):
            assert not any(re.search(pattern, file.read_bytes()) for pattern in patterns), file.name
    print("No credential pattern matched in archived logs, raw samples or JSON reports.")


if __name__ == "__main__":
    main()
