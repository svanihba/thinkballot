# Feedback page and testimonials: design

Date: 22 Nov 2026. Status: for the owner's approval (builder check done).

## Why

The owner wants to hear what people want from ThinkBallot, and to give people a place for complaints and kind
words. Kind words are **testimonials from real users**, to be published on the site and in ThinkBallot's own
material outside the site (for example applications and flyers).

"Report an error" (`/report`) stays as it is, for mistakes on a page and security problems. Feedback is about
the site as a whole: what people like, dislike and want next.

## Goals

- A `/feedback` page (en, es, zh) linked from the footer next to "Report an error".
- A one-tap **"Did ThinkBallot help you?"** with exactly two answers, Yes and No.
- A feedback form with these kinds:
  1. An idea for the site
  2. A complaint (accessibility problems belong here; the hint says so)
  3. Kind words (a testimonial)
  4. It felt one-sided (asks which page)
  5. It was hard to understand (asks which page)
  6. A translation problem (asks which page; shown on es and zh pages and on en)
- An optional "Who are you?" for every kind, from a fixed list (below).
- Testimonials, with the writer's consent and the owner's approval, shown on the About page as
  "— First-time voter, San Jose · November 2026" and exportable for material outside the site.
- As secure as `/report`: nothing a visitor types can run, inject, flood or identify anyone.

## Non-goals

- No public comments, replies, ratings of other people's feedback, or accounts.
- No admin page on the website (ruled by the owner: approval is by a script on the server).
- No email notifications (the site has no outgoing mail; the owner reads feedback with the script).
- No per-proposition "was this helpful" button (may come later; not part of this work).
- No translation of testimonials. A testimonial is shown in the words and language it was written in.

## Anti-goals (a failure even if it works)

- The page becomes a place to argue about how to vote, or a published testimonial praises or attacks a side.
- Anything published identifies a person, above all a minor: no names, schools, emails, ages or exact dates.
- Someone cannot take back their testimonial, or it survives somewhere after they asked for it to go.
- Visitors' words are sent to any third party.

## Rulings by the owner (22 Nov 2026)

| Ruling | Reason | Cost if wrong |
|---|---|---|
| Testimonials are published on the site and outside it | Real voices for the project | Consent text must cover both; low |
| Credit is role and city only, plus month and year | Real-sounding, no names, safe for teenagers | Less warm than a first name; can add later with new consent |
| Month and year, not the exact date | Reads naturally, shares less | None |
| "Did it help?" is Yes or No only | Simple, one tap | No nuance; the free text covers it |
| Testimonials waiting with consent are kept 180 days, other feedback 60 | Approval is manual and nobody is notified | Email held longer; privacy page states two periods |
| Approval by a script on the server (approach A) | No login page on the internet to attack | Approving needs a terminal; an admin page can come later |

## Approaches considered

- **A. Private storage, approval by a script on the server (chosen).** Feedback is stored in the same private
  SQLite file as problem reports, in its own tables. The owner lists, approves, trims and removes testimonials
  with an operator script. The site reads approved testimonials only. Reuses tested protections; no new
  attack surface. Cost: approving needs a terminal.
- **B. Admin page on the site behind sign-in.** Convenient from a phone, but a login page on the public internet
  becomes the most attractive target; sign-in is closed and would need hardening (two-step login, lockouts,
  audit log). Rejected for now.
- **C. Approved testimonials as a file in the public repo.** Simple and reviewable, but a removed testimonial
  stays in public git history forever, which breaks the promise that people can take it back. Rejected.
- Outside form services (for example Google Forms): rejected, they send visitors' words to a third party.

## What the page looks like

```
Feedback
Tell us what you think of ThinkBallot.

Did ThinkBallot help you?   [ Yes ]  [ No ]

What would you like to tell us?
  ( ) An idea for the site   ( ) A complaint   ( ) Kind words
  ( ) It felt one-sided      ( ) It was hard to understand   ( ) A translation problem
Which page? [ /prop/prop-1            ]   (only for one-sided, hard to understand, translation)
[ Your message                                              ]
Who are you? [ Rather not say ▾ ]  (optional)
Your email, if you'd like a reply [            ]  (optional; required for kind words you let us publish)

  (only when "Kind words" is chosen)
  [ ] ThinkBallot may publish what I wrote, on its website and in material about ThinkBallot,
      credited only as my role, my city and the month, like "First-time voter, San Jose · November 2026".
  [ ] I'm 13 or older.
  Your city (optional) [ San Jose ]

Please don't tell us how you voted or plan to vote, and don't include names, addresses or phone numbers.
[ Send ]
Feedback is kept for 60 days and never shown on the site. Kind words you let us publish are kept up to
180 days while we review them, then while they're published; ask us any time to remove them.
```

"Who are you?" list: Rather not say (default), First-time voter, Voter, Student, Parent, Teacher, Journalist,
Other. In a published credit, "Rather not say" and "Other" are shown as "Voter" (my call: every credit has a
role). With no city the credit is "— First-time voter · November 2026".

The "Did it help?" buttons are their own small form at the top (it posts on its own and shows "Thanks" in place);
the visitor may answer and leave, or go on to the form. Without JavaScript it posts and returns to the page
with a thank-you line.

## How it works

### Storage (in the existing private problem-reports SQLite file; created 0600 as today)

- `feedback`: id, created (UTC, seconds), kind, page, message, role, contact, lang,
  consent (0/1), over13 (0/1), city, status (`new` | `approved` | `removed`), approved_text, approved_at.
- `helped`: day (UTC date), lang, yes count, no count. **Counts only**: no row per visitor, no IP, no visitor
  number. Kept indefinitely (aggregate, nothing personal).
- Retention: every `feedback` row is deleted 60 days after `created`, with two exceptions. Kind words with
  consent and 13+ that are still waiting for approval are kept **180 days** (owner's ruling, 22 Nov 2026: nobody
  is notified of new feedback, so 60 days could lose testimonials; cost if wrong: an email held longer than
  needed, and a second retention rule on the privacy page). And an `approved` testimonial is kept while published.
  An approved testimonial (with its email, kept only so a removal request can be matched) is kept while it is
  published. A removed testimonial is deleted outright, not kept as `removed` (my call; `removed` exists only
  as a transient state inside the script's transaction, or is dropped from the schema if the builder prefers).
  Deletion runs on every save and when the form is opened, as `/report` does.

### Validation (server side; the browser checks are only a convenience)

- CSRF token and the hidden trap field, as `/report`. Kinds and roles only from the fixed lists.
- Text cleaned with `reports.clean` (one character per line break, control characters removed).
- Lengths: message 10–1500 characters (kind words 10–500, my call: a testimonial should be quotable), page as
  `/report` (a path on this site only), city 0–40 characters of letters, spaces, `-`, `'` and `.`, contact 0–200
  and must look like an email if given.
- Kind words with consent: both boxes must be ticked and an email given; otherwise the form returns with a
  message and keeps what was typed. Kind words without consent are accepted and stay private.
- Rate limits: per network 5 per hour for feedback and 20 per hour for "Did it help?"; site-wide caps separate
  from `/report`'s so neither can block the other (feedback 200/hour, helped 2000/hour).
- A failed save keeps the text and asks to try again (as `/report`).

### Showing testimonials

- The About page gets a "What people say" section after the existing text, only when at least one is approved.
  Newest first, at most 6 (my call). Each is a `<blockquote lang="xx">` with the approved text and the credit.
  Shown on all three language versions in their original language.
- Text is plain text only: autoescaped, line breaks kept, no links made clickable.
- The credit (role, "·", month and year) is written in the language of the page; `export` writes it in the
  testimonial's own language (my call).
- Copies: the About page gets `<meta name="robots" content="noarchive">` and the section `data-nosnippet`, so
  search engines don't keep cached copies or quote testimonials in results. Copies others make (screenshots,
  web archives, printed material) can't be recalled; the consent text says so plainly: "If you ask us to remove
  it, we'll take it off our site and out of new material, but we can't recall copies already made." (my call:
  honest over promising).
- The web process reads approved rows only (a read query on the same file); a read failure hides the section and
  never breaks the page.

### Operator script

The rules (approve only with consent and 13+, the trim check, remove deletes the email, export) live in a public
module in this repo with tests. The private operator script is a thin wrapper that calls it on the server as the
product user, like the existing report reader (my call: the rules are reviewable and tested; no hosting details
in the repo). Commands:
- `list [days]`: new feedback, newest first, printed with non-printable characters escaped; then helped counts.
- `approve <id> [--text "<trimmed text>"]`: only for kind words with consent and 13+. A trimmed text must be the
  original with words removed (the script checks the words appear in order; "…" may mark a cut). It refuses
  anything else, so a testimonial can be shortened but never reworded.
- `remove <id>`: deletes the testimonial and its email at once.
- `export`: prints approved testimonials with their credits (no emails) for use outside the site.

Removal requests arrive through the Feedback form or "Report an error" (kind "Something else"); the owner matches
the email and runs `remove`. Testimonials already printed in outside material are removed from the next edition;
the consent text and privacy page say so.

### Other changes

- Footer link "Feedback" next to "Report an error"; the feedback page is `noindex` like `/report`.
- Analytics logs only that feedback was sent and its kind, and that "Did it help?" was answered. It never logs
  the Yes or No, the message, page, role, city, email, or the consent and 13+ boxes. `static/app.js` logs every
  control's label by default, so these controls get an explicit opt-out, with a test that sending the form and
  answering Yes or No puts none of those values in the event log (my call, keeps "counts only" true).
- Privacy section (`neutral.html`, en/es/zh): a paragraph on feedback, the 60 days, published testimonials, the
  credit format, and how to remove one.
- All new strings in `catalogs/es.json` and `catalogs/zh.json`; the i18n tests must pass.

## Tests (at least)

Form: CSRF, trap field, every length limit, unknown kind or role, page outside the site, city characters, consent
without email or without 13+, rate limits per network and site-wide, failed save keeps text. Helped: counts by
day and language, no per-visitor row. Retention: 60-day deletion; consented testimonials waiting kept to 180 days then deleted; approved ones kept. About page: shows
only approved ones, escapes HTML, credit format in all three languages, survives a missing file. Script:
approve refuses non-consent and reworded text, remove deletes the email.

## Left to the builder

File and function names, the exact wording of hints (keep the voice of the existing pages), CSS, whether
`/feedback` and `/report` share helper code, and the order of the work.
