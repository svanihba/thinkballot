"""Feedback sent from the Feedback page, kept in the same private SQLite file as problem reports.

Unlike problem reports, feedback rows are never deleted automatically. The "Did ThinkBallot help you?" answers
are kept as daily counts only, with nothing that identifies who answered.
"""

import re
import sqlite3
import threading
import unicodedata
from contextlib import closing
from datetime import datetime, timedelta, timezone

from . import reports

KINDS = ("idea", "complaint", "kind_words", "one_sided", "hard", "translation")
ROLES = ("none", "first_time", "voter", "student", "parent", "teacher", "journalist", "other")
PAGE_KINDS = ("one_sided", "hard", "translation")
MESSAGE_MIN, MESSAGE_MAX, KIND_WORDS_MAX, CITY_MAX, CONTACT_MAX = 10, 1500, 500, 40, 200
PER_NETWORK_HOUR, SITEWIDE_HOUR, HELPED_PER_NETWORK_HOUR, HELPED_SITEWIDE_HOUR = 5, 200, 20, 2000
DUPLICATE_MINUTES = 10

CONTACT_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")

_lock = threading.Lock()


def connect():
    conn = reports._connect()
    conn.execute("CREATE TABLE IF NOT EXISTS feedback (id INTEGER PRIMARY KEY, created TEXT NOT NULL, "
                 "kind TEXT NOT NULL, page TEXT NOT NULL, message TEXT NOT NULL, role TEXT NOT NULL, "
                 "contact TEXT NOT NULL, lang TEXT NOT NULL, consent INTEGER NOT NULL, over13 INTEGER NOT NULL, "
                 "city TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'new', approved_text TEXT, approved_at TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS helped (day TEXT NOT NULL, lang TEXT NOT NULL, "
                 "yes INTEGER NOT NULL DEFAULT 0, no INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(day, lang))")
    return conn


def _city_ok(city):
    if not unicodedata.category(city[0]).startswith("L"):
        return False
    return all(unicodedata.category(ch)[0] in "LM" or ch in " '-." for ch in city)


def validate(form):
    """Return (cleaned fields, English error text or None)."""
    errors = []
    kind = reports.clean(form.get("kind"))
    if kind not in KINDS:
        kind = "idea"
        errors.append("Please choose what kind of feedback this is.")
    role = reports.clean(form.get("role")) or "none"
    if role not in ROLES:
        role = "none"
        errors.append("Please choose one of the listed roles.")

    message = reports.clean(form.get("message"))
    limit = KIND_WORDS_MAX if kind == "kind_words" else MESSAGE_MAX
    if len(message) < MESSAGE_MIN:
        errors.append(f"Please write at least {MESSAGE_MIN} characters.")
    elif len(message) > limit:
        errors.append(f"Please keep it to {limit} characters or fewer.")

    contact = reports.clean(form.get("contact"))
    if len(contact) > CONTACT_MAX or (contact and not CONTACT_RE.fullmatch(contact)):
        errors.append("That doesn't look like an email address.")

    page = ""
    if kind in PAGE_KINDS:
        page = reports.clean(form.get("page"))[:reports.PAGE_MAX]
        if not reports.PAGE_RE.fullmatch(page):
            page = ""

    city, consent, over13 = "", False, False
    if kind == "kind_words":
        city = reports.clean(form.get("city"))
        if city and (len(city) > CITY_MAX or not _city_ok(city)):
            errors.append("Please use only letters, spaces, apostrophes, hyphens and periods in the city.")
        consent = bool(form.get("consent"))
        over13 = bool(form.get("over13"))
        if consent and not over13:
            errors.append("To let us publish your words, please confirm you're 13 or older — or untick the publishing box to send them privately.")

    fields = {"kind": kind, "page": page, "message": message, "role": role, "contact": contact,
              "city": city, "consent": consent, "over13": over13}
    return fields, (errors[0] if errors else None)


def save(fields, lang, now=None):
    """Return the new row id, or None when the same kind, message and language was already saved in the last
    10 minutes. The check and the insert are one transaction, so two server processes can't both save a double click."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    stamp = now.isoformat(timespec="seconds")
    since = (now - timedelta(minutes=DUPLICATE_MINUTES)).isoformat(timespec="seconds")
    with _lock, closing(connect()) as conn:
        conn.isolation_level = None  # we begin and end the transaction ourselves
        conn.execute("BEGIN IMMEDIATE")
        try:
            if conn.execute("SELECT 1 FROM feedback WHERE kind = ? AND message = ? AND lang = ? "
                            "AND created >= ? AND created <= ?",
                            (fields["kind"], fields["message"], lang, since, stamp)).fetchone():
                conn.execute("ROLLBACK")
                return None
            cur = conn.execute(
                "INSERT INTO feedback (created, kind, page, message, role, contact, lang, consent, over13, city) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (stamp, fields["kind"], fields["page"], fields["message"],
                 fields["role"], fields["contact"], lang, int(fields["consent"]), int(fields["over13"]),
                 fields["city"]))
            conn.execute("COMMIT")
            return cur.lastrowid
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise


def add_helped(answer, lang, now=None):
    if answer not in ("yes", "no"):
        raise ValueError("answer must be 'yes' or 'no'")
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    day = now.date().isoformat()
    with _lock, closing(connect()) as conn, conn:
        conn.execute("INSERT OR IGNORE INTO helped (day, lang) VALUES (?, ?)", (day, lang))
        conn.execute(f"UPDATE helped SET {answer} = {answer} + 1 WHERE day = ? AND lang = ?", (day, lang))
