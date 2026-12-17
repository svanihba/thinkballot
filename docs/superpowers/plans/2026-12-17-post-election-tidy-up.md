# Post-election tidy-up Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The site shows the certified November 3, 2026 results with outcomes and reads as a record of the election.

**Architecture:** A committed certified-results file, built from the Secretary of State's Statement of Vote, is served by the results service with status "certified" (no more feed fetches). Templates switch their after-election wording on `results.status == "certified"`.

**Tech Stack:** Flask/Jinja, the results service (`thinkballot/services/results/`), i18n catalogs (es.json, zh.json under "strings").

**Spec:** docs/superpowers/specs/2026-12-17-post-election-tidy-up-design.md

## Global Constraints
- Certification date: 2026-12-11. Election date: 2026-11-03.
- SoV page: https://www.sos.ca.gov/elections/prior-elections/statewide-election-results/general-election-november-3-2026/statement-vote
- Certification announcement: https://www.sos.ca.gov/administration/news-releases-and-advisories/2026-news-releases-and-advisories/california-secretary-state-shirley-n-weber-phd-has-certified-results-november-3-2026-general-election
- Outcome words: "Passed" / "Failed" (es "Aprobada" / "Rechazada", zh "通過" / "未通過"). PASSED and FAILED render identically apart from the word.
- YES always before NO, same layout (existing neutrality rule).
- Every new or changed English string has es and zh (Traditional) entries; catalogs rewritten with `json.dumps(d, ensure_ascii=False, indent=1)+"\n"`.
- Public repo: no server, hosting or network details. No AI attribution in files or commits.
- Tests: `PYTHONPATH=. .venv/bin/python -m pytest -q`.

## Review Focus
1. The certified numbers must be the SoV's, not the December 3 feed's; a mismatch between counts, percentages and outcome must fail the build/tests.
2. Pre-election and election-night pages (no results, unofficial results) must look exactly as before.
3. A missing or malformed certified file must not break pages: fall back to the existing feed behaviour.
4. PASSED/FAILED must not be styled differently (colour, weight, order).
5. Phone width (320px) with the new home heading in es/zh: no horizontal scroll.

---

### Task 1: Certified results data and service

**Files:**
- Create: `data/results_certified.json` (and the raw SoV source file or its text under `data/raw/`, following the repo's existing raw-data convention)
- Create or modify: a builder script in `scripts/` that turns the saved SoV source into the JSON (re-runnable)
- Modify: `thinkballot/services/results/app.py` (`current()`, the `/results` route), possibly `feed.py`
- Test: `tests/test_results.py`

**Interfaces:**
- Produces: `/results` JSON, when the certified file matches the current election: `{"available": true, "status": "certified", "certified_on": "2026-12-11", "certified_text": <"December 11, 2026">, "source_name": "California Secretary of State", "source_page": <SoV URL>, "certification_url": <announcement URL>, "reporting": null, "measures": {"1": {..existing keys.., "outcome": "passed"|"failed"}, ...}, "as_of"/"as_of_text": certification date}`. Existing keys (`yes_votes`, `yes_percent`, `no_votes`, `no_percent`, `yes_bar`, `no_bar`) keep their names and types.

- [ ] Step 1: Fetch the SoV ballot-measure results (one request per file, timeout, log the URL and size); save the source under data/raw per convention. Record the URL and fetch time in the JSON.
- [ ] Step 2: Write failing tests: certified file → status certified, outcome per measure, reporting null, no feed fetch is attempted; counts/percent/outcome disagreement → loader rejects the file (falls back to feed behaviour, logs a warning); file for a different election date → ignored; all 14 propositions present.
- [ ] Step 3: Build `data/results_certified.json` with the script; implement loading and serving. Outcome comes from the SoV; the loader checks it agrees with yes > no.
- [ ] Step 4: Cross-check: print a table of SoV vs. the December 3 feed snapshot numbers in the report (differences are expected to be small; outcomes must match, or flag it).
- [ ] Step 5: Run tests; commit.

### Task 2: After-election pages

**Files:**
- Modify: `thinkballot/services/web/templates/landing.html`, `_results.html`, `_how_to_vote.html`, the ballot page template, the proposition/measure page template, `static/style.css` as needed, `i18n/es.json`, `i18n/zh.json`
- Test: the existing web test files covering these pages (add a certified-results fixture)

**Interfaces:**
- Consumes: Task 1's `/results` JSON (`status`, `certified_text`, `certification_url`, `measures[n].outcome`).

- [ ] Step 1: Failing tests with a certified fixture: home heading "What California decided on November 3, 2026" and "Certified results"; no "Counting continues", no "precincts reporting"; ballot page has the one line "This election is over. The Secretary of State certified the results on December 11, 2026." linked to the certification URL, and no "Voted by mail?" box and no "of 14 propositions read"/"Ballot ready" tracker; each statewide prop shows "Passed" or "Failed" with identical markup/classes apart from the word; local measure pages show a line pointing to the county elections office link; es and zh variants translated. And with an unofficial fixture and with no results: pages unchanged from today (assert the old strings still present).
- [ ] Step 2: Implement. Home: certified state leads with the heading and results, ZIP box kept with wording about the measures that were on your ballot. Keep the date in the heading from the election data, not hard-coded, if the template has it.
- [ ] Step 3: Translations for every new string; remove none that are still used pre-election.
- [ ] Step 4: Check phone layout at 320/390px in en/es/zh (headless Chrome screenshots) for home and ballot pages.
- [ ] Step 5: Run full suite; commit.
