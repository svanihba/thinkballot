"""After certification: the site reads as a record of the November 3, 2026 election.

The switch is the results service's status "certified" with the Statement of Vote's certification details;
before that (no results, or unofficial results) the pages stay exactly as they were."""

import datetime as dt
import json
import re

import pytest
import requests

from thinkballot import config
from thinkballot.services.results import app as results_app
from thinkballot.services.web import app as web_app
from tests.test_results import ELECTION, TITLES, sample_results

CERTIFIED = config.ROOT / "data" / "results_certified.json"
CERT_URL = json.loads(CERTIFIED.read_text())["certification_url"]
SOV_URL = json.loads(CERTIFIED.read_text())["source_page"]
AFTER = dt.datetime(2026, 12, 17, 20, 0, tzinfo=dt.timezone.utc)
ELECTION_DATA = {"name": "November 3, 2026 California General Election", "date": ELECTION}
OVER = {
    "en": "This election is over. The Secretary of State certified the results on December 11, 2026.",
    "es": "Esta elección terminó. La Secretaría de Estado certificó los resultados el 11 de diciembre de 2026.",
    "zh": "本次選舉已結束。州務卿已於2026年12月11日認證選舉結果。",
}

def hero_h1(lang):
    """The home hero heading, as before certification (the owner's ruling: it stays in every state)."""
    from thinkballot.services.web import i18n
    return str(i18n.gettext(lang, "Your ballot in plain English. <em>Both sides, equally.</em>"))


def hero_section(html):
    start = html.index('<section class="hero">')
    return re.sub(r'name="csrf" value="[^"]*"', 'name="csrf"', html[start:html.index("</section>", start)])
OUTCOME = {"en": ("Passed", "Failed"), "es": ("Aprobada", "Rechazada"), "zh": ("通過", "未通過")}


def certified_results():
    """What the results service returns once certified (Task 1's view of the committed file)."""
    return results_app.certified_view(json.loads(CERTIFIED.read_text()))


def measures(*numbers):
    return [{"id": f"prop-{n}", "number": n, "title": TITLES[n], "summary": "S", "measure_type": None,
             "translated": []} for n in numbers]


CERT = {"certified_on": "2026-12-11", "certification_url": CERT_URL}  # what web_app.certification() gives


def cert_for(results):
    """The page's certification as the web app would have it alongside these results."""
    return CERT if results and results.get("certified_on") else None


def render(template, lang="en", **ctx):
    from flask import g, render_template
    if "results" in ctx and "certification" not in ctx:
        ctx["certification"] = cert_for(ctx["results"])
    app = web_app.create_app()
    with app.test_request_context("/"):
        g.lang = lang
        return render_template(template, **ctx)


def landing(results, lang="en"):
    ms = measures("1", "4")  # Prop 1 passed, Prop 4 failed
    return render("landing.html", lang, election=ELECTION_DATA, count=len(ms), sample_zip="94087", measures=ms,
                  results=results, after_polls=web_app.polls_closed(ELECTION_DATA, AFTER))


def ballot(results, lang="en"):
    return render("ballot.html", lang, election=ELECTION_DATA, measures=measures("1", "4"), place=None,
                  local=None, results=results, after_polls=web_app.polls_closed(ELECTION_DATA, AFTER))


def state_measure(number="4"):
    return {"id": f"prop-{number}", "number": number, "level": "state", "title": TITLES[number],
            "fields": {}, "topics": [], "translation": None, "title_source_url": "https://example.org/q"}


LOCAL = {"id": "santa-clara-a", "number": "A", "level": "local", "county": "Santa Clara",
         "district": "Santa Clara County", "title": "Local measure A", "topics": [], "translation": None,
         "title_source_url": "https://example.org/a", "notes": [], "documents": [],
         "fields": {"ballot_question": {"text": "Shall the measure be adopted?",
                                        "source_url": "https://example.org/a", "source_label": "County"}}}


def measure_page(m, results, lang="en"):
    sources = [{"url": "https://example.org/a", "label": "County", "lang": None}]
    return render("measure.html", lang, election=ELECTION_DATA, m=m, sources=sources,
                  chip={"https://example.org/a": 1}, zone=None, results=results)


def text(html):
    inline = re.sub(r"</?a\b[^>]*>", "", html)  # links sit inside sentences (no spaces in Chinese)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", inline))


# ---------- home ----------

@pytest.mark.parametrize("lang", ["en", "es", "zh"])
def test_home_keeps_its_hero_and_adds_the_line_with_the_results(lang):
    html = landing(certified_results(), lang)
    before = landing(None, lang)
    assert hero_section(html) == hero_section(before)  # the hero exactly as before certification
    assert hero_h1(lang) in re.search(r"<h1>(.*?)</h1>", html, re.S).group(1)
    assert 'class="lede"' in hero_section(html) and 'class="zip-form"' in hero_section(html)
    assert 'class="sample-form"' in hero_section(html)
    assert "What California decided" not in html and "See the measures" not in html
    # the line: after the hero, under the results heading, before the first result
    line = html.index('class="notice calm election-over"')
    assert html.index("</section>") < line  # (the hero's)
    assert html.index('id="home-results-h"') < line < html.index('class="results results-compact"')
    assert text(html).count(OVER[lang]) == 1
    assert f"href='{CERT_URL}'" in html
    assert "Counting continues" not in html and "precincts reporting" not in html and "Unofficial" not in html
    assert 'id="howto-h"' not in html


def test_home_certified_source_names_the_statement_of_vote():
    s = landing(certified_results()).split('home-results-status"')[1].split("</p>")[0]
    assert "Certified results, from the Secretary of State" in text(s) and "Statement of Vote" in s
    assert f"href='{SOV_URL}'" in s


@pytest.mark.parametrize("results", [None, sample_results()], ids=["no results", "unofficial"])
def test_home_unchanged_before_certification(results):
    html = landing(results)
    assert "Your ballot in plain English." in html and "What California decided" not in html
    assert "See my ballot" in html and "This election is over." not in html
    assert "Passed" not in html and "Failed" not in html
    if results:
        assert "Unofficial results" in html and "Counting continues" in html


# ---------- outcomes ----------

@pytest.mark.parametrize("lang", ["en", "es", "zh"])
def test_each_proposition_shows_its_outcome_identically(lang):
    passed, failed = OUTCOME[lang]
    html = landing(certified_results(), lang)
    items = re.findall(r'<div class="outcome">(.*?)</div>', html)
    assert items == [passed, failed]  # Prop 1 passed, Prop 4 failed, in official order
    res = certified_results()
    for compact in (False, True):
        from tests.test_results import render_block
        one = render_block(res["measures"]["1"], res, compact)
        four = render_block(res["measures"]["4"], res, compact)
        blank = lambda s: re.sub(r"Passed|Failed|[\d,.]+", "#", s)  # noqa: E731
        assert ">Passed<" in one and ">Failed<" in four
        assert blank(one) == blank(four)  # same tags and classes: only the word and the numbers differ
        assert one.index("Passed") < one.index("YES") < one.index(">NO<")


def test_outcome_style_is_the_same_for_both():
    css = (config.ROOT / "thinkballot" / "services" / "web" / "static" / "style.css").read_text()
    assert ".outcome" in css
    assert not re.search(r"\.(passed|failed|outcome-passed|outcome-failed)\b", css)


def test_no_outcome_before_certification():
    res = sample_results()
    from tests.test_results import render_block
    assert 'class="outcome"' not in render_block(res["measures"]["1"], res)


# ---------- results date (certified: a date, no time) ----------

@pytest.mark.parametrize("lang, date", [("en", "December 11, 2026"), ("es", "11 de diciembre de 2026"),
                                        ("zh", "2026年12月11日")])
def test_certified_time_is_a_date_only(lang, date):
    app = web_app.create_app()
    from flask import g
    with app.test_request_context("/"):
        g.lang = lang
        assert app.jinja_env.filters["results_time"](certified_results()) == date


def test_unofficial_time_keeps_the_time():
    app = web_app.create_app()
    from flask import g
    res = {"status": "unofficial", "as_of": "2026-11-03T21:45:00-08:00", "as_of_text": "x"}
    with app.test_request_context("/"):
        g.lang = "es"
        assert app.jinja_env.filters["results_time"](res) == "3 de noviembre de 2026, 9:45 p. m. PT"


# ---------- My ballot ----------

@pytest.mark.parametrize("lang", ["en", "es", "zh"])
def test_ballot_page_says_the_election_is_over(lang):
    html = ballot(certified_results(), lang)
    assert text(html).count(OVER[lang]) == 1
    line = re.search(r'<p class="notice calm election-over">(.*?)</p>', html, re.S).group(1)
    assert f"href='{CERT_URL}'" in line
    assert 'class="progress"' not in html and "read-count" not in html and "ballot-ready" not in html
    assert 'id="howto-h"' not in html
    assert "https://california.ballottrax.net/voter/" not in html
    assert html.count('<div class="outcome">') == 2


@pytest.mark.parametrize("results", [None, sample_results()], ids=["no results", "unofficial"])
def test_ballot_page_unchanged_before_certification(results):
    html = ballot(results)
    assert 'class="progress"' in html and "propositions read" in html and "Ballot ready" in html
    assert 'id="howto-h"' in html and "Voted by mail?" in html
    assert "This election is over." not in html


def test_ballot_page_through_the_services(server, monkeypatch):
    """The real results route and web service: the dummy ballot's propositions, certified."""
    def fake_load(path, election_date, titles, today):
        return {"election_date": election_date, "status": "certified", "certified_on": "2026-12-11",
                "source_name": "California Secretary of State", "source_page": SOV_URL,
                "source_url": SOV_URL, "certification_url": CERT_URL, "fetched_at": "2026-12-17T00:00:00Z",
                "measures": {n: {"name": t, "yes_votes": 6, "no_votes": 4, "yes_percent": "60.0",
                                 "no_percent": "40.0", "outcome": "passed"} for n, t in titles.items()}}
    monkeypatch.setattr(results_app, "load_certified", fake_load)
    for path, lang in [("/ballot", "en"), ("/es/ballot", "es"), ("/zh/ballot", "zh")]:
        html = requests.get(server + path).text
        assert OVER[lang] in text(html), path
        assert 'class="progress"' not in html
        assert f'<div class="outcome">{OUTCOME[lang][0]}</div>' in html
    page = requests.get(server + "/prop/prop-a").text
    assert OVER["en"] in text(page) and '<div class="outcome">Passed</div>' in page


# ---------- proposition and local measure pages ----------

@pytest.mark.parametrize("lang", ["en", "es", "zh"])
def test_statewide_page_shows_outcome_and_the_line(lang):
    html = measure_page(state_measure("4"), certified_results(), lang)
    assert OVER[lang] in text(html)
    assert f'<div class="outcome">{OUTCOME[lang][1]}</div>' in html
    assert "Counting continues" not in html


def test_statewide_page_unchanged_when_unofficial():
    html = measure_page(state_measure("1"), sample_results())
    assert "Unofficial results" in html and "Counting continues" in html
    assert "This election is over." not in html and 'class="outcome"' not in html


LOCAL_LINE = {"en": "Results for local measures come from the county.",
              "es": "Los resultados de las medidas locales los publica el condado.",
              "zh": "地方議案的結果由縣政府公布。"}


@pytest.mark.parametrize("lang", ["en", "es", "zh"])
def test_local_page_points_to_the_county(lang):
    html = measure_page(LOCAL, certified_results(), lang)
    assert LOCAL_LINE[lang] in text(html)
    assert "/elections/voting-resources/county-elections-offices" in html
    assert 'class="results' not in html and 'class="outcome"' not in html  # no local results in our data


@pytest.mark.parametrize("results", [None, sample_results()], ids=["no results", "unofficial"])
def test_local_page_unchanged_before_certification(results):
    html = measure_page(LOCAL, results)
    assert "Results for local measures" not in html and "This election is over." not in html
    assert 'class="results' not in html


# ---------- the election is over even while the results service is down ----------

def results_down(monkeypatch):
    from thinkballot import servicekit
    real = servicekit.ServiceClient.get

    def get(self, path, **params):
        if self.name == "results":
            raise servicekit.ServiceError("results", "unreachable")
        return real(self, path, **params)
    monkeypatch.setattr(servicekit.ServiceClient, "get", get)


def fake_certified(path, election_date, titles, today):
    return {"election_date": election_date, "status": "certified", "certified_on": "2026-12-11",
            "source_name": "California Secretary of State", "source_page": SOV_URL, "source_url": SOV_URL,
            "certification_url": CERT_URL, "fetched_at": "2026-12-17T00:00:00Z",
            "measures": {n: {"name": t, "yes_votes": 6, "no_votes": 4, "yes_percent": "60.0",
                             "no_percent": "40.0", "outcome": "passed"} for n, t in titles.items()}}


@pytest.mark.parametrize("prefix, lang", [("", "en"), ("/es", "es")])
def test_service_down_after_certification_still_shows_the_election_is_over(server, monkeypatch, prefix, lang):
    monkeypatch.setattr(results_app, "load_certified", fake_certified)  # a valid committed file
    results_down(monkeypatch)
    home = requests.get(server + prefix + "/").text
    assert hero_h1(lang) in home and 'class="zip-form"' in home  # the hero, as always
    assert OVER[lang] in text(home) and home.index("</section>") < home.index('class="notice calm election-over"')
    assert 'class="home-results"' not in home  # no numbers without the service
    assert "What California decided" not in home and 'id="howto-h"' not in home
    page = requests.get(server + prefix + "/ballot").text
    assert text(page).count(OVER[lang]) == 1
    assert 'class="progress"' not in page and "read-count" not in page
    assert "Voted by mail?" not in page and "¿Votaste por correo?" not in page and 'id="howto-h"' not in page
    assert 'class="results' not in page
    prop = requests.get(server + prefix + "/prop/prop-a").text
    assert OVER[lang] in text(prop) and 'class="results' not in prop


@pytest.mark.parametrize("file", ["missing", "invalid", "not this ballot"])
def test_service_down_without_a_valid_file_is_as_today(server, monkeypatch, tmp_path, file):
    path = tmp_path / "results_certified.json"
    if file == "invalid":
        path.write_text("{not json")
    elif file == "not this ballot":
        path = CERTIFIED  # the real file: its propositions aren't the test ballot's
    monkeypatch.setattr(config, "RESULTS_CERTIFIED_PATH", path)
    results_down(monkeypatch)
    home = requests.get(server + "/").text
    assert "Your ballot in plain English." in home and "What California decided" not in home
    page = requests.get(server + "/ballot").text
    assert 'class="progress"' in page and "Voted by mail?" in page
    assert "This election is over." not in page


def test_certification_comes_from_the_committed_file_from_its_date_on(monkeypatch):
    monkeypatch.setattr(config, "RESULTS_CERTIFIED_PATH", CERTIFIED)
    monkeypatch.setattr(results_app, "ballot_catalog", lambda: (ELECTION, TITLES))
    pt = lambda day: dt.datetime(2026, 12, day, 12, 0, tzinfo=dt.timezone.utc)  # noqa: E731
    assert web_app.certification(pt(10)) is None  # never before the certification date
    assert web_app.certification(pt(11)) == CERT


def test_unofficial_numbers_are_dropped_once_certified(server, monkeypatch):
    monkeypatch.setattr(results_app, "load_certified", fake_certified)
    from thinkballot import servicekit
    real = servicekit.ServiceClient.get

    def get(self, path, **params):
        if self.name == "results":
            return sample_results()
        return real(self, path, **params)
    monkeypatch.setattr(servicekit.ServiceClient, "get", get)
    page = requests.get(server + "/ballot").text
    assert OVER["en"] in text(page) and "Counting continues" not in page and "Unofficial" not in page
