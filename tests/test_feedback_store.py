"""Feedback storage and validation."""

import os
import sqlite3
import stat
from datetime import datetime, timedelta, timezone

import pytest

from thinkballot import config
from thinkballot.services.web import feedback


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROBLEM_REPORTS_DB_PATH", tmp_path / "reports.sqlite3")


def good(**over):
    form = {"kind": "idea", "message": "Please add a glossary page."}
    form.update(over)
    return form


def rows(sql="SELECT * FROM feedback ORDER BY id"):
    with sqlite3.connect(config.PROBLEM_REPORTS_DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute(sql)]


def test_valid_kind_words_with_consent():
    fields, err = feedback.validate({"kind": "kind_words", "message": "Clear and fair, thank you!",
                                     "role": "first_time", "city": "San Jose", "consent": "1", "over13": "1"})
    assert err is None
    assert fields["consent"] is True and fields["over13"] is True
    assert fields["city"] == "San Jose" and fields["role"] == "first_time"


def test_consent_needs_over13():
    _, err = feedback.validate({"kind": "kind_words", "message": "Clear and fair, thank you!", "consent": "1"})
    assert err is not None


def test_kind_words_max_500():
    assert feedback.validate(good(kind="kind_words", message="a" * 500))[1] is None
    assert feedback.validate(good(kind="kind_words", message="a" * 501))[1] is not None


def test_other_kinds_max_1500():
    assert feedback.validate(good(message="a" * 1500))[1] is None
    assert feedback.validate(good(message="a" * 1501))[1] is not None
    assert feedback.validate(good(message="a" * 9))[1] is not None


@pytest.mark.parametrize("field,value,fallback", [("kind", "admin", "idea"), ("role", "mayor", "none")])
def test_unknown_kind_and_role_refused(field, value, fallback):
    fields, err = feedback.validate(good(**{field: value}))
    assert err is not None
    assert fields[field] == fallback


@pytest.mark.parametrize("city", ["San José", "O'Neill", "St. Helena", "三藩市"])
def test_city_accepted(city):
    fields, err = feedback.validate(good(kind="kind_words", city=city))
    assert err is None and fields["city"] == city


@pytest.mark.parametrize("city", ["<b>x</b>", "12345", "a" * 41, "-x"])
def test_city_refused(city):
    assert feedback.validate(good(kind="kind_words", city=city))[1] is not None


def test_contact_must_look_like_email():
    assert feedback.validate(good(contact="x"))[1] is not None
    assert feedback.validate(good(contact="a@b.co"))[1] is None
    assert feedback.validate(good(contact=""))[1] is None


def test_page_only_kept_for_page_kinds():
    assert feedback.validate(good(kind="idea", page="/prop/prop-1"))[0]["page"] == ""
    assert feedback.validate(good(kind="hard", page="/prop/prop-1"))[0]["page"] == "/prop/prop-1"
    assert feedback.validate(good(kind="hard", page="//evil.example"))[0]["page"] == ""


def test_city_and_ticks_dropped_for_other_kinds():
    fields, err = feedback.validate(good(kind="idea", city="San Jose", consent="1", over13="1"))
    assert err is None
    assert fields["city"] == "" and fields["consent"] is False and fields["over13"] is False


def test_save_never_expires():
    fields, _ = feedback.validate(good())
    now = datetime.now(timezone.utc)
    feedback.save(fields, "en", now - timedelta(days=400))
    feedback.save(dict(fields, message="A different idea entirely."), "en", now)
    assert len(rows()) == 2


def test_double_submit_saves_once():
    fields, _ = feedback.validate(good())
    t = datetime.now(timezone.utc)
    assert isinstance(feedback.save(fields, "en", t), int)
    assert feedback.save(fields, "en", t + timedelta(minutes=2)) is None
    assert isinstance(feedback.save(fields, "en", t + timedelta(minutes=13)), int)
    assert len(rows()) == 2


def test_helped_counts_only():
    now = datetime.now(timezone.utc)
    for a in ("yes", "yes", "no"):
        feedback.add_helped(a, "en", now)
    got = rows("SELECT * FROM helped")
    assert len(got) == 1 and (got[0]["yes"], got[0]["no"]) == (2, 1)
    assert list(got[0]) == ["day", "lang", "yes", "no"]
    with pytest.raises(ValueError):
        feedback.add_helped("maybe", "en")


def test_file_is_private():
    feedback.connect().close()
    assert stat.S_IMODE(os.stat(config.PROBLEM_REPORTS_DB_PATH).st_mode) == 0o600
