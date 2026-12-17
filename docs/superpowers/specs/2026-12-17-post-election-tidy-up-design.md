# After the November 3, 2026 election: tidy-up (short design)

Approved by the owner 2026-12-17 ("once all of it is done, then we start discussing how to evolve the site").

## Why
The election is over: the Secretary of State certified the results on December 11, 2026. The site still says
"Unofficial results … Counting continues", shows numbers from the live feed as of December 3, and still talks
to voters as if they had a ballot to fill in. The site should read as an accurate record of what was on the
ballot and what California decided.

## Goals
1. Certified statewide results from the Statement of Vote (SoV), not the live feed.
   Source: https://www.sos.ca.gov/elections/prior-elections/statewide-election-results/general-election-november-3-2026/statement-vote
   Certification announcement: https://www.sos.ca.gov/administration/news-releases-and-advisories/2026-news-releases-and-advisories/california-secretary-state-shirley-n-weber-phd-has-certified-results-november-3-2026-general-election
   - The certified YES/NO counts and percentages for the 14 propositions are committed as data, with the SoV
     source link and the certification date (2026-12-11). The raw SoV file is saved under data/raw (or its text,
     if over 5 MB, as the repo already does).
   - When that certified data exists for the current election, the results service serves it with status
     "certified" and stops fetching the live feed. Labels say "Certified results"; "Counting continues" and
     "precincts reporting" go away.
2. An outcome per proposition, "Passed" or "Failed", from the SoV's ballot measure results (all 14 are
   simple-majority measures; the outcome is taken from the SoV, not computed by us, and must agree with the
   counts or the build fails). PASSED and FAILED look identical (same size, weight, colour, position).
3. Home page (revised by owner 2026-12-17): the hero stays exactly as before certification (it gives the site its purpose and personality); the certified results section follows it, with the election-over line at its top.
4. My ballot: the "After election day / Voted by mail? / Track your ballot / Results" box and the
   "0 of 14 read / Ballot ready" tracker are removed once results are certified, replaced by one line:
   "This election is over. The Secretary of State certified the results on December 11, 2026."
   (linked to the certification announcement).
5. Proposition pages and Ask stay as the record; each statewide proposition page shows its outcome and the
   same one-line note.
6. Local measures: no certified local results in our data. Local measure pages say results come from the
   county, using the county elections office link the site already has.
7. Spanish and Traditional Chinese for every new or changed string.

## Non-goals
Anything about future elections (that is the separate "living site" design, next). No change to the cards'
official text, the Ask pipeline, or Bias Buster.

## Approach (my call)
- A: certified snapshot as committed data, read by the results service (chosen): reproducible, provenance in
  git, deploy carries it, no operator .env change.
- B: set TB_RESULTS_CERTIFIED=1 on the server: operator action, and keeps the December 3 feed numbers, which
  may differ from the certified SoV. Rejected.
- The switch for every "election is over" change is results status == "certified", so pre-election and
  election-night behaviour (and their tests) stay as they are.

## Left to the builder
Exact file names, how the SoV file is parsed, wording of the local-results line within the meaning above.
