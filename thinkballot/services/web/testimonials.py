"""Testimonials: what a published "kind words" credit looks like, and the operator's approval tool.

Nothing is published without the operator seeing a preview first. Approval only accepts the original text or a
trim of it (words removed, none added or reordered), and only with the confirmation code the preview printed
for exactly that text. Run as a script on the server:

    python -m thinkballot.services.web.testimonials --db PATH {list [days] | approve ID [--text T] [--confirm CODE]
                                                               | unpublish ID | delete ID | export}
"""

import argparse
import hashlib
import re
import sys
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from ... import config
from . import feedback
from .i18n import PACIFIC, SPANISH_MONTHS

LANGS = ("en", "es", "zh")

ROLE_NAMES = {
    "reader": {"en": "Reader", "es": "Lector", "zh": "讀者"},
    "first_time": {"en": "First-time voter", "es": "Votante por primera vez", "zh": "首次投票者"},
    "voter": {"en": "Voter", "es": "Votante", "zh": "選民"},
    "student": {"en": "Student", "es": "Estudiante", "zh": "學生"},
    "parent": {"en": "Parent", "es": "Madre o padre", "zh": "家長"},
    "teacher": {"en": "Teacher", "es": "Docente", "zh": "教師"},
    "journalist": {"en": "Journalist", "es": "Periodista", "zh": "記者"},
}
ENGLISH_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
                  "October", "November", "December"]

TOKEN = re.compile(r"[㐀-鿿豈-﫿　-〿＀-￯]|\w+|[^\w\s]")


def credit(role, city, created_iso, lang):
    """The line shown under a published testimonial. The month is the month of `created` in Pacific time."""
    names = ROLE_NAMES.get(role) or ROLE_NAMES["reader"]  # "none", "other" and anything unknown show as Reader
    p = datetime.fromisoformat(created_iso).astimezone(PACIFIC)
    if lang == "es":
        month = f"{SPANISH_MONTHS[p.month - 1]} de {p.year}"
    elif lang == "zh":
        month = f"{p.year}年{p.month}月"
    else:
        lang, month = "en", f"{ENGLISH_MONTHS[p.month - 1]} {p.year}"
    who = names[lang]
    if city:
        who += ("，" if lang == "zh" else ", ") + city
    return f"— {who} · {month}"


NEGATIONS = {"not", "no", "never", "nothing", "nobody", "none", "neither", "nor", "without",  # English
             "nunca", "nada", "ni", "tampoco", "jamás", "sin", "ningún", "ninguna", "ninguno"}  # Spanish (and "no")
NEGATION_CHARS = "不沒没別别未無无非莫"  # Chinese
NT = re.compile(r"n['’]t\b")  # didn't, don't, can't ...


def _negations(text):
    low = text.lower()
    counts = Counter(w for w in re.findall(r"\w+", low) if w in NEGATIONS)
    counts.update(ch for ch in low if ch in NEGATION_CHARS)
    counts["n't"] = len(NT.findall(low))
    return counts


def is_trim(original, trimmed):
    """True when `trimmed` is the original with words removed: an ordered subsequence of its tokens, that
    keeps every negation, so a trim can't reverse the meaning ("did not like" must not become "did like")."""
    kept = _negations(trimmed)
    if any(kept[k] < n for k, n in _negations(original).items()):
        return False
    want = [t for t in TOKEN.findall(trimmed.replace("...", "…")) if t != "…"]
    have = iter(TOKEN.findall(original))
    return bool(want) and all(any(t == h for h in have) for t in want)


def confirm_code(fid, text):
    return hashlib.sha256(f"{fid}\n{text}".encode()).hexdigest()[:8]


def safe(s):
    """Show characters that aren't printable (except newline) as their escape, so nothing drives the terminal."""
    return "".join(ch if ch.isprintable() or ch == "\n" else repr(ch)[1:-1] for ch in s)


def _row(conn, fid):
    row = conn.execute("SELECT id, created, kind, message, role, city, lang, consent, over13, status "
                       "FROM feedback WHERE id = ?", (fid,)).fetchone()
    if row is None:
        raise ValueError(f"No feedback with id {fid}.")
    return row


def _check(row, text):
    """The text that would be published, or ValueError saying why it can't be."""
    _, _, kind, message, _, _, _, consent, over13, status = row
    if kind != "kind_words":
        raise ValueError("Only kind words can be published.")
    if not (consent and over13):
        raise ValueError("The writer did not give consent and confirm being 13 or older.")
    if status != "new":
        raise ValueError(f"This feedback is already {status}.")
    text = message if text is None else text.strip()
    if text != message and not is_trim(message, text):
        raise ValueError("The text is not a trim of the original: words may be removed, not added or reordered.")
    return text


def preview(fid, text):
    """Printable preview of what would be published, with the code that approves exactly this text."""
    with closing(feedback.connect()) as conn:
        row = _row(conn, fid)
    text = _check(row, text)
    _, created, _, _, role, city, _, _, _, _ = row
    original = row[3]
    lines = [f"Preview of feedback {fid}:", "", f"Original: {safe(original)}", f"Publishing: {safe(text)}", ""]
    lines += [f"{lang}: {credit(role, city, created, lang)}" for lang in LANGS]
    lines += ["", "Once published, it can't be withdrawn by the writer.",
              f"To publish exactly this text, repeat the command with: --confirm {confirm_code(fid, text)}"]
    return "\n".join(lines)


def approve(fid, text, code):
    with closing(feedback.connect()) as conn:
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = _row(conn, fid)
            text = _check(row, text)
            if code != confirm_code(fid, text):
                raise ValueError("The confirmation code does not match this text. Preview it again.")
            conn.execute("UPDATE feedback SET status = 'approved', approved_text = ?, approved_at = ? WHERE id = ?",
                         (text, datetime.now(timezone.utc).isoformat(timespec="seconds"), fid))
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise


def approved(limit=6):
    with closing(feedback.connect()) as conn:
        rows = conn.execute("SELECT approved_text, lang, role, city, created FROM feedback "
                            "WHERE status = 'approved' ORDER BY approved_at DESC, id DESC LIMIT ?", (limit,))
        return [dict(zip(("text", "lang", "role", "city", "created"), r)) for r in rows]


def unpublish(fid):
    """Remove a published testimonial: the row is deleted, so a repeated approve cannot bring it back."""
    with closing(feedback.connect()) as conn, conn:
        cur = conn.execute("DELETE FROM feedback WHERE id = ? AND status = 'approved'", (fid,))
        if cur.rowcount == 0:
            exists = conn.execute("SELECT 1 FROM feedback WHERE id = ?", (fid,)).fetchone()
            raise ValueError(f"Feedback {fid} is not published." if exists else f"No feedback with id {fid}.")


def delete(fid):
    with closing(feedback.connect()) as conn, conn:
        cur = conn.execute("DELETE FROM feedback WHERE id = ?", (fid,))
        if cur.rowcount == 0:
            raise ValueError(f"No feedback with id {fid}.")


def export():
    """Approved testimonials as plain text, each with its credit in its own language, never with an email."""
    with closing(feedback.connect()) as conn:
        rows = conn.execute("SELECT approved_text, lang, role, city, created FROM feedback "
                            "WHERE status = 'approved' ORDER BY approved_at DESC, id DESC").fetchall()
    return "\n\n".join(f"{safe(text)}\n{safe(credit(role, city, created, lang))}"
                        for text, lang, role, city, created in rows)


def _published():
    with closing(feedback.connect()) as conn:
        rows = conn.execute("SELECT id, approved_at, lang, approved_text FROM feedback "
                            "WHERE status = 'approved' ORDER BY approved_at DESC, id DESC").fetchall()
    print(f"{len(rows)} published")
    for fid, approved_at, lang, text in rows:
        print(f"\n--- #{fid}  {approved_at}  [{lang}]")
        print(safe(text))


def _list(days):
    since = (datetime.now(timezone.utc).timestamp() - days * 86400)
    since = datetime.fromtimestamp(since, timezone.utc).isoformat(timespec="seconds")
    with closing(feedback.connect()) as conn:
        rows = conn.execute("SELECT id, created, kind, lang, page, role, city, contact, consent, over13, message "
                            "FROM feedback WHERE status = 'new' AND created >= ? ORDER BY created DESC, id DESC",
                            (since,)).fetchall()
        helped = conn.execute("SELECT COALESCE(SUM(yes), 0), COALESCE(SUM(no), 0) FROM helped").fetchone()
    print(f"{len(rows)} new feedback in the last {days} day(s)")
    for fid, created, kind, lang, page, role, city, contact, consent, over13, message in rows:
        publish = "may publish" if consent and over13 else "no consent"
        print(f"\n--- #{fid}  {created}  {kind.upper()}  [{lang}]  page={safe(page) or '-'}  role={safe(role)}  "
              f"city={safe(city) or '-'}  contact={safe(contact) or '-'}  {publish}")
        print(safe(message))
    print(f"\nDid ThinkBallot help? yes {helped[0]}, no {helped[1]}")


def main(argv):
    ap = argparse.ArgumentParser(prog="testimonials")
    ap.add_argument("--db", required=True)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list")
    p.add_argument("days", nargs="?", type=int, default=30)
    p = sub.add_parser("approve")
    p.add_argument("id", type=int)
    p.add_argument("--text")
    p.add_argument("--confirm")
    for name in ("unpublish", "delete"):
        sub.add_parser(name).add_argument("id", type=int)
    sub.add_parser("export")
    sub.add_parser("published")
    args = ap.parse_args(argv)
    if not Path(args.db).is_file():
        print(f"Refused: no database at {args.db}.", file=sys.stderr)
        return 1
    config.PROBLEM_REPORTS_DB_PATH = Path(args.db)

    try:
        if args.cmd == "list":
            _list(args.days)
        elif args.cmd == "approve":
            if args.confirm is None:
                print(preview(args.id, args.text))
            else:
                approve(args.id, args.text, args.confirm)
                print(f"Published feedback {args.id}.")
        elif args.cmd == "unpublish":
            unpublish(args.id)
            print(f"Unpublished feedback {args.id}.")
        elif args.cmd == "delete":
            delete(args.id)
            print(f"Deleted feedback {args.id}.")
        elif args.cmd == "published":
            _published()
        else:
            print(export())
    except ValueError as e:
        print(f"Refused: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
