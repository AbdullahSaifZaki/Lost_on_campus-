"""Render the editable Assignment 4 manuscript, tables and archived measurements."""

import argparse
import ast
import io
import json
import os
from pathlib import Path
import re
import textwrap

import pypdfium2 as pdfium
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, BooleanObject, DictionaryObject, NameObject, NumberObject, TextStringObject
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from evidence import BASE, BRANCH, EV, HERE, ROOT, confirm_load, read, register, rows

W, H = A4
M = 44
CW = W - 2 * M
INK, TEXT, MUTED = "#112D40", "#1E3745", "#455F70"
TEAL, LIGHT, PALE = "#006B65", "#EFF5F6", "#E2F4EF"
LINE, WHITE, ORANGE = "#CFDDE0", "#FFFFFF", "#A54622"
REPO = "https://github.com/AbdullahSaifZaki/Lost_on_campus-"
OUTPUT = ROOT / "output/pdf/LostOnCampus_D4_TPI.pdf"
FONTS = Path(os.getenv("WINDIR", "C:/Windows")) / "Fonts"
for key, name in [("Body", "calibri"), ("Bold", "calibrib"), ("Mono", "consola"),
                  ("Display", "georgia"), ("Italic", "calibrii")]:
    pdfmetrics.registerFont(TTFont(key, str(FONTS / (name + ".ttf"))))
levels = confirm_load()
trace = register()
cases = rows("cases.md")
attachments = []
source = (ROOT / "tests/test_tpi_unit.py").read_text(encoding="utf8")
methods = {int(n.name[5:8]): textwrap.dedent("\n".join(source.splitlines()[n.lineno-1:n.end_lineno]))
           for n in ast.walk(ast.parse(source))
           if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")}


def width(text, font, size):
    return pdfmetrics.stringWidth(text, font, size)


def rect(c, x, top, w, h, color):
    c.setFillColor(HexColor(color))
    c.rect(x, top-h, w, h, stroke=0, fill=1)


def label(c, x, y, value, font="Body", size=11, color=TEXT, align="left"):
    c.setFillColor(HexColor(color))
    c.setFont(font, size)
    draw = {"left": c.drawString, "right": c.drawRightString, "center": c.drawCentredString}
    draw[align](x, y, str(value))


def wrap(value, font, size, limit):
    lines = []
    current = ""
    for word in str(value).split():
        joint = (current + " " + word).strip()
        if width(joint, font, size) <= limit:
            current = joint
            continue
        if current:
            lines.append(current)
        while width(word, font, size) > limit:
            n = max(i for i in range(len(word)) if width(word[:i], font, size) <= limit)
            lines.append(word[:n])
            word = word[n:]
        current = word
    return lines + [current]


def chart(c, x, y, series, scale, ticks, unit):
    c.saveState()
    c.translate(x, y)
    left, right, bottom, height = 43, CW - 22, 33, 138
    def px(n):
        return left + (n-1)/49 * (right-left)

    def py(v):
        return bottom + height * v / scale

    for i in range(ticks+1):
        v = scale*i/ticks
        rect(c, left, py(v), right-left, 0.55, LINE)
        label(c, left-7, py(v)-3, f"{v:g}", "Body", 9, MUTED, "right")
    label(c, 0, 189, unit, "Bold", 10, MUTED)
    for row in levels:
        label(c, px(row["users"]), 17, row["users"], "Bold", 10, INK, "center")
    label(c, CW/2, 1, "Concurrent users", "Body", 9.5, MUTED, "center")
    lx = 211
    for key, name, color, marker in series:
        c.setStrokeColor(HexColor(color))
        c.setLineWidth(1.9)
        c.line(lx, 192, lx+17, 192)
        label(c, lx+22, 189, name, "Bold", 10, color)
        lx += 92
        points = [(px(row["users"]), py(row[key])) for row in levels]
        assert max(row[key] for row in levels) <= scale
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            c.line(x0, y0, x1, y1)
        for x0, y0 in points:
            c.setFillColor(HexColor(WHITE))
            if marker == "square":
                c.rect(x0-2.5, y0-2.5, 5, 5, stroke=1, fill=1)
            else:
                c.circle(x0, y0, 2.7, fill=1, stroke=1)
    c.restoreState()


def export_chart(file, title, spec):
    buff = io.BytesIO()
    can = canvas.Canvas(buff, pagesize=(CW+40, 270))
    label(can, 20, 242, title, "Display", 15, INK)
    chart(can, 20, 30, *spec)
    label(can, 20, 10, f"Locust 2.48.0   /   {BRANCH}   /   {BASE[:12]}   /   30 seconds per level", "Body", 8, MUTED)
    can.save()
    pdf = pdfium.PdfDocument(buff.getvalue())
    pdf[0].render(scale=3).to_pil().save(EV / file)


def mark(c, x, y, scale=1, color=TEAL):
    c.saveState()
    c.translate(x, y)
    c.scale(scale, scale)
    c.setStrokeColor(HexColor(color))
    c.setLineWidth(1.7)
    c.circle(0, 0, 7, stroke=1)
    c.circle(0, 0, 2, stroke=1)
    c.line(5, -5, 11, -11)
    c.restoreState()


class Page:
    def __init__(self, c, number, total, title):
        self.c = c
        self.number = number
        c.bookmarkPage(f"p{number}")
        c.addOutlineEntry(title, f"p{number}")
        mark(c, M+6, H-36, 0.75)
        label(c, M+24, H-40, "LOST ON CAMPUS    /    TEAM 9", "Bold", 9, TEAL)
        label(c, W-M, H-40, "D4     TEST PLAN AND IMPLEMENTATION", "Bold", 9, MUTED, "right")
        rect(c, M, H-51, CW, 0.65, LINE)
        rect(c, M, 45, CW, 0.65, LINE)
        label(c, M, 28, "15 DEC 2026     /     " + BRANCH + "     /     " + BASE[:12], "Body", 8.6, MUTED)
        label(c, W-M, 27, f"{number:02d}    /    {total}", "Bold", 10, TEAL, "right")
        self.y = H-78
        if width(title, "Display", 23) > CW:
            raise ValueError(title)
        label(c, M, self.y-12, title, "Display", 23, INK)
        self.y -= 34

    def end(self):
        print(f"Page {self.number:02d} | bottom clearance {self.y-45:.0f} pt")
        if self.y < 45:
            raise ValueError(f"Overflow on page {self.number} at {self.y}")
        self.c.showPage()

    def text(self, value, size=11.45, font="Body", color=TEXT, gap=10, indent=0):
        lines = wrap(value, font, size, CW - 2 * indent)
        for line in lines:
            label(self.c, M+indent, self.y-size, line, font, size, color)
            self.y -= size*1.295
        self.y -= gap

    def h2(self, text):
        self.text(text, 16.2, "Bold", TEAL, 7)

    def note(self, text):
        h = len(wrap(text, "Body", 10.9, CW-26))*10.9*1.295+18
        rect(self.c, M, self.y, CW, h, PALE)
        rect(self.c, M, self.y, 2.5, h, TEAL)
        self.y -= 8
        self.text(text, 10.9, "Body", INK, 20, 13)

    def caption(self, text):
        self.text(text, 9.95, "Italic", MUTED, 14)

    def code(self, value, dark=True):
        lines = value.splitlines()
        size = min(10, (CW-24) / max(width(s, "Mono", 1) for s in lines))
        assert size > 8, (value, size)
        rect(self.c, M, self.y, CW, len(lines)*size*1.30+16, INK if dark else LIGHT)
        self.y -= 7
        for line in lines:
            ink = "#99E3CF" if line.strip().startswith(("def ", "async def ")) else WHITE
            label(self.c, M+11, self.y-size, line, "Mono", size, ink if dark else INK)
            self.y -= size*1.30
        self.y -= 16

    def table(self, data, widths, size=10.2, pad=5.4, min_h=0, numeric=False, state=False):
        widths = [w*CW/sum(widths) for w in widths]
        for ri, row in enumerate(data):
            assert len(row) == len(widths), row
            fonts = ["Bold" if ri == 0 or i == 0 or (state and i == 1) else "Body" for i in range(len(row))]
            items = [wrap(cell, f, size, w-10) for f, cell, w in zip(fonts, row, widths)]
            step = size * 1.15
            height = max(max(map(len, items))*step + (pad*2 if ri else 10), min_h if ri else 0)
            rect(self.c, M, self.y, CW, height, INK if not ri else (LIGHT if ri%2 else WHITE))
            x = M
            for i, (lines, font, w) in enumerate(zip(items, fonts, widths)):
                color = WHITE if ri == 0 else TEAL if i == 0 else TEXT
                if ri and state and i == 1:
                    color = {"Passed": TEAL, "Failed": ORANGE, "Blocked": ORANGE}.get(row[i], MUTED)
                right = numeric and i > 0
                ypos = self.y-(height-len(lines)*step)/2-size*0.88
                for line in lines:
                    label(self.c, x+w-5 if right else x+5, ypos, line, font, size, color, "right" if right else "left")
                    ypos -= step
                x += w
            self.y -= height
            rect(self.c, M, self.y, CW, 0.45, LINE)
        self.y -= 8

    def shot(self, name):
        from PIL import Image
        file = EV / f"{name}.jpg"
        with Image.open(file) as im:
            h = CW * im.height / im.width
        self.c.drawImage(str(file), M, self.y-h, width=CW, height=h)
        self.y -= h+8

    def url(self):
        label(self.c, M, self.y-10, REPO, "Bold", 11.5, TEAL)
        self.c.linkURL(REPO, (M, self.y-13, M+width(REPO, "Bold", 11.5), self.y+1))
        self.y -= 25

    def refs(self):
        for name, title in (("D2", "Software Requirements Specification   /   v1.2   /   7 November 2026"),
                            ("D3", "Software Design Document   /   2 December 2026")):
            rect(self.c, M, self.y, CW, 24, LIGHT)
            label(self.c, M+8, self.y-16, f"{name}     {title}", "Bold", 10.7, TEAL)
            label(self.c, W-M-9, self.y-16, "PDF", "Bold", 9, TEAL, "right")
            attachments.append((self.number-1, name, [M, self.y-24, W-M, self.y]))
            self.y -= 29
        self.y -= 5

    def runlog(self, name):
        text = read(name + ".log").splitlines()
        self.code("\n".join(v for v in text if v.startswith(("Ran ", "OK", name+" PASS"))), False)

    def excerpts(self, ids):
        log = read("api.log")
        content = []
        for key in ids.split(","):
            match = re.search(rf"^(test_{key}_\w+) \(.*\) \.\.\. (ok)$", log, re.M)
            content.append(f"{match[1]:<56} {match[2]}")
        self.code("\n".join(content), False)

    def performance(self):
        a = [["Users", "Requests", "Success", "Failed", "Error %", "RPS", "Gate"]]
        b = [["Users", "Min", "Mean", "Median", "P90", "P95", "P99", "Max"]]
        for r in levels:
            a.append([str(r[k]) for k in ("users", "total", "success", "failed")] +
                     [f"{r['error_pct']:.2f}", f"{r['rps']:.2f}", "Pass" if r["passed"] else "Fail"])
            b.append([str(r["users"])] + [f"{r[k]:.2f}" for k in
                                         ("minimum", "mean", "median", "p90", "p95", "p99", "maximum")])
        self.table(a, [55, 83, 85, 65, 70, 70, 65], 10.1, 4, numeric=True)
        self.table(b, [46, 63, 68, 69, 65, 65, 65, 65], 10.1, 4, numeric=True)

    def coverage(self):
        data = [json.loads(read(x + ".json")) for x in ("unit", "coverage")]
        lines = [["Module under backend/", "New unit tests", "Combined suite"]]
        for name in ("database/connection.py", "schemas.py", "workflow/review.py", "workflow/components.py",
                     "services/reports.py", "main.py", "All backend modules"):
            row = [name]
            for source in data:
                item = source["totals"] if name.startswith("All") else next(
                    v["summary"] for k,v in source["files"].items() if k.replace("\\", "/") == "backend/"+name)
                row.append(f"{item['covered_lines']} / {item['num_statements']}     {item['percent_covered']:.2f}%")
            lines.append(row)
        self.table(lines, [205, 151, 151], 10.1, 4, numeric=True)

    def case_page(self, part):
        block = cases[2+10*part:12+10*part]
        self.h2(["Identity, forms and review", "Recovery, privacy and errors",
                 "Draft creation, access and editing", "Approval, API contract and collection",
                 "Extraction, validation and recovery", "Storage, embeddings and matching",
                 "Live checks, load and browser features", "Quality targets and user journeys",
                 "Recovery, collection and trust boundaries", "Detail, decisions and notification privacy",
                 "Collection and dashboard controls"][part])
        self.table([cases[0], *block], [49, 65, 94, 150, 149], 10.1, 4.3, min_h=51)
        self.caption(f"Table 2{chr(97+part)}. {block[0][0]} through {block[-1][0]}. Expected behavior is specified independently of execution.")
        refs = ["FR-01 to FR-05   /   D3 Figures 4, 5 and 7",
                "FR-04 to FR-06, NFR-02   /   D3 Figures 6 and 10, section 4.2",
                "FR-01 to FR-06   /   D3 Figures 7, 10 and 11",
                "FR-03, FR-05, FR-06, FR-08 to FR-10   /   D3 Figures 7 to 9",
                "FR-04 to FR-06, US-19   /   D3 Figures 6, 10 and 11",
                "FR-06 to FR-08, NFR-02   /   D3 Figures 6 and 8",
                "US-01 to US-03, US-05, US-07, US-09 to US-11, US-14 and US-19",
                "NFR-01 to NFR-06, US-20   /   D3 Figures 1, 7 and 11",
                "FR-01, FR-06 to FR-10   /   D3 Figures 8, 9, 12 and 13",
                "FR-07 to FR-09, NFR-02   /   D3 Figures 3, 8 and 14",
                "FR-01, FR-05 to FR-10, NFR-02   /   D3 Figures 5, 9, 11 and 13"]
        self.text(refs[part], 10.2, "Bold", TEAL)

    def register_page(self, part):
        block = trace[30*part:30*(part+1)]
        self.text("Passed and Failed describe automated outcomes. Blocked denotes an unfinished feature. "
                  "Planned denotes a proposed check without automation. Existing method names refer to test_<source>.py.", 10.4)
        self.table([["ID", "Status", "Source", "Test method or reason"], *block],
                   [48, 57, 77, 325], 9.45, 3.0, state=True)
        self.caption(f"Register {part+1} of 4. {block[0][0]} to {block[-1][0]}. Source labels Unit and API / SQL refer to the new test_tpi_unit.py and test_tpi_api.py modules.")
        if part == 3:
            self.note("110 cases overall. 85 passed, 1 failed, 2 skipped, 19 blocked and 3 planned. TC-062 represents five skipped fallback methods. TC-063 represents one separate load experiment.")

    def render(self, lines):
        lines = iter(lines)
        for line in lines:
            if not line:
                continue
            arg = line.partition(" ")[2]
            if line.startswith("@table "):
                data = []
                for row in lines:
                    if row == "@end":
                        break
                    data.append(row.split(" | "))
                self.table(data, list(map(int, arg.split(","))))
            elif line.startswith("## "):
                self.h2(line[3:])
            elif line.startswith("### "):
                self.text(line[4:], 13.4, "Bold", INK, 5)
            elif line.startswith("> "):
                self.note(line[2:])
            elif line.startswith("@caption "):
                self.caption(arg)
            elif line.startswith("@snippet "):
                self.code(methods[int(arg)])
            elif line.startswith("@path "):
                size = min(10.4, CW / width(arg, "Mono", 1))
                label(self.c, M, self.y-size, arg, "Mono", size, TEAL)
                self.y -= size + 10
            elif line.startswith("@evidence "):
                self.excerpts(arg)
            elif line.startswith("@log "):
                self.runlog(arg)
            elif line.startswith("@shot "):
                self.shot(arg)
            elif line.startswith("@graph "):
                chart(self.c, M, self.y-191, *GRAPHS[int(arg)-1])
                self.y -= 199
            elif line == "@load":
                self.performance()
            elif line == "@coverage":
                self.coverage()
            elif line == "@references":
                self.refs()
            elif line == "@repo " + REPO:
                self.url()
            elif line == "@sources":
                for offset, (title, target) in enumerate([
                        ("Unit tests", "tests/test_tpi_unit.py"),
                        ("API and SQL", "tests/test_tpi_api.py"),
                        ("Tracking", "tests/test_tracking.py"),
                        ("Runner", "tests/d4/run.py"),
                        ("Locust", "tests/d4/locustfile.py")]):
                    x = M + offset * 103
                    rect(self.c, x, self.y, 95, 23, LIGHT)
                    label(self.c, x+47.5, self.y-15, title, "Bold", 10.5, TEAL, "center")
                    self.c.linkURL(f"{REPO}/blob/{BASE}/{target}", (x, self.y-23, x+95, self.y))
                self.y -= 34
            elif line == "@revision " + BASE:
                self.code(BRANCH + "\n" + BASE, False)
            elif line == "@commands":
                self.code(r"""py -3.14 -m venv .venv
.\.venv\Scripts\python -m pip install -r tests/d4/requirements.txt
py -3.14 -m venv .venv/load
.\.venv\load\Scripts\python -m pip install -r tests/d4/requirements-load.txt
$out = Join-Path $env:TEMP ("campus-" + [guid]::NewGuid())
foreach ($mode in 'unit','api','coverage','load','regression','checks') {
    .\.venv\Scripts\python tests/d4/run.py $mode --out $out
    if ($LASTEXITCODE) { Write-Warning "See $out for $mode" }
}""")
            elif line == "@defect":
                before = read("defect.log")
                self.code("\n".join(x for x in before.splitlines() if x.startswith(("FAIL: ", "AssertionError:", "FAILED ("))))
                self.excerpts("090")
            elif line.startswith("@"):
                raise ValueError(line)
            else:
                self.text(line)


GRAPHS = [
    ([("mean", "Mean", TEAL, "circle"), ("p95", "P95", ORANGE, "square")], 4000, 4, "Response time (ms)"),
    ([("rps", "RPS", TEAL, "circle")], 20, 5, "Requests per second"),
]


def cover(c):
    c.bookmarkPage("p1")
    c.addOutlineEntry("Lost on Campus", "p1")
    rect(c, 0, H, W, H, INK)
    rect(c, 0, H, 9, H, "#37B19B")
    mark(c, M+10, H-58, 1.35, "#90E5D1")
    label(c, M+42, H-61, "YILDIZ TECHNICAL UNIVERSITY    /    TEAM 9", "Bold", 11, WHITE)
    label(c, M, H-151, "ASSIGNMENT 4      /      SOFTWARE ENGINEERING", "Bold", 12, "#90E5D1")
    label(c, M, H-222, "Lost on Campus", "Display", 48, WHITE)
    label(c, M, H-283, "Test Plan and", "Body", 36, WHITE)
    label(c, M, H-326, "Implementation Report", "Body", 36, WHITE)
    rect(c, M, H-367, CW, 1, "#426575")
    label(c, M, H-404, "D4    /    TPI", "Bold", 13, "#90E5D1")
    label(c, W-M, H-404, "15 December 2026", "Body", 13, WHITE, "right")
    # A simple workflow diagram of the actual application.
    xs = [M+15, 211, 365, W-M-16]
    for i, (x, title) in enumerate(zip(xs, ["Intake", "Approval", "Matching", "Collection"])):
        if i:
            rect(c, xs[i-1]+7, 290, x-xs[i-1]-14, 1.2, "#74CFBD")
        c.setStrokeColor(HexColor("#90E5D1"))
        c.setLineWidth(1.5)
        c.circle(x, 290, 7, stroke=1)
        c.setFillColor(HexColor("#90E5D1"))
        c.circle(x, 290, 2.5, fill=1, stroke=0)
        label(c, x, 261, title, "Bold", 10.5, WHITE, "center")
    rect(c, M, 178, CW, 1, "#426575")
    label(c, M, 145, "TESTED REVISION", "Bold", 10, "#90E5D1")
    label(c, M, 122, BRANCH, "Mono", 11, WHITE)
    label(c, M, 101, BASE, "Mono", 10, WHITE)
    label(c, M, 48, "Lost on Campus   /   Team 9", "Body", 11, WHITE)
    label(c, W-M, 48, "Due 16 December 2026", "Body", 11, WHITE, "right")
    c.showPage()


def toc(page, pages):
    links = [("1.", "Introduction and references", "1. Introduction"),
             ("2.", "Test strategy", "2. Test strategy"),
             ("3.", "Test cases and requirements", "3. Test cases"),
             ("", "Project-wide case catalogue", "3. Case catalogue"),
             ("", "Execution register", "3. Execution register"),
             ("4.", "Test implementation", "4. Test implementation"),
             ("4.2", "Integration/API tests", "4.2 Integration/API tests"),
             ("4.3", "Performance test", "4.3 Performance test"),
             ("5.", "Test execution report and coverage", "5. Test execution report"),
             ("5.1", "Automated test logs", "5.1 Automated test logs"),
             ("5.2", "Performance graphs", "5.2 Performance graphs"),
             ("5.3", "Defect report", "5.3 Defect report"),
             ("6-7", "Project adaptation and deliverables", "6. Adapting"),
             ("8.", "Tools used", "8. Tools used"),
             ("9.", "Submission information", "9. Submission information")]
    for section, name, key in links:
        dest = next(i for i, (title, _) in enumerate(pages, 1) if title.startswith(key))
        y = page.y
        label(page.c, M, y-13, section, "Bold", 11, TEAL)
        label(page.c, M+40, y-13, name, "Bold" if section.endswith(".") else "Body", 12, INK)
        label(page.c, W-M, y-13, f"{dest:02d}", "Bold", 11.5, TEAL, "right")
        rect(page.c, M, y-22, CW, 0.5, LINE)
        page.c.linkRect("", f"p{dest}", (M, y-22, W-M, y+1), relative=0, thickness=0)
        page.y -= 27
    page.y -= 14
    page.h2("Execution summary")
    coverage = json.loads(read("coverage.json"))["totals"]["percent_covered"]
    page.text(f"The regression passed 219 of 225 tests. Six existing checks were skipped. "
              f"The combined suite covered {coverage:.2f}% of backend Python statements. "
              "The invalid-credential response was corrected and retested.")
    page.text(f"Across four Locust plateaus, {sum(r['success'] for r in levels):,} of "
              f"{sum(r['total'] for r in levels):,} timed submissions produced valid reviews. "
              f"At 50 users, P95 latency reached {levels[-1]['p95']/1000:.2f} seconds. "
              "The 50-user level missed both the latency and throughput targets.")
    page.note("Nine business operations were tested with real database transactions. "
              "A separate authentication check covered all 22 protected operations. "
              "Section 9 links to the tested GitHub source.")


def build(d2, d3):
    export_chart("response-time.png", "Response Time vs. Concurrent Users", GRAPHS[0])
    export_chart("throughput.png", "Throughput vs. Concurrent Users", GRAPHS[1])
    chapters = (HERE / "report.md").read_text(encoding="utf8").strip().split("\n---\n")
    pages = [("Cover", None), ("Contents", None)]
    for chapter in chapters:
        items = chapter.strip().splitlines()
        if items[0] == "@cases":
            pages.extend((f"3. Case catalogue   /   {i+1} of 11", i) for i in range(11))
        elif items[0] == "@register":
            pages.extend((f"3. Execution register   /   {i+1} of 4", i) for i in range(4))
        else:
            assert items[0].startswith("# ")
            pages.append((items[0][2:], items[1:]))
    stream = io.BytesIO()
    c = canvas.Canvas(stream, pagesize=A4, pageCompression=1)
    c.setAuthor("Lost on Campus | Team 9")
    c.setTitle("Lost on Campus | D4 Test Plan and Implementation Report")
    cover(c)
    for i, (title, data) in enumerate(pages[1:], 2):
        page = Page(c, i, len(pages), title)
        if i == 2:
            toc(page, pages)
        elif title.startswith("3. Case catalogue"):
            page.case_page(data)
        elif title.startswith("3. Execution register"):
            page.register_page(data)
        else:
            page.render(data)
        page.end()
    c.save()
    stream.seek(0)
    out = PdfWriter(clone_from=PdfReader(stream))
    for number, key, coords in attachments:
        path = d2 if key == "D2" else d3
        out.add_attachment(path.name, path.read_bytes())
        link = DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/Link"),
            NameObject("/Rect"): ArrayObject(NumberObject(round(v)) for v in coords),
            NameObject("/Border"): ArrayObject([NumberObject(0)]*3),
            NameObject("/A"): DictionaryObject({
                NameObject("/S"): NameObject("/GoToE"),
                NameObject("/D"): ArrayObject([NumberObject(0), NameObject("/Fit")]),
                NameObject("/NewWindow"): BooleanObject(True),
                NameObject("/T"): DictionaryObject({NameObject("/R"): NameObject("/C"),
                                                    NameObject("/N"): TextStringObject(path.name)})
            })
        })
        out.add_annotation(number, link)
    OUTPUT.parent.mkdir(exist_ok=True, parents=True)
    out.write(OUTPUT)
    pdf = PdfReader(OUTPUT)
    assert len(pdf.pages) == len(pages)
    assert all(pdf.attachments[p.name][0] == p.read_bytes() for p in [d2,d3])
    print(f"Verified {len(pages)} pages and two embedded references. {OUTPUT}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--d2", type=Path, required=True)
    cli.add_argument("--d3", type=Path, required=True)
    args = cli.parse_args()
    build(args.d2, args.d3)
