"""Testimonial rules and the approval tool."""

import pytest

from thinkballot import config
from thinkballot.services.web import feedback, testimonials


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROBLEM_REPORTS_DB_PATH", tmp_path / "reports.sqlite3")


def make(message="I finally understood Prop 3. Thanks!", consent=True, over13=True, kind="kind_words",
         role="first_time", city="San Jose", contact="a@example.com"):
    fields = {"kind": kind, "page": "", "message": message, "role": role, "contact": contact,
              "city": city, "consent": consent, "over13": over13}
    return feedback.save(fields, "en")


def status(fid):
    from contextlib import closing
    with closing(feedback.connect()) as conn:
        return conn.execute("SELECT status FROM feedback WHERE id = ?", (fid,)).fetchone()[0]


CREATED = "2026-11-20T18:00:00+00:00"


@pytest.mark.parametrize("lang,expected", [
    ("en", "— First-time voter, San Jose · November 2026"),
    ("es", "— Votante por primera vez, San Jose · noviembre de 2026"),
    ("zh", "— 首次投票者，San Jose · 2026年11月"),
])
def test_credit_three_languages(lang, expected):
    assert testimonials.credit("first_time", "San Jose", CREATED, lang) == expected


def test_credit_without_city():
    assert testimonials.credit("first_time", "", CREATED, "en") == "— First-time voter · November 2026"
    assert testimonials.credit("first_time", "", CREATED, "es") == "— Votante por primera vez · noviembre de 2026"
    assert testimonials.credit("first_time", "", CREATED, "zh") == "— 首次投票者 · 2026年11月"


@pytest.mark.parametrize("role", ["none", "other", "mystery"])
def test_none_other_and_unknown_show_as_reader(role):
    assert testimonials.credit(role, "", CREATED, "en") == "— Reader · November 2026"
    assert testimonials.credit(role, "", CREATED, "es") == "— Lector · noviembre de 2026"
    assert testimonials.credit(role, "", CREATED, "zh") == "— 讀者 · 2026年11月"


def test_explicit_voter_role_shows_voter():
    assert testimonials.credit("voter", "", CREATED, "en") == "— Voter · November 2026"
    assert testimonials.credit("voter", "", CREATED, "zh") == "— 選民 · 2026年11月"


def test_credit_month_is_pacific():
    assert testimonials.credit("voter", "", "2026-12-01T05:00:00+00:00", "en") == "— Voter · November 2026"


@pytest.mark.parametrize("original,trimmed,ok", [
    ("I finally understood Prop 3. Thanks!", "I finally understood Prop 3.", True),
    ("I finally understood Prop 3. Thanks!", "I understood Prop 3.", True),
    ("I finally understood Prop 3. Thanks!", "I misunderstood Prop 3.", False),
    ("I finally understood Prop 3. Thanks!", "Prop 3 I understood", False),
    ("這個網站很清楚，謝謝！", "這個網站很清楚", True),
    ("這個網站很清楚", "這個網站不清楚", False),
    ("a b c", "a … c", True),
    ("a b c", "a ... c", True),
    ("a b", "", False),
    ("I did not like it", "I did like it", False),
    ("I didn't like it", "I did like it", False),
    ("I didn\u2019t like it", "I did like it", False),
    ("No me gustó", "me gustó", False),
    ("我不喜歡", "我喜歡", False),
    ("It was clear. I did not like the color.", "It was clear.", False),
    ("I did not like it. Thanks for the clear pages.", "I did not like it.", True),
    ("Great site, but I never felt lost. Thanks", "I never felt lost.", True),
])
def test_is_trim(original, trimmed, ok):
    assert testimonials.is_trim(original, trimmed) is ok


def test_approve_needs_consent_and_over13():
    for kw in ({"consent": False, "over13": False}, {"consent": True, "over13": False}):
        fid = make(message="Clear and fair, thank you! " + str(kw), **kw)
        text = None
        code = testimonials.confirm_code(fid, feedback_message(fid))
        with pytest.raises(ValueError):
            testimonials.approve(fid, text, code)
        assert status(fid) == "new"


def test_approve_only_kind_words():
    fid = make(kind="idea", consent=False, over13=False)
    with pytest.raises(ValueError):
        testimonials.approve(fid, None, testimonials.confirm_code(fid, feedback_message(fid)))


def feedback_message(fid):
    from contextlib import closing
    with closing(feedback.connect()) as conn:
        return conn.execute("SELECT message FROM feedback WHERE id = ?", (fid,)).fetchone()[0]


def test_approve_refuses_wrong_or_stale_code():
    fid = make()
    code_a = testimonials.confirm_code(fid, "I finally understood Prop 3.")
    with pytest.raises(ValueError):
        testimonials.approve(fid, "I understood Prop 3.", code_a)
    with pytest.raises(ValueError):
        testimonials.approve(fid, None, "00000000")
    assert status(fid) == "new"


def test_approve_refuses_reworded_text():
    fid = make()
    text = "I misunderstood Prop 3."
    with pytest.raises(ValueError):
        testimonials.approve(fid, text, testimonials.confirm_code(fid, text))
    assert status(fid) == "new"


def test_approve_unknown_row():
    with pytest.raises(ValueError):
        testimonials.approve(999, None, "00000000")


def test_confirm_code_format():
    import hashlib
    assert testimonials.confirm_code(3, "hi there") == hashlib.sha256(b"3\nhi there").hexdigest()[:8]


def test_preview_saves_nothing_and_shows_three_credits():
    fid = make()
    text = "I finally understood Prop 3."
    out = testimonials.preview(fid, text)
    assert testimonials.confirm_code(fid, text) in out
    for lang in ("en", "es", "zh"):
        assert testimonials.credit("first_time", "San Jose", feedback_created(fid), lang) in out
    assert text in out
    assert status(fid) == "new"


def feedback_created(fid):
    from contextlib import closing
    with closing(feedback.connect()) as conn:
        return conn.execute("SELECT created FROM feedback WHERE id = ?", (fid,)).fetchone()[0]


def test_preview_refuses_reworded_text():
    fid = make()
    with pytest.raises(ValueError):
        testimonials.preview(fid, "Totally different words here")


def test_approve_publishes_exactly_previewed_text():
    fid = make()
    text = "I finally understood Prop 3."
    testimonials.approve(fid, text, testimonials.confirm_code(fid, text))
    got = testimonials.approved()
    assert got[0]["text"] == text and status(fid) == "approved"
    assert set(got[0]) == {"text", "lang", "role", "city", "created"}


def test_approved_newest_first_and_limit():
    ids = [make(message=f"Clear and fair, thank you number {i}!") for i in range(3)]
    for i in ids:
        m = feedback_message(i)
        testimonials.approve(i, None, testimonials.confirm_code(i, m))
    # make approval times distinct and ordered
    from contextlib import closing
    with closing(feedback.connect()) as conn, conn:
        for n, i in enumerate(ids):
            conn.execute("UPDATE feedback SET approved_at = ? WHERE id = ?", (f"2026-12-0{n + 1}T00:00:00+00:00", i))
    got = testimonials.approved(limit=2)
    assert [g["text"] for g in got] == ["Clear and fair, thank you number 2!", "Clear and fair, thank you number 1!"]


def test_unpublish_and_delete_remove_the_row():
    a, b = make(), make(message="Another kind note, thank you!")
    for i in (a, b):
        m = feedback_message(i)
        testimonials.approve(i, None, testimonials.confirm_code(i, m))
    testimonials.unpublish(a)
    from contextlib import closing
    with closing(feedback.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM feedback WHERE id = ?", (a,)).fetchone()[0] == 0
    assert [t["text"] for t in testimonials.approved()] == ["Another kind note, thank you!"]
    testimonials.delete(b)
    assert testimonials.approved() == []
    from contextlib import closing
    with closing(feedback.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM feedback WHERE id = ?", (b,)).fetchone()[0] == 0


def test_export_has_no_emails():
    fid = make()
    m = feedback_message(fid)
    testimonials.approve(fid, None, testimonials.confirm_code(fid, m))
    out = testimonials.export()
    assert "@" not in out and "example.com" not in out
    assert out == m + "\n— First-time voter, San Jose · " + out.rsplit("· ", 1)[1]


def test_list_escapes_control_characters(capsys):
    make(message="bad \x1b[31m red text here", kind="idea", consent=False, over13=False)
    assert testimonials.main(["--db", str(config.PROBLEM_REPORTS_DB_PATH), "list"]) == 0
    out = capsys.readouterr().out
    assert "\\x1b[31m" in out and "\x1b" not in out


def test_cli_round_trip(capsys):
    fid = make()
    path = str(config.PROBLEM_REPORTS_DB_PATH)
    assert testimonials.main(["--db", path, "approve", str(fid)]) == 0
    out = capsys.readouterr().out
    code = testimonials.confirm_code(fid, feedback_message(fid))
    assert code in out and status(fid) == "new"
    assert testimonials.main(["--db", path, "approve", str(fid), "--confirm", code]) == 0
    assert status(fid) == "approved"
    assert testimonials.main(["--db", path, "approve", str(fid), "--confirm", "bad"]) == 1


def test_cli_refusal_returns_1(capsys):
    fid = make(consent=False, over13=False)
    assert testimonials.main(["--db", str(config.PROBLEM_REPORTS_DB_PATH), "approve", str(fid)]) == 1


def test_preview_shows_original_and_published_text():
    fid = make()
    out = testimonials.preview(fid, "I understood Prop 3.")
    assert "Original: I finally understood Prop 3. Thanks!" in out
    assert "Publishing: I understood Prop 3." in out


def test_export_has_credit_in_own_language_and_escapes():
    fid = feedback.save({"kind": "kind_words", "page": "", "message": "這個網站很清楚\u009b，謝謝！",
                         "role": "first_time", "contact": "a@example.com", "city": "San Jose",
                         "consent": True, "over13": True}, "zh")
    testimonials.approve(fid, None, testimonials.confirm_code(fid, feedback_message(fid)))
    out = testimonials.export()
    assert "— 首次投票者，San Jose · 2026年" in out
    assert "@" not in out and "\u009b" not in out and "\\x9b" in out


def test_unpublish_refuses_a_row_that_is_not_published(capsys):
    fid = make()
    with pytest.raises(ValueError, match="not published"):
        testimonials.unpublish(fid)
    assert status(fid) == "new"
    assert testimonials.main(["--db", str(config.PROBLEM_REPORTS_DB_PATH), "unpublish", str(fid)]) == 1
    assert "Refused" in capsys.readouterr().err


def test_published_command_lists_ids_and_text_without_emails(capsys):
    fid = make(message="Plain kind \x1b[31m words here, thanks!")
    other = make(message="Never approved kind words, thanks!")
    testimonials.approve(fid, None, testimonials.confirm_code(fid, feedback_message(fid)))
    assert testimonials.main(["--db", str(config.PROBLEM_REPORTS_DB_PATH), "published"]) == 0
    out = capsys.readouterr().out
    assert f"#{fid}" in out and f"#{other}" not in out and "[en]" in out and "words here, thanks!" in out
    assert "@" not in out and "example.com" not in out and "\x1b" not in out


def test_unpublish_delete_unknown_id():
    with pytest.raises(ValueError):
        testimonials.unpublish(999)
    with pytest.raises(ValueError):
        testimonials.delete(999)


def test_cli_refuses_missing_db(tmp_path, capsys):
    missing = tmp_path / "nope.sqlite3"
    assert testimonials.main(["--db", str(missing), "list"]) == 1
    assert not missing.exists()
