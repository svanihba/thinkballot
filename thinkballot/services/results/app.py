"""results service: official statewide proposition results from the California Secretary of State.

No timers or background threads: a request for results fetches the official feed only when the last
attempt is more than five minutes old (one worker claims the attempt in SQLite, everyone else serves
the stored copy at once). The last good copy is kept in its own SQLite database in the writable state
directory, and is served with its own time when a later fetch fails or the feed changes format.
Results are fetched only from the polls closing on election day until feed.RESULTS_WINDOW_DAYS later.

Once the Secretary of State certifies the results, data/results_certified.json (built from the Statement of
Vote by scripts/build_results_certified.py) is served instead, with status "certified" and an outcome per
proposition, and the feed is no longer fetched. The file is checked on every load (this ballot's propositions,
counts, percentages and outcomes agree); a missing, malformed or disagreeing file falls back to the feed.
"""

import datetime as dt
import json
import logging
import sqlite3
import time
from pathlib import Path

import requests
from flask import jsonify

from ... import config
from ...servicekit import ServiceClient, ServiceError, make_service
from . import feed

log = logging.getLogger("thinkballot.results")

USER_AGENT = "ThinkBallotBot/0.1 (+https://www.thinkballot.com/about; nonpartisan voter guide)"
CONNECT_TIMEOUT, READ_TIMEOUT = 3.05, 8
ATTEMPTS, BACKOFF_SECONDS, DEADLINE_SECONDS = 3, 1.0, 20


class FetchError(Exception):
    pass


def http_fetch(url=feed.SOURCE_URL, sleep=time.sleep):
    """GET the official feed: per-request timeouts, retries with backoff, one log line per request."""
    started = time.monotonic()
    for attempt in range(1, ATTEMPTS + 1):
        t0 = time.monotonic()
        try:
            resp = requests.get(url, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT), stream=True,
                                headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            body = resp.raw.read(feed.MAX_BYTES + 1, decode_content=True)
            resp.close()
            log.info("results fetch %s attempt %d -> %s, %d bytes in %.0f ms", url, attempt, resp.status_code,
                     len(body), (time.monotonic() - t0) * 1000)
            if resp.status_code == 200:
                if not resp.headers.get("content-type", "").startswith("application/json"):
                    raise FetchError(f"content-type {resp.headers.get('content-type')!r}")
                return body
            if resp.status_code < 500 and resp.status_code != 429:
                raise FetchError(f"HTTP {resp.status_code}")  # retrying won't help
            error = f"HTTP {resp.status_code}"
        except requests.RequestException as exc:
            error = type(exc).__name__
            log.warning("results fetch %s attempt %d failed: %s in %.0f ms", url, attempt, error,
                        (time.monotonic() - t0) * 1000)
        delay = BACKOFF_SECONDS * 2 ** (attempt - 1)
        if attempt == ATTEMPTS or time.monotonic() - started + delay > DEADLINE_SECONDS:
            break
        sleep(delay)
    raise FetchError(error)


def fixture_fetch(path):
    """Preview only (TB_RESULTS_FIXTURE): read a recorded feed from disk instead of the network."""
    def fetch():
        log.info("results fetch fixture %s", path)
        return Path(path).read_bytes()
    return fetch


_catalog_cache = {"at": None, "value": None}


def ballot_catalog():
    """(election date, {number: official title}) for the statewide propositions, from the ballot service.

    Cached for five minutes: the official data changes only with a deploy.
    """
    if _catalog_cache["at"] is not None and time.monotonic() - _catalog_cache["at"] < 300:
        return _catalog_cache["value"]
    ballot = ServiceClient("ballot")
    election = ballot.get("/election")
    listing = ballot.get("/measures", level="state")
    if not election or not listing:
        raise ServiceError("ballot", "no election loaded")
    value = election["date"], {m["number"]: m["title"] for m in listing["measures"]}
    _catalog_cache.update(at=time.monotonic(), value=value)
    return value


# ---------- storage: the last good copy, and when the last attempt was made ----------
SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshot (
  id INTEGER PRIMARY KEY CHECK (id = 1),   -- only the last good copy
  election_date TEXT NOT NULL,
  fetched_at TEXT NOT NULL,                -- when ThinkBallot fetched it (UTC)
  results TEXT NOT NULL,                   -- parsed, validated results (JSON)
  raw TEXT NOT NULL                        -- the response exactly as received
);
CREATE TABLE IF NOT EXISTS attempt (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  at REAL NOT NULL,                        -- unix time of the last fetch attempt
  error TEXT
);
"""


def connect(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)
    conn.executescript(SCHEMA)
    return conn


def claim_attempt(conn, now_ts, max_age):
    """True for exactly one caller per max_age seconds, across threads and worker processes."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT at FROM attempt WHERE id = 1").fetchone()
        if row and now_ts - row[0] < max_age:
            conn.execute("ROLLBACK")
            return False
        conn.execute("INSERT INTO attempt (id, at, error) VALUES (1, ?, NULL) "
                     "ON CONFLICT(id) DO UPDATE SET at = excluded.at, error = NULL", (now_ts,))
        conn.execute("COMMIT")
        return True
    except Exception:
        conn.execute("ROLLBACK")
        raise


def refresh_if_stale(conn, fetch, election_date, titles, now, max_age=None, preview=False):
    """Fetch and store the feed if the last attempt is older than max_age. Never raises for feed problems.

    titles: {number: official title} of this election's statewide propositions.
    """
    max_age = config.RESULTS_MAX_AGE_SECONDS if max_age is None else max_age
    if not preview and not feed.in_window(now, election_date):
        return  # before the polls close (or long after): nothing to fetch
    if not claim_attempt(conn, now.timestamp(), max_age):
        return
    try:
        body = fetch()
        parsed = feed.parse(body, election_date, titles)
    except (FetchError, feed.FeedError, OSError) as exc:
        log.warning("results: keeping the last good copy: %s: %s", type(exc).__name__, exc)
        conn.execute("UPDATE attempt SET error = ? WHERE id = 1", (f"{type(exc).__name__}: {exc}"[:300],))
        return
    raw = body.decode("utf-8") if isinstance(body, bytes) else body
    fetched_at = now.astimezone(dt.timezone.utc).isoformat(timespec="seconds")
    conn.execute("INSERT INTO snapshot (id, election_date, fetched_at, results, raw) VALUES (1, ?, ?, ?, ?) "
                 "ON CONFLICT(id) DO UPDATE SET election_date = excluded.election_date, "
                 "fetched_at = excluded.fetched_at, results = excluded.results, raw = excluded.raw",
                 (election_date, fetched_at, json.dumps(parsed), raw))
    log.info("results: stored %d measures, as of %s", len(parsed["measures"]), parsed["as_of"])


def time_text(when):
    """"November 3, 2026, 9:45 p.m. PT" (the Secretary of State's own style)."""
    p = when.astimezone(feed.PACIFIC)
    hour = p.hour % 12 or 12
    return f"{p:%B} {p.day}, {p.year}, {hour}:{p:%M} {'a.m.' if p.hour < 12 else 'p.m.'} PT"


def current(conn, election_date, preview=False):
    """What voters see: the last good copy for this election, or {"available": False}."""
    row = conn.execute("SELECT election_date, fetched_at, results FROM snapshot WHERE id = 1").fetchone()
    if not row or row[0] != election_date:
        return {"available": False}
    parsed = json.loads(row[2])
    as_of = dt.datetime.fromisoformat(parsed["as_of"])
    measures = {}
    for number, r in parsed["measures"].items():
        measures[number] = dict(r, yes_bar=float(r["yes_percent"]), no_bar=float(r["no_percent"]))
    return {"available": True, "election_date": election_date,
            "status": "certified" if config.RESULTS_CERTIFIED else "unofficial",
            "as_of": parsed["as_of"], "as_of_text": time_text(as_of), "fetched_at": row[1],
            "reporting": parsed["reporting"], "measures": measures, "preview": preview,
            "source_name": feed.SOURCE_NAME, "source_url": feed.SOURCE_URL, "source_page": feed.SOURCE_PAGE}


# ---------- certified results: the Statement of Vote, committed as data ----------
class CertifiedError(ValueError):
    pass


def _check_certified_measure(number, m, title):
    """The same rules as scripts/build_results_certified.py: counts, percentages and outcome must agree."""
    if not isinstance(m, dict) or m.get("number") != number:
        raise CertifiedError(f"Prop {number}: entry is not for Prop {number}")
    if not isinstance(m.get("name"), str) or not feed.name_matches(m["name"], title):
        raise CertifiedError(f"Prop {number}: name does not match its official title")
    yes, no = m.get("yes_votes"), m.get("no_votes")
    if any(type(v) is not int or v < 0 for v in (yes, no)):
        raise CertifiedError(f"Prop {number}: counts are not whole numbers")
    yes_pct, no_pct = m.get("yes_percent"), m.get("no_percent")
    if any(not isinstance(v, str) or not feed.PERCENT_RE.match(v) for v in (yes_pct, no_pct)):
        raise CertifiedError(f"Prop {number}: percentages are not in the SoS format")
    total = yes + no
    if not total or yes == no:
        raise CertifiedError(f"Prop {number}: no votes, or a tie")
    if abs(float(yes_pct) - 100 * yes / total) > 0.06 or abs(float(no_pct) - 100 * no / total) > 0.06:
        raise CertifiedError(f"Prop {number}: percentages do not match the counts")
    if round(float(yes_pct) + float(no_pct), 1) != 100.0:
        raise CertifiedError(f"Prop {number}: percentages do not add up to 100")
    if m.get("outcome") not in ("passed", "failed"):
        raise CertifiedError(f"Prop {number}: unknown outcome {m.get('outcome')!r}")
    if m["outcome"] != ("passed" if yes > no else "failed"):  # all 14 are simple-majority measures
        raise CertifiedError(f"Prop {number}: outcome {m['outcome']!r} disagrees with the counts")


def load_certified_data(data, election_date, titles, today):
    """The certified results if they are valid and for this election, else None (logged; the feed is used).

    titles: {number: official title} of this election's statewide propositions; all of them must be present.
    today: the date in Pacific time; results are not shown as certified before their certification date.
    """
    if not isinstance(data, dict) or data.get("election_date") != election_date:
        if isinstance(data, dict) and isinstance(data.get("election_date"), str):
            log.info("results: certified results file is for %s, not %s: ignored", data["election_date"],
                     election_date)
            return None
        log.warning("results: certified results file rejected: not a results object for an election")
        return None
    try:
        if data.get("status") != "certified":
            raise CertifiedError(f"status {data.get('status')!r}")
        try:
            certified_on = dt.date.fromisoformat(data.get("certified_on"))
        except (TypeError, ValueError) as exc:
            raise CertifiedError(f"certified_on {data.get('certified_on')!r}") from exc
        if certified_on <= dt.date.fromisoformat(election_date):
            raise CertifiedError("certified_on is not after election day")
        if today < certified_on:
            raise CertifiedError(f"certified_on {certified_on} is after today ({today})")
        for key in ("source_name", "source_page", "source_url", "certification_url"):
            if not isinstance(data.get(key), str) or not data[key]:
                raise CertifiedError(f"no {key}")
        measures = data.get("measures")
        if not isinstance(measures, dict) or set(measures) != set(titles):
            raise CertifiedError(f"propositions {sorted(measures or [], key=str)} are not this ballot's "
                                 f"{sorted(titles, key=str)}")
        for number in titles:
            _check_certified_measure(number, measures[number], titles[number])
    except CertifiedError as exc:
        log.warning("results: certified results file rejected: %s", exc)
        return None
    return data


def load_certified(path, election_date, titles, today):
    """load_certified_data for a file; a missing file is normal (before certification), quietly None."""
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        log.warning("results: certified results file rejected: %s", exc)
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        log.warning("results: certified results file rejected: not JSON")
        return None
    return load_certified_data(data, election_date, titles, today)


def date_text(day):
    """"December 11, 2026"."""
    return f"{day:%B} {day.day}, {day.year}"


def certified_view(data):
    """What voters see once the results are certified: the Statement of Vote's numbers and outcomes."""
    day = dt.date.fromisoformat(data["certified_on"])
    as_of = dt.datetime.combine(day, dt.time(0, 0), tzinfo=feed.PACIFIC)  # a date; midnight Pacific keeps it
    measures = {}
    for number, m in data["measures"].items():
        measures[number] = {"number": number, "name": m["name"], "yes_votes": m["yes_votes"],
                            "no_votes": m["no_votes"], "yes_percent": m["yes_percent"],
                            "no_percent": m["no_percent"], "yes_bar": float(m["yes_percent"]),
                            "no_bar": float(m["no_percent"]), "outcome": m["outcome"]}
    return {"available": True, "election_date": data["election_date"], "status": "certified",
            "certified_on": data["certified_on"], "certified_text": date_text(day),
            "as_of": as_of.isoformat(), "as_of_text": date_text(day), "fetched_at": data.get("fetched_at"),
            "reporting": None, "measures": measures, "preview": False,
            "source_name": data["source_name"], "source_url": data["source_url"],
            "source_page": data["source_page"], "certification_url": data["certification_url"]}


def create_app(db_path=None, fetch=None, catalog=None, clock=None, certified_path=None):
    app = make_service("results")
    preview = bool(config.RESULTS_FIXTURE) and fetch is None
    fetch = fetch or (fixture_fetch(config.RESULTS_FIXTURE) if preview else http_fetch)
    catalog = catalog or ballot_catalog
    clock = clock or (lambda: dt.datetime.now(dt.timezone.utc))
    path = Path(db_path or config.RESULTS_DB_PATH)
    if preview:  # test data never lands in the real results database
        path = path.with_name("results-preview.sqlite3")
        log.warning("results: PREVIEW MODE, serving test data from %s", config.RESULTS_FIXTURE)

    @app.get("/results")
    def results():
        try:
            election_date, titles = catalog()
        except ServiceError as exc:
            log.warning("results: ballot data unavailable: %s", exc)
            return jsonify(available=False)
        if not preview:  # once certified, the Statement of Vote is served and the feed is never fetched
            data = load_certified(certified_path or config.RESULTS_CERTIFIED_PATH, election_date, titles,
                                  clock().astimezone(feed.PACIFIC).date())
            if data is not None:
                return jsonify(certified_view(data))
        conn = connect(path)
        try:
            refresh_if_stale(conn, fetch, election_date, titles, clock(), preview=preview)
            return jsonify(current(conn, election_date, preview=preview))
        finally:
            conn.close()

    return app
