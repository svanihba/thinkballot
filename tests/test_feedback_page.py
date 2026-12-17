"""The /feedback page: one-tap Did it help, preview before sending, confirm re-checks everything."""

import re
import sqlite3

import pytest
import requests

from thinkballot import config
from thinkballot.services.web import feedback


@pytest.fixture
def fresh(server, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROBLEM_REPORTS_DB_PATH", tmp_path / "reports.sqlite3")
    from thinkballot import ratelimit
    ratelimit.allow("report", "warm-up", [(1, 1)])
    from test_verification import reset_limits
    reset_limits()
    return server


def form(server, path="/feedback"):
    s = requests.Session()
    page = s.get(server + path)
    csrf = re.search(r'name="csrf" value="([^"]+)"', page.text).group(1)
    return s, page, csrf


def rows():
    with sqlite3.connect(config.PROBLEM_REPORTS_DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute("SELECT * FROM feedback ORDER BY id")]
        except sqlite3.OperationalError:
            return []


def helped():
    with sqlite3.connect(config.PROBLEM_REPORTS_DB_PATH) as conn:
        try:
            return conn.execute("SELECT COALESCE(SUM(yes),0), COALESCE(SUM(no),0) FROM helped").fetchone()
        except sqlite3.OperationalError:
            return (0, 0)


WORDS = {"kind": "kind_words", "message": "I finally understood Prop 3 before talking with my parents.",
         "role": "first_time", "city": "San Jose", "consent": "1", "over13": "1", "contact": "a@example.com"}


def post(s, server, csrf, step, data=None, path="/feedback"):
    return s.post(server + path, data={"csrf": csrf, "step": step, **(data or WORDS)})


def test_footer_links_to_feedback(server):
    assert 'href="/feedback"' in requests.get(server + "/prop-a").text
    assert 'href="/es/feedback"' in requests.get(server + "/es/prop-a").text


def test_preview_saves_nothing(fresh):
    s, _, csrf = form(fresh)
    r = post(s, fresh, csrf, "preview")
    assert r.status_code == 200 and "Check before sending" in r.text and WORDS["message"] in r.text
    assert rows() == []


def test_confirm_saves_one_row(fresh):
    s, _, csrf = form(fresh)
    r = post(s, fresh, csrf, "confirm")
    assert r.status_code == 200 and "Thank you" in r.text
    [row] = rows()
    assert (row["kind"], row["role"], row["lang"], row["contact"], row["city"]) == \
        ("kind_words", "first_time", "en", "a@example.com", "San Jose")
    assert row["consent"] == 1 and row["over13"] == 1


def test_confirm_twice_is_one_row_and_a_thank_you(fresh):
    s, _, csrf = form(fresh)
    post(s, fresh, csrf, "confirm")
    assert "Thank you" in post(s, fresh, csrf, "confirm").text
    assert len(rows()) == 1


def test_edit_keeps_every_field(fresh):
    s, _, csrf = form(fresh)
    r = post(s, fresh, csrf, "edit")
    assert r.status_code == 200 and "Check before sending" not in r.text
    assert WORDS["message"] in r.text and 'value="San Jose"' in r.text
    assert re.search(r'<option value="first_time"\s+selected', r.text)
    assert re.search(r'name="kind" value="kind_words"[^>]*checked', r.text)
    assert re.search(r'name="consent"[^>]*checked', r.text) and re.search(r'name="over13"[^>]*checked', r.text)
    assert 'value="a@example.com"' in r.text


def test_published_look_only_with_consent(fresh):
    s, _, csrf = form(fresh)
    assert "— First-time voter, San Jose ·" in post(s, fresh, csrf, "preview").text
    r = post(s, fresh, csrf, "preview", {**WORDS, "consent": ""})
    assert r.status_code == 200 and "— First-time voter" not in r.text
    r = post(s, fresh, csrf, "preview", {**WORDS, "kind": "idea"})
    assert "— First-time voter" not in r.text


@pytest.mark.parametrize("change", [{"over13": ""}, {"role": "mayor"}, {"message": "x" * 1501}])
def test_confirm_revalidates_tampered_fields(fresh, change):
    s, _, csrf = form(fresh)
    r = post(s, fresh, csrf, "confirm", {**WORDS, **change})
    assert r.status_code == 400 and rows() == []


def test_html_is_shown_as_text(fresh):
    s, _, csrf = form(fresh)
    data = {**WORDS, "message": "<script>alert(1)</script> fine text"}
    for step in ("preview", "confirm", "edit"):
        assert "<script>alert(1)" not in post(s, fresh, csrf, step, data).text
    assert "&lt;script&gt;" in post(s, fresh, csrf, "preview", data).text
    bad = {**WORDS, "city": "<b>x", "page": "<i>y</i>", "kind": "translation", "message": "<u>hello there</u> ok"}
    r = post(s, fresh, csrf, "preview", bad)
    assert r.status_code == 200 and "<i>y" not in r.text and "&lt;i&gt;y" not in r.text  # page is dropped
    r = post(s, fresh, csrf, "preview", {**WORDS, "city": "<b>x"})
    assert r.status_code == 400 and "<b>x" not in r.text and "&lt;b&gt;x" in r.text
    r = post(s, fresh, csrf, "edit", {**WORDS, "page": "/prop-a", "kind": "hard", "message": "<u>hello there</u>"})
    assert "<u>hello" not in r.text and "&lt;u&gt;hello" in r.text


def test_preview_says_whether_words_may_be_published(fresh):
    s, _, csrf = form(fresh)
    assert "These words may be published" in post(s, fresh, csrf, "preview").text
    r = post(s, fresh, csrf, "preview", {**WORDS, "consent": "", "over13": ""})
    assert "These words stay private." in r.text


def test_unwritable_storage_keeps_the_text(fresh, tmp_path, monkeypatch):
    garbage = tmp_path / "garbage.sqlite3"
    garbage.write_bytes(b"this is not a sqlite database" * 100)
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        for path in (garbage, locked / "sub" / "x.sqlite3"):
            monkeypatch.setattr(config, "PROBLEM_REPORTS_DB_PATH", path)
            s, _, csrf = form(fresh)
            r = post(s, fresh, csrf, "confirm")
            assert r.status_code == 503 and WORDS["message"] in r.text and "couldn't be saved" in r.text
            r = s.post(fresh + "/feedback/helped", data={"csrf": csrf, "answer": "yes"}, allow_redirects=False)
            assert r.status_code == 503 and 'name="robots"' in r.text and r.headers["Cache-Control"] == "no-store"
    finally:
        locked.chmod(0o700)


def test_without_csrf_refused(fresh):
    r = requests.post(fresh + "/feedback", data={"step": "confirm", **WORDS})
    assert r.status_code == 400 and rows() == []


def test_trap_field_thanked_not_saved(fresh):
    s, _, csrf = form(fresh)
    r = post(s, fresh, csrf, "confirm", {**WORDS, "website": "http://spam"})
    assert r.status_code == 200 and "Thank you" in r.text and rows() == []


def test_rate_limit_counts_only_confirms(fresh):
    s, _, csrf = form(fresh)
    for _ in range(10):
        assert post(s, fresh, csrf, "preview").status_code == 200
    for i in range(5):
        data = {**WORDS, "message": f"This is message number {i} for the limit."}
        assert post(s, fresh, csrf, "confirm", data).status_code == 200
    r = post(s, fresh, csrf, "confirm", {**WORDS, "message": "This is the sixth message here."})
    assert r.status_code == 429 and len(rows()) == 5


def test_failed_save_keeps_text(fresh, monkeypatch):
    def broken(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(feedback, "save", broken)
    s, _, csrf = form(fresh)
    r = post(s, fresh, csrf, "confirm")
    assert r.status_code == 503 and WORDS["message"] in r.text and "couldn't be saved" in r.text


def test_no_store_and_noindex(fresh, monkeypatch):
    monkeypatch.setattr(config, "IS_PRODUCTION", True)
    s, page, csrf = form(fresh)
    responses = [page] + [post(s, fresh, csrf, step) for step in ("preview", "confirm")]
    for r in responses:
        assert r.headers["Cache-Control"] == "no-store"
        assert 'name="robots" content="noindex"' in r.text


def test_helped_yes_counts_and_thanks(fresh):
    s, page, csrf = form(fresh)
    assert "Thanks for telling us." not in page.text
    r = s.post(fresh + "/feedback/helped", data={"csrf": csrf, "answer": "yes"}, allow_redirects=False)
    assert r.status_code == 303 and r.headers["Location"].endswith("/feedback?helped=1#helped")
    assert "Thanks for telling us." in s.get(fresh + "/feedback?helped=1").text
    assert tuple(helped()) == (1, 0)


def test_helped_rejects_other_answers(fresh):
    s, _, csrf = form(fresh)
    r = s.post(fresh + "/feedback/helped", data={"csrf": csrf, "answer": "maybe"}, allow_redirects=False)
    assert r.status_code == 400 and tuple(helped()) == (0, 0)


def test_helped_needs_csrf(fresh):
    r = requests.post(fresh + "/feedback/helped", data={"answer": "yes"}, allow_redirects=False)
    assert r.status_code == 400 and tuple(helped()) == (0, 0)


def test_feedback_page_in_spanish_and_chinese(fresh):
    for lang in ("es", "zh"):
        r = requests.get(f"{fresh}/{lang}/feedback")
        assert r.status_code == 200
        for label in ("An idea for the site", "A complaint", "Kind words", "It felt one-sided",
                      "It was hard to understand", "A translation problem", "First-time voter"):
            assert label not in r.text


def test_spanish_confirm_saves_the_language(fresh):
    s, _, csrf = form(fresh, "/es/feedback")
    r = post(s, fresh, csrf, "confirm", path="/es/feedback")
    assert r.status_code == 200 and rows()[0]["lang"] == "es"


# ---- About page: What people say ----

def publish(text, role="first_time", city="San Jose", lang="en", consent=1, approve=True):
    from thinkballot.services.web import testimonials
    fid = feedback.save({"kind": "kind_words", "page": "", "message": text, "role": role, "contact": "",
                         "consent": consent, "over13": 1, "city": city}, lang)
    if approve:
        testimonials.approve(fid, None, testimonials.confirm_code(fid, text))
    return fid


def test_about_shows_only_approved(fresh):
    publish("Approved words about Prop 3.")
    publish("Waiting words not yet approved.", approve=False)
    html = requests.get(fresh + "/about").text
    assert html.count("<blockquote") == 1 and "Approved words" in html and "Waiting words" not in html
    assert "What people say" in html and re.search(r"<section[^>]*data-nosnippet", html)


def test_about_hides_section_when_none(fresh):
    publish("Waiting words not yet approved.", approve=False)
    html = requests.get(fresh + "/about").text
    assert "What people say" not in html and "data-nosnippet" not in html


def test_about_credit_in_page_language(fresh):
    publish("This explained it well enough for me.", lang="en")
    html = requests.get(fresh + "/zh/about").text
    assert "首次投票者" in html
    assert '<blockquote lang="en">This explained it well enough for me.</blockquote>' in html
    assert "What people say" not in html and "人們怎麼說" in html


def test_credit_is_outside_the_lang_marked_element(fresh):
    publish("This explained it well enough for me.", lang="en")
    html = requests.get(fresh + "/es/about").text
    fig = re.search(r'<figure class="testimonial">.*?</figure>', html, re.S).group(0)
    assert '<figure class="testimonial">' in fig and "lang=" not in fig.split("<blockquote")[0]
    quote = re.search(r'<blockquote lang="en">.*?</blockquote>', fig, re.S).group(0)
    assert "Votante por primera vez" not in quote
    assert "<figcaption>— Votante por primera vez" in fig


def test_about_line_breaks_show_as_br(fresh):
    publish("First line of thanks.\nSecond line <b>of</b> thanks.")
    html = requests.get(fresh + "/about").text
    assert "First line of thanks.<br>Second line &lt;b&gt;of&lt;/b&gt; thanks." in html


def test_about_escapes_testimonial_html(fresh):
    publish("<img src=x onerror=alert(1)> thanks")
    html = requests.get(fresh + "/about").text
    assert "<img src=x" not in html and "&lt;img src=x onerror=alert(1)&gt;" in html


def test_about_survives_broken_file(fresh, monkeypatch):
    from thinkballot.services.web import testimonials

    def boom(limit=6):
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(testimonials, "approved", boom)
    r = requests.get(fresh + "/about")
    assert r.status_code == 200 and "What people say" not in r.text and "What ThinkBallot is" in r.text


def test_about_noarchive_and_nosnippet(fresh):
    publish("Kind words that are published.")
    html = requests.get(fresh + "/about").text
    assert '<meta name="robots" content="noarchive">' in html
    assert re.search(r"<section[^>]*data-nosnippet", html)
    assert "noarchive" not in requests.get(fresh + "/").text


def test_about_shows_at_most_six_newest(fresh):
    for i in range(8):
        publish(f"Testimonial number {i} is here.")
    html = requests.get(fresh + "/about").text
    assert html.count("<blockquote") == 6
    assert "number 7 " in html and "number 2 " in html and "number 1 " not in html and "number 0 " not in html


def test_about_survives_unwritable_directory(fresh, tmp_path, monkeypatch):
    import os
    d = tmp_path / "locked"
    d.mkdir()
    d.chmod(0o500)
    try:
        if os.access(d, os.W_OK):
            pytest.skip("directory permissions are not enforced here")
        monkeypatch.setattr(config, "PROBLEM_REPORTS_DB_PATH", d / "sub" / "reports.sqlite3")
        r = requests.get(fresh + "/about")
        assert r.status_code == 200 and "What people say" not in r.text and "What ThinkBallot is" in r.text
    finally:
        d.chmod(0o700)


def test_about_survives_garbage_file(fresh, tmp_path, monkeypatch):
    bad = tmp_path / "garbage.sqlite3"
    bad.write_bytes(b"this is not a database " * 200)
    monkeypatch.setattr(config, "PROBLEM_REPORTS_DB_PATH", bad)
    r = requests.get(fresh + "/about")
    assert r.status_code == 200 and "What people say" not in r.text and "What ThinkBallot is" in r.text


PRIVACY_FEEDBACK = {
    "": "Feedback you send is kept until we delete it, with any email you give, and is never shown on the site or shared. If you send kind words and let us publish them, we may show them on this site and in material about ThinkBallot, credited only by the role and city you chose and the month, never with your email. Once published, they can't be withdrawn.",
    "/es": "Los comentarios que envías se guardan hasta que los eliminemos, junto con el correo electrónico que des, y nunca se muestran en el sitio ni se comparten. Si envías palabras amables y nos permites publicarlas, podemos mostrarlas en este sitio y en material sobre ThinkBallot, con crédito solo por la función y la ciudad que elegiste y el mes, nunca con tu correo electrónico. Una vez publicadas, no se pueden retirar.",
    "/zh": "你送出的意見會被保留到我們刪除為止，連同你提供的任何電子郵件地址，絕不會在本網站上顯示或與他人分享。如果你送出感謝的話並允許我們發布，我們可能會在本網站及 ThinkBallot 的相關資料中展示，僅註明你選擇的身分和城市以及月份，絕不附上你的電子郵件地址。一旦發布，就無法撤回。",
}


@pytest.mark.parametrize("prefix", list(PRIVACY_FEEDBACK))
def test_privacy_mentions_feedback(server, prefix):
    import html as h
    text = h.unescape(requests.get(server + prefix + "/neutral").text)
    assert PRIVACY_FEEDBACK[prefix] in text


def test_feedback_site_wide_cap(fresh, monkeypatch):
    monkeypatch.setattr(feedback, "SITEWIDE_HOUR", 2)
    s, _, csrf = form(fresh)
    codes = [post(s, fresh, csrf, "confirm", {**WORDS, "message": f"Site-wide cap message number {i}."}).status_code
             for i in range(3)]
    assert codes == [200, 200, 429] and len(rows()) == 2


@pytest.mark.parametrize("const", ["HELPED_PER_NETWORK_HOUR", "HELPED_SITEWIDE_HOUR"])
def test_helped_limits(fresh, monkeypatch, const):
    monkeypatch.setattr(feedback, const, 2)
    s, _, csrf = form(fresh)
    codes = [s.post(fresh + "/feedback/helped", data={"csrf": csrf, "answer": "yes"}, allow_redirects=False).status_code
             for _ in range(3)]
    assert codes == [303, 303, 429] and tuple(helped()) == (2, 0)


def test_helped_panel_is_below_the_form(fresh):
    s, page, csrf = form(fresh)
    assert 'id="helped"' in page.text
    assert page.text.index('action="/feedback"') < page.text.index('id="helped"')
    assert page.text.index('action="/feedback"') < page.text.index('action="/feedback/helped"')


def nav(html):
    return re.search(r'<nav class="site-nav".*?</nav>', html, re.S).group(0)


@pytest.mark.parametrize("prefix", ["", "/es"])
def test_nav_has_feedback_link(server, prefix):
    n = nav(requests.get(server + prefix + "/about").text)
    assert f'href="{prefix}/feedback"' in n and 'data-track="nav-feedback"' in n
    assert n.index("nav-about") < n.index("nav-feedback")
    assert "active" not in re.search(r'<a[^>]*nav-feedback[^>]*>', n).group(0)


def test_nav_feedback_active_on_feedback_page(server):
    n = nav(requests.get(server + "/feedback").text)
    tag = re.search(r'<a[^>]*data-track="nav-feedback"[^>]*>', n).group(0)
    assert "active" in re.search(r'class="([^"]*)"', tag).group(1).split()
