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
- Someone is surprised that a testimonial is permanent: the consent text must say it can't be withdrawn.
- Visitors' words are sent to any third party.

## Rulings by the owner (22 Nov 2026)

| Ruling | Reason | Cost if wrong |
|---|---|---|
| Testimonials are published on the site and outside it | Real voices for the project | Consent text must cover both; low |
| Credit is role and city only, plus month and year | Real-sounding, no names, safe for teenagers | Less warm than a first name; can add later with new consent |
| Month and year, not the exact date | Reads naturally, shares less | None |
| "Did it help?" is Yes or No only | Simple, one tap | No nuance; the free text covers it |
| All feedback is kept indefinitely: text, date, kind, page, role, city and any email (replaces the earlier 60 and 180 days) | The owner wants the history of what people asked for; giving an email is the visitor's choice, stated next to the field | A permanent, growing set of emails, many from teenagers, is the most valuable thing on the server to an attacker; a leak can't be undone. Mitigated by the private 0600 file, no web read path for emails, and `delete <id>` |
| No removal requests: a published testimonial can't be withdrawn | Owner's ruling, 22 Nov 2026 | Someone (possibly a teenager) regrets a quote and can't take it back; mitigated by no identifying details, an explicit consent line, and the owner can still unpublish at their own discretion |
| Approval by a script on the server (approach A) | No login page on the internet to attack | Approving needs a terminal; an admin page can come later |

## Approaches considered

- **A. Private storage, approval by a script on the server (chosen).** Feedback is stored in the same private
  SQLite file as problem reports, in its own tables. The owner lists, approves, trims and removes testimonials
  with an operator script. The site reads approved testimonials only. Reuses tested protections; no new
  attack surface. Cost: approving needs a terminal.
- **B. Admin page on the site behind sign-in.** Convenient from a phone, but a login page on the public internet
  becomes the most attractive target; sign-in is closed and would need hardening (two-step login, lockouts,
  audit log). Rejected for now.
- **C. Approved testimonials as a file in the public repo.** Simple and reviewable, but anything committed stays
  in public git history forever, so the owner could never unpublish a testimonial that turns out to be a
  problem, and every approval would need a deploy. Rejected.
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
Your email, if you'd like a reply [            ]  (optional; kept with your message)

  (only when "Kind words" is chosen)
  [ ] ThinkBallot may publish what I wrote, on its website and in material about ThinkBallot,
      credited only as my role, my city and the month, like "First-time voter, San Jose · November 2026".
      I understand that once it's published, it can't be withdrawn.
  [ ] I'm 13 or older.
  Your city (optional) [ San Jose ]

Please don't tell us how you voted or plan to vote, and don't include names, addresses or phone numbers.
[ Send ]
Feedback, and any email you give, is kept and never shown on the site. Kind words you let us publish are
shown without your email; once published, they can't be withdrawn.
```

### Preview before sending (owner's request, 24 Nov 2026)

"Send" does not save. It shows a preview of exactly what will be stored, and nothing is saved until the visitor
presses "Confirm and send". "Change it" returns to the form with everything still filled in.

```
Check before sending
Kind: Kind words          Page: -          Who you are: First-time voter          Email: (none)
Your message:
  "I finally understood Prop 3 before talking about it with my parents."

How it would appear on ThinkBallot if we publish it:
  ┃ I finally understood Prop 3 before talking about it with my parents.
  ┃ — First-time voter, San Jose · November 2026

Once published, it can't be withdrawn.
[ Change it ]   [ Confirm and send ]
```

- The published-look block appears only for kind words with both boxes ticked; it uses the same template code as
  the About page, so the preview and the real thing can't differ. Other kinds show only the summary.
- No server-side draft: the preview page carries the fields in hidden inputs, and "Confirm and send" validates
  everything again from scratch (CSRF, trap, lengths, lists, consent rules, rate limits), so an edited hidden
  field is treated like any other input. Rate limits count only confirmed sends.
- Validation errors are shown on the form, before the preview, so a preview is always sendable.
- The preview page is `noindex` and not cached (`Cache-Control: no-store`), since it can hold an email address.
- Analytics: "preview shown" and "confirmed" events with the kind only.

"Who are you?" list: Rather not say (default), First-time voter, Voter, Student, Parent, Teacher, Journalist,
Other. In a published credit, "Rather not say" and "Other" are shown as "Reader" (my call: every credit has a
role; the explicit "Voter" role still shows "Voter"). With no city the credit is "— First-time voter · November 2026".

The "Did it help?" buttons are their own small form below the feedback form (it posts on its own and shows "Thanks" in place;
below, so that answering never wipes what was typed above); the visitor may answer and leave, or go on to the form. Without JavaScript it posts and returns to the page
with a thank-you line (the redirect ends in `#helped`, so the browser lands on it).

## How it works

### Storage (in the existing private problem-reports SQLite file; created 0600 as today)

- `feedback`: id, created (UTC, seconds), kind, page, message, role, contact, lang,
  consent (0/1), over13 (0/1), city, status (`new` | `approved`), approved_text, approved_at.
- `helped`: day (UTC date), lang, yes count, no count. **Counts only**: no row per visitor, no IP, no visitor
  number. Kept indefinitely (aggregate, nothing personal).
- Retention (owner's ruling, 22 Nov 2026): **every `feedback` row is kept indefinitely**, including the email.
  Nothing expires, so a testimonial waiting with consent simply waits for approval (the earlier 60/180-day rules
  are gone). The email is never shown on the site, never exported, and never read by the web process; approval
  keeps it. Rows are deleted only by the owner (`delete <id>`, for example a message where someone typed their
  name or phone number; `unpublish <id>` deletes a published testimonial). `/report` keeps its own 60 days,
  unchanged.

### Validation (server side; the browser checks are only a convenience)

- CSRF token and the hidden trap field, as `/report`. Kinds and roles only from the fixed lists.
- Text cleaned with `reports.clean` (one character per line break, control characters removed).
- Lengths: message 10–1500 characters (kind words 10–500, my call: a testimonial should be quotable), page as
  `/report` (a path on this site only), city 0–40 characters of letters, spaces, `-`, `'` and `.`, contact 0–200
  and must look like an email if given.
- Kind words with consent: both boxes must be ticked (email stays optional); otherwise the form returns with a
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
  web archives, printed material) are out of ThinkBallot's hands; with no removal requests this is covered by
  the consent line "once it's published, it can't be withdrawn".
- The web process reads approved rows only (a read query on the same file); a read failure hides the section and
  never breaks the page.

### Operator script

The rules (approve only with consent and 13+, the trim check, unpublish, delete, export without emails) live in a public
module in this repo with tests. The private operator script is a thin wrapper that calls it on the server as the
product user, like the existing report reader (my call: the rules are reviewable and tested; no hosting details
in the repo). Commands:
- `delete <id>`: deletes any feedback row (owner's choice; for personal details typed into a message).
- `list [days]`: new feedback, newest first, printed with non-printable characters escaped; then helped counts.
- `approve <id> [--text "<trimmed text>"]`: only for kind words with consent and 13+. A trimmed text must be the
  original with words removed (the script checks the words appear in order; "…" may mark a cut). It refuses
  anything else, so a testimonial can be shortened but never reworded.
  **Preview step (owner's request, 12 Dec 2026):** without `--confirm`, `approve` saves nothing. It prints the
  original next to the text to be published, then the testimonial exactly as the About page will show it, with
  its credit in English, Spanish and Chinese (rendered with the same template code as the site, shown as plain
  text), and a confirmation code: the first 8 hex characters of SHA-256 over the id and the exact text. Running
  `approve <id> [--text ...] --confirm <code>` saves it only if the code matches that id and text, so what gets
  published is exactly what was previewed. (Two runs rather than a y/N prompt because the wrapper feeds the
  script through stdin, so it can't also read a keyboard answer; my call.)
- `unpublish <id>`: the owner's own choice only (for example a quote that turns out to break the rules); deletes
  the row. Not offered to the public.
- `export`: prints approved testimonials with their credits (no emails) for use outside the site.

Removal requests are not supported (owner's ruling). The Feedback page, the consent line and the privacy page
say so; a request that arrives anyway is not acted on unless the owner decides to unpublish.

### Other changes

- Footer link "Feedback" next to "Report an error"; the feedback page is `noindex` like `/report`.
- Analytics logs only that feedback was sent and its kind, and that "Did it help?" was answered. It never logs
  the Yes or No, the message, page, role, city, email, or the consent and 13+ boxes. `static/app.js` logs every
  control's label by default, so these controls get an explicit opt-out, with a test that sending the form and
  answering Yes or No puts none of those values in the event log (my call, keeps "counts only" true).
- Privacy section (`neutral.html`, en/es/zh): a paragraph on feedback: it is kept with any email given, never
  shown on the site or shared; published testimonials, the credit format, and that they can't be withdrawn.
- All new strings in `catalogs/es.json` and `catalogs/zh.json`; the i18n tests must pass.

## Tests (at least)

Preview: nothing saved until confirm, confirm re-validates tampered hidden fields, "Change it" keeps every field, published-look block only with consent. Form: CSRF, trap field, every length limit, unknown kind or role, page outside the site, city characters, consent
without email or without 13+, rate limits per network and site-wide, failed save keeps text. Helped: counts by
day and language, no per-visitor row. Retention: feedback rows and emails are never deleted automatically; `/report` keeps its 60 days. About page: shows
only approved ones, escapes HTML, credit format in all three languages, survives a missing file. Script:
approve without --confirm saves nothing and prints the three-language preview; a wrong or stale code (text changed) is refused; approve refuses non-consent and reworded text, export never contains emails, delete and unpublish delete the row.

## Left to the builder

File and function names, the exact wording of hints (keep the voice of the existing pages), CSS, whether
`/feedback` and `/report` share helper code, and the order of the work.
