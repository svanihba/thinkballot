"""Build data/results_certified.json from the Secretary of State's certified Statement of Vote (SoV).

    python scripts/build_results_certified.py fetch    # download the SoV ballot-measure files (one GET each)
    python scripts/build_results_certified.py          # build the JSON from the saved copies (re-runnable)

Sources (California Secretary of State, November 3, 2026 General Election, certified 2026-12-11):

- the SoV page                    SOV_PAGE
- the certification announcement  CERTIFICATION_URL (press release: the certification date, certified_on)
- the Official Declaration of the Vote Results on State Ballot Measures (PDF, SoV page 92):
  counts, percentages, and which measures were "approved by voters" / "defeated by voters"
- State Ballot Measures by County (XLSX, SoV page 80): the "State Totals" row of every proposition

Like the other raw sources, each file is saved under data/raw/objects/<sha256[:2]>/<sha256> and its fetch is
recorded in data/raw/crawl.sqlite3 (one run, one fetch row per file). The PDF's text (pdftotext -layout) is
saved as its own object and is what the build reads, so building needs no PDF reader.

The build is strict, and fails (nothing is written) unless:
- the declaration lists exactly this ballot's 14 statewide propositions, each once, each under
  "approved" or "defeated", and each name starts with the proposition's official title in data/measures.json;
- the declaration's counts and percentages equal the XLSX State Totals row for every proposition;
- each percentage is the counts' own share (rounded to one decimal) and YES + NO = 100.0;
- "approved" goes with YES > NO and "defeated" with YES < NO (all 14 are simple-majority measures).
The results service checks the same things again when it loads the file.
"""

import argparse
import datetime as dt
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from thinkballot import config  # noqa: E402
from thinkballot.services.results import feed  # noqa: E402
from thinkballot.sourcetext import html_to_text  # noqa: E402

ELECTION_DATE = "2026-11-03"
SOURCE_ID = "ca-sos-sov-2026-11"
SOV_PAGE = ("https://www.sos.ca.gov/elections/prior-elections/statewide-election-results/"
            "general-election-november-3-2026/statement-vote")
CERTIFICATION_URL = ("https://www.sos.ca.gov/administration/news-releases-and-advisories/"
                     "2026-news-releases-and-advisories/"
                     "california-secretary-state-shirley-n-weber-phd-has-certified-results-november-3-2026-general-election")
SOV_BASE = "https://elections.cdn.sos.ca.gov/statewide-elections/2026-general/sov/"
DECLARATION_URL = SOV_BASE + "92-official-dec-vote-results-bm.pdf"
COUNTY_XLSX_URL = SOV_BASE + "80-state-ballot-measures.xlsx"
SEEDS = (SOV_PAGE, CERTIFICATION_URL)  # pages fetched directly (the others are linked from the SoV page)
FILES = [SOV_PAGE, DECLARATION_URL, COUNTY_XLSX_URL, CERTIFICATION_URL]

RAW = config.ROOT / "data" / "raw"
CRAWL_DB = RAW / "crawl.sqlite3"
MEASURES = config.ROOT / "data" / "measures.json"
OUT = config.ROOT / "data" / "results_certified.json"
USER_AGENT = "ThinkBallotBot/0.1 (+https://www.thinkballot.com/about; nonpartisan voter guide)"


class BuildError(ValueError):
    pass


def utc_now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def store_object(content):
    sha = hashlib.sha256(content).hexdigest()
    path = RAW / "objects" / sha[:2] / sha
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return sha


def object_path(sha):
    return RAW / "objects" / sha[:2] / sha


def record_run(fetches, agent, started_at, notes=""):
    """One crawl run with one fetch row per file. fetches: dicts with url, fetched_at, status, headers, content."""
    conn = sqlite3.connect(CRAWL_DB)
    with conn:
        run_id = conn.execute("INSERT INTO run (source_id, kind, agent, started_at, finished_at, status, notes) "
                              "VALUES (?, 'crawl', ?, ?, ?, 'ok', ?)",
                              (SOURCE_ID, agent, started_at, utc_now(), notes)).lastrowid
        for f in fetches:
            sha = store_object(f["content"]) if f["status"] == 200 else None
            conn.execute("INSERT INTO fetch (run_id, source_id, url, final_url, parent_url, depth, fetched_at, "
                         "http_status, content_type, etag, last_modified, sha256, size) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (run_id, SOURCE_ID, f["url"], f["url"], None if f["url"] in SEEDS else SOV_PAGE,
                          0 if f["url"] in SEEDS else 1, f["fetched_at"], f["status"],
                          f["headers"].get("content-type"), f["headers"].get("etag"),
                          f["headers"].get("last-modified"), sha, len(f["content"])))
    conn.close()
    return run_id


def save_pdf_text(pdf_sha):
    """pdftotext -layout of a saved PDF, saved as its own object; returns the text object's sha256."""
    text = subprocess.run(["pdftotext", "-layout", str(object_path(pdf_sha)), "-"], check=True,
                          capture_output=True, timeout=60).stdout
    return store_object(text)


def fetch():
    import requests
    started, fetches = utc_now(), []
    for url in FILES:
        t0 = time.monotonic()
        resp = requests.get(url, timeout=(5, 60), headers={"User-Agent": USER_AGENT})
        print(f"GET {url} -> {resp.status_code}, {len(resp.content)} bytes in "
              f"{(time.monotonic() - t0) * 1000:.0f} ms", flush=True)
        fetches.append({"url": url, "fetched_at": utc_now(), "status": resp.status_code,
                        "headers": {k.lower(): v for k, v in resp.headers.items()}, "content": resp.content})
        if resp.status_code != 200:
            raise SystemExit(f"{url}: HTTP {resp.status_code}")
    record_run(fetches, USER_AGENT, started)
    save_pdf_text(hashlib.sha256(fetches[1]["content"]).hexdigest())


# ---------- build ----------
def latest_fetch(url):
    conn = sqlite3.connect(CRAWL_DB)
    row = conn.execute("SELECT fetched_at, sha256, size FROM fetch WHERE url = ? AND http_status = 200 "
                       "AND sha256 IS NOT NULL ORDER BY fetched_at DESC, id DESC LIMIT 1", (url,)).fetchone()
    conn.close()
    if not row:
        raise BuildError(f"no saved copy of {url}: run `fetch` first")
    content = object_path(row[1]).read_bytes()
    if hashlib.sha256(content).hexdigest() != row[1] or len(content) != row[2]:
        raise BuildError(f"saved copy of {url} does not match its recorded sha256/size")
    return {"url": url, "fetched_at": row[0], "sha256": row[1], "size": row[2], "content": content}


def _norm(text):
    return " ".join(text.split())


ROW_RE = re.compile(r"^\s{0,12}(?P<num>\d{1,2})\s{2,}(?P<title>\S.*?)\s{2,}(?P<yes>\d{1,3}(?:,\d{3})*)\s+"
                    r"(?P<no>\d{1,3}(?:,\d{3})*)\s*$")
PCT_RE = re.compile(r"^\s+(?P<title>\S.*?)?\s{2,}(?P<yes>\d{1,3}\.\d)%\s+(?P<no>\d{1,3}\.\d)%\s*$")
CONT_RE = re.compile(r"^\s{12,}(?P<title>\S.*?)\s*$")


def parse_declaration(text):
    """{number: {"name", "yes_votes", "no_votes", "yes_percent", "no_percent", "outcome"}} from the PDF's text."""
    if "NOVEMBER 3, 2026, GENERAL ELECTION" not in text or "OFFICIAL DECLARATION OF THE" not in text:
        raise BuildError("declaration: not the November 3, 2026 official declaration")
    out, outcome, current = {}, None, None
    for line in text.splitlines():
        if "were approved by voters" in line:
            outcome, current = "passed", None
            continue
        if "were defeated by voters" in line:
            outcome, current = "failed", None
            continue
        if not line.strip() or line.strip().startswith("Prop Number") or line.strip().isdigit():
            current = None if not line.strip() or line.strip().isdigit() else current
            continue
        m = ROW_RE.match(line)
        if m:
            if outcome is None:
                raise BuildError(f"declaration: row before any approved/defeated heading: {line!r}")
            number = m["num"]
            if number in out:
                raise BuildError(f"declaration: Prop {number} listed twice")
            current = out[number] = {"title_parts": [m["title"]], "yes_votes": int(m["yes"].replace(",", "")),
                                     "no_votes": int(m["no"].replace(",", "")), "outcome": outcome}
            continue
        m = PCT_RE.match(line)
        if m and current is not None and "yes_percent" not in current:
            if m["title"]:
                current["title_parts"].append(m["title"])
            current["yes_percent"], current["no_percent"] = m["yes"], m["no"]
            continue
        m = CONT_RE.match(line)
        if m and current is not None and "yes_percent" in current:
            current["title_parts"].append(m["title"])
            continue
        if line.strip() in ("NOVEMBER 3, 2026, GENERAL ELECTION", "OFFICIAL DECLARATION OF THE",
                            "VOTE RESULTS ON STATE BALLOT MEASURES"):
            continue
        raise BuildError(f"declaration: unexpected line {line!r}")
    for number, r in out.items():
        if "yes_percent" not in r:
            raise BuildError(f"declaration: Prop {number} has no percentages")
        r["name"] = _norm(" ".join(r.pop("title_parts")))
    return out


XL = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def xlsx_rows(content):
    """[[cell text, ...], ...] of the first sheet, with the standard library only."""
    import io
    z = zipfile.ZipFile(io.BytesIO(content))
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(XL + "si"):
            shared.append("".join(t.text or "" for t in si.iter(XL + "t")))
    rows = []
    for row in ET.fromstring(z.read("xl/worksheets/sheet1.xml")).iter(XL + "row"):
        cells = {}
        for c in row.iter(XL + "c"):
            col = re.match(r"[A-Z]+", c.get("r")).group()
            idx = 0
            for ch in col:
                idx = idx * 26 + ord(ch) - 64
            v = c.find(XL + "v")
            if c.get("t") == "inlineStr":
                val = "".join(t.text or "" for t in c.iter(XL + "t"))
            elif v is None:
                val = ""
            elif c.get("t") == "s":
                val = shared[int(v.text)]
            else:
                val = v.text
            cells[idx - 1] = val
        rows.append([cells.get(i, "") for i in range(max(cells) + 1)] if cells else [])
    return rows


def parse_county_xlsx(content):
    """{number: {"name", "yes_votes", "no_votes", "yes_percent", "no_percent"}} from the State Totals rows."""
    rows = xlsx_rows(content)
    header, names = rows[0], rows[1]
    totals = [i for i, r in enumerate(rows) if r and r[0].strip() == "State Totals"]
    if len(totals) != 1:
        raise BuildError("xlsx: expected one State Totals row")
    counts, pcts = rows[totals[0]], rows[totals[0] + 1]
    if pcts[0].strip() != "Percent":
        raise BuildError("xlsx: no Percent row under State Totals")
    out = {}
    for col in range(1, len(header), 2):
        m = re.fullmatch(r"Proposition (\d{1,2})", header[col].strip())
        if not m:
            if header[col].strip():
                raise BuildError(f"xlsx: unexpected header {header[col]!r}")
            continue
        if (rows[2][col], rows[2][col + 1]) != ("Yes", "No"):
            raise BuildError(f"xlsx: Prop {m[1]} columns are not Yes, No")
        out[m[1]] = {"name": _norm(names[col]), "yes_votes": int(counts[col]), "no_votes": int(counts[col + 1]),
                     "yes_percent": f"{float(pcts[col]) * 100:.1f}", "no_percent": f"{float(pcts[col + 1]) * 100:.1f}"}
    return out


def official_titles():
    return {m["number"]: m["title"]["text"] for m in json.loads(MEASURES.read_text())["measures"]
            if m["id"].startswith("prop-")}


def check_measure(number, r, title):
    """The rules the results service also applies when loading the file; raises BuildError."""
    if not feed.name_matches(r["name"], title):
        raise BuildError(f"Prop {number}: name {r['name']!r} does not start with its official title {title!r}")
    yes, no = r["yes_votes"], r["no_votes"]
    total = yes + no
    if not total or yes == no:
        raise BuildError(f"Prop {number}: no votes, or a tie")
    if abs(float(r["yes_percent"]) - 100 * yes / total) > 0.06 or abs(float(r["no_percent"]) - 100 * no / total) > 0.06:
        raise BuildError(f"Prop {number}: percentages do not match the counts")
    if round(float(r["yes_percent"]) + float(r["no_percent"]), 1) != 100.0:
        raise BuildError(f"Prop {number}: percentages do not add up to 100")
    if r["outcome"] != ("passed" if yes > no else "failed"):
        raise BuildError(f"Prop {number}: outcome {r['outcome']!r} disagrees with YES {yes:,} / NO {no:,}")


DATE_LINE_RE = re.compile(r"^(?P<month>[A-Z][a-z]+) (?P<day>\d{1,2}), (?P<year>\d{4})$")
CERTIFIED_RE = re.compile(r"has certified the results of the California November 3, 2026,? General Election",
                          re.IGNORECASE)


def parse_certification(text):
    """The date of the Secretary of State's certification announcement, as "YYYY-MM-DD".

    The press release (its HTML converted to text) must say it certified the results of the November 3, 2026
    General Election, and carry exactly one date line, right after "FOR IMMEDIATE RELEASE".
    """
    lines = [" ".join(line.replace("\ufeff", "").split()) for line in text.splitlines()]
    lines = [line for line in lines if line]
    if not any(CERTIFIED_RE.search(line) for line in lines):
        raise BuildError("announcement: no sentence certifying the November 3, 2026 General Election")
    dates = [i for i, line in enumerate(lines) if DATE_LINE_RE.match(line)]
    if len(dates) != 1:
        raise BuildError(f"announcement: expected one date line, found {len(dates)}")
    i = dates[0]
    if i == 0 or lines[i - 1] != "FOR IMMEDIATE RELEASE":
        raise BuildError("announcement: the date line does not follow FOR IMMEDIATE RELEASE")
    try:
        day = dt.datetime.strptime(lines[i], "%B %d, %Y").date()
    except ValueError as exc:
        raise BuildError(f"announcement: unexpected date {lines[i]!r}") from exc
    if day <= dt.date.fromisoformat(ELECTION_DATE):
        raise BuildError(f"announcement: date {day} is not after the election")
    return day.isoformat()


def build():
    page = latest_fetch(SOV_PAGE)
    announcement = latest_fetch(CERTIFICATION_URL)
    certified_on = parse_certification(html_to_text(announcement["content"].decode("utf-8")))
    decl = latest_fetch(DECLARATION_URL)
    county = latest_fetch(COUNTY_XLSX_URL)
    text_path = declaration_text(decl["sha256"], recheck="--check-pdf-text" in sys.argv)
    declared = parse_declaration(text_path.read_text(encoding="utf-8"))
    totals = parse_county_xlsx(county["content"])
    titles = official_titles()

    if set(declared) != set(titles):
        raise BuildError(f"declaration lists {sorted(declared, key=int)}, the ballot has {sorted(titles, key=int)}")
    if set(totals) != set(titles):
        raise BuildError(f"xlsx lists {sorted(totals, key=int)}, the ballot has {sorted(titles, key=int)}")
    measures = {}
    for number in sorted(titles, key=int):
        d, t = declared[number], totals[number]
        for key in ("name", "yes_votes", "no_votes", "yes_percent", "no_percent"):
            if d[key] != t[key]:
                raise BuildError(f"Prop {number}: declaration {key} {d[key]!r} != xlsx State Totals {t[key]!r}")
        check_measure(number, d, titles[number])
        measures[number] = {"number": number, "name": d["name"], "yes_votes": d["yes_votes"],
                            "no_votes": d["no_votes"], "yes_percent": d["yes_percent"],
                            "no_percent": d["no_percent"], "outcome": d["outcome"]}

    def src(f, label, **extra):
        return dict({"url": f["url"], "label": label, "fetched_at": f["fetched_at"], "sha256": f["sha256"],
                     "size": f["size"], "snapshot": str(object_path(f["sha256"]).relative_to(config.ROOT))}, **extra)

    data = {
        "election_date": ELECTION_DATE,
        "status": "certified",
        "certified_on": certified_on,
        "source_name": feed.SOURCE_NAME,
        "source_page": SOV_PAGE,
        "source_url": DECLARATION_URL,
        "certification_url": CERTIFICATION_URL,
        "fetched_at": decl["fetched_at"],
        "sources": [
            src(page, "Statement of Vote, November 3, 2026, General Election"),
            src(announcement, "Certification announcement (press release; the certification date)"),
            src(decl, "Official Declaration of the Vote Results on State Ballot Measures (counts, percentages, "
                      "approved/defeated)", text_snapshot=str(text_path.relative_to(config.ROOT)),
                snapshot_kind="pdf-text"),
            src(county, "State Ballot Measures by County (State Totals row, cross-check)"),
        ],
        "measures": measures,
    }
    OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {OUT}: {len(measures)} propositions, "
          f"{sum(m['outcome'] == 'passed' for m in measures.values())} passed, "
          f"{sum(m['outcome'] == 'failed' for m in measures.values())} failed")


def declaration_text(pdf_sha, recheck=False):
    """The saved text reading of the declaration PDF (the convention for PDFs: raw object + text object).

    Taken from the existing results file when it records a reading of this same PDF (no PDF reader needed);
    otherwise, or with --check-pdf-text, made with pdftotext -layout and saved (and then compared).
    """
    known = None
    if OUT.exists():
        for s in json.loads(OUT.read_text()).get("sources", []):
            if s.get("sha256") == pdf_sha and s.get("text_snapshot"):
                known = config.ROOT / s["text_snapshot"]
    if known is not None and not recheck:
        return known
    fresh = object_path(save_pdf_text(pdf_sha))
    if known is not None and known != fresh:
        raise BuildError("the saved declaration text is not pdftotext's reading of the saved PDF")
    return fresh


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("step", nargs="?", choices=["fetch", "build"], default="build")
    parser.add_argument("--check-pdf-text", action="store_true",
                        help="also re-extract the PDF's text with pdftotext and compare it with the saved text")
    args = parser.parse_args()
    try:
        fetch() if args.step == "fetch" else build()
    except BuildError as exc:
        raise SystemExit(f"build failed, nothing written: {exc}")
