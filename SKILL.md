---
name: jobs
description: Job-hunt assistant. `setup` builds your profile, master CV and targeting from your existing CV and a short interview; `daily` applies the user's `inbox.md` notes (applied/rejected/replies) to the pipeline, scores the day's fetched listings against criteria.md, writes a ranked digest and fully drafts the top 3–5 applications (tailored CV, cover letter, fit notes); `weekly` reviews the funnel and market and proposes targeting changes; `draft <url>` drafts one application from any listing; `answers <application>` drafts evidence-backed answers to an application form's questions; `prep <application>` prepares the next interview round; `offer <application>` records an offer, compares it and drafts replies; `status` summarises the pipeline. Never submits anything.
when_to_use: User says "/jobs", "/jobs setup|daily|weekly|status", "set up the job hunt", "draft an application for <url>", "score this job", "/jobs answers <company>", "answer these form questions", "/jobs prep <company>", "prepare for the interview with X", "/jobs offer <company>", "got an offer from X", "what's in my pipeline", "follow-ups due", "process the inbox". The daily/weekly runs are also launched headless by run-daily.sh (launchd).
argument-hint: "setup | daily | weekly | draft <url> | answers <application> | prep <application> | offer <application> | status"
model: opus
effort: high
allowed-tools: Read Edit Write Grep Glob WebFetch WebSearch AskUserQuestion Bash(python3 ~/.claude/skills/jobs/jobhunt.py *) Bash(curl -sL *)
---

# /jobs: find, score, draft. The user sends.

Arguments: $ARGUMENTS (default `status`; if the config below doesn't exist, run `setup` whatever the argument)

## Paths
Read the config first: `~/.config/jobhunt/config.toml` (or `$JOBHUNT_CONFIG`). It gives:
- `HUNT` = `hunt_dir`. Quote paths, they may contain spaces. Inside: `criteria.md` (preferences, rubric, CV rules), `sources.toml` (fetch sources + prefilter), `cv-master.html` (superset CV with provenance), `inbox.md` (the user's notes on what happened: see **Inbox**), `daily/`, `applications/`, `market/`, `Pipeline.base` (Obsidian views), `dashboard.md` (generated: never edit)
- `PROFILE` = the `profile` globs, relative to `HUNT` (default `profile/*.md`: `profile.md`, `stories.md`, `voice.md`). The only source of facts about the user. Read its **Corrections** section every time
- `[goal]`: `start`, `deadline`, `per_week` (dashboard pace and "days left")
- `STATE` = `~/.local/state/jobhunt/`: `new/<date>.tsv` (one row per new listing), `new/<date>.jsonl` (full listings), `runs.jsonl` (per-source fetch stats)
- Tool: `python3 ~/.claude/skills/jobs/jobhunt.py init|where|fetch|render|dashboard` (the headless wrapper runs fetch, render and dashboard; interactively you may run any)

**The tracker is the frontmatter of `HUNT/applications/*/job.md`** (one folder per application). Fields: `company, role, url, source, posted, salary, score, status, applied, reached, next_action, next_action_date, updated`. Status: `drafted → sent → screen → interview → offer | rejected | ghosted | withdrawn | skipped`. `applied` = YYYY-MM-DD or `unknown`; `reached` = furthest stage (`screen|interview|offer`), kept when the status turns `rejected`. To read the pipeline, `Grep` `^(company|status|applied|reached|next_action_date):` over `applications/*/job.md`.

## Hard rules
1. **Never submit, email or message anyone.** Output is drafts in `HUNT`; the user sends.
2. **Evidence only.** Every CV/cover-letter claim must trace to `cv-master.html` (`data-src`) or an [E] item in `PROFILE` (or an [I] item the profile explicitly clears). No new numbers, no inflated scope. If a listing wants something the user lacks, say so in `fit.md` → Gaps; never paper over it.
3. **Follow `criteria.md` → CV rules** (and any CV or cover-letter shape rules there) in every CV and cover letter (confidential employers, things never to state, location lines), and respect its hard-nos. Listings in another language the user works in (criteria.md → Languages) get the CV and cover letter in that language; everything else in English.
4. Only write inside `HUNT` (and, in `setup`, the profile files and the config). No secrets anywhere.

## setup
Goal: a working hunt dir whose profile, master CV and criteria are the user's own, with every fact traceable. Interactive only. Work in this order and tell the user where you are; they can stop and resume (`/jobs setup` again picks up the gaps).
1. **Prerequisites**: `python3 ~/.claude/skills/jobs/jobhunt.py where`. A Python error about `tomllib` means python3 is older than 3.11: tell the user to install a newer one (e.g. `brew install python` or `mise use -g python@3.13`) and stop. A "config not found" message means a fresh setup: go on.
2. **Hunt dir**: if no config, ask where the data should live (suggest `~/JobHunt`, or a folder inside their Obsidian vault for the Kanban views), then `jobhunt.py init "<dir>"`. It copies the templates (an example persona "Alex Example") and writes the config. If a config exists, read it and only fill gaps.
3. **Inputs**: ask for everything that holds facts: CV(s) (PDF/DOCX/MD paths), the LinkedIn profile PDF ("More → Save to PDF"), GitHub/portfolio URLs, certificates, and 3–5 samples of their own writing (past cover letters, emails, posts). Read them all. Where sources disagree (dates, titles, numbers), collect the conflicts.
4. **Profile** (`PROFILE`, replacing the example text): identity and contact line; situation; one block per role with achievement bullets; headline numbers; skills matrix (Strong / Working / Not claimed); public proof. Mark each claim [E] with where the proof lives, or [I]. Ask the user to resolve every conflict from step 3, and record the resolutions under **Corrections**. Ask which [I] claims they are comfortable using. Never invent a number or soften a gap: write `TODO(ask)` where you don't know.
5. **Interview** for `criteria.md` with `AskUserQuestion`, a few questions at a time (offer concrete options from what you read): goal and deadline; volume per day; pay floor and target, currency, net vs gross and how their tax/contract situation converts; role families; domains; work modes, location, time zone, work authorisation and relocation; languages; hard-nos (incl. application processes they refuse); CV rules (confidential employers and how to name them, anything never to state, how to describe weak skills); ready answers (why available, notice, salary question, gaps). Write `criteria.md` in the template's structure, keeping the rubric weights unless they ask to change them. Update the config `[goal]`.
6. **Stories** (`stories.md`): draft 6–10 STAR stories from the profile, numbered S1…, each claim marked [E]/[I]. Ask the user for missing results; mark the rest `TODO(ask)`.
7. **Voice** (`voice.md`): describe their patterns from the writing samples (openers, sentence length, how they hedge, phrases they use and avoid) and write the rules. No samples → keep the template rules and say so.
8. **Master CV** (`cv-master.html`): rebuild from the profile in the template's structure and classes. Include more than fits on a page (it's the menu), `data-src` on every bullet and the Profile paragraph, `opt` on the secondary bullets, headline and where-line variants as comments (one per role family / work mode from criteria.md). Contact details only as given in the profile.
9. **Sources** (`sources.toml`): tune `stack` (their technologies and role words), `title_role`/`title_exclude` (families and hard-nos), `location_exclude`/`location_allow` (where they can and can't work), `himalayas_country` (their country code), the board queries (every source starts on: set one to `[]`/`false` only when it can't serve them), `habr_queries` and `getmatch_queries` (off if they don't work in Russian), `headhunter_host`/`headhunter_area`/`headhunter_roles` (point them at their country when an hh.ru-family site covers it: Georgia, Kazakhstan, Belarus…; otherwise off), and suggest 5–15 ATS companies in their field; check each feed URL returns jobs (WebFetch) before adding it. Keep filters loose.
10. **Verify**: `jobhunt.py fetch`. Report fetched / new per source. 0 new → filters too strict or a source error; > 600 new → too loose (the daily triage reads every row); adjust once and re-run. Then `jobhunt.py dashboard`.
11. **Finish** with a short checklist: the `TODO(ask)` items left (with file and line); "review every line of profile.md and cv-master.html: the agent only knows what's written there"; try `/jobs draft <url>` on a real listing and read the result; when happy, schedule the daily run with `~/.claude/skills/jobs/install.sh` (SETUP.md → Schedule).

## daily
1. Read `criteria.md`, the pipeline (application frontmatter), `PROFILE` (skills matrix, Corrections), then `STATE/new/<today>.tsv`. If it's missing and you can run Bash, run `jobhunt.py fetch`; else write the digest with "no fetch today" and stop. Before triage, process `inbox.md` (see **Inbox**) so the pipeline you score against is current.
2. **Triage every row** of the TSV against the rubric (title/company/location/salary/snippet are enough for most). Shortlist ≤ 25 plausible ones and read their full listing: `Grep` the jsonl for the id (`"id": "<id>"`). Apply criteria.md → **Must-have gate** before scoring, and → **Ask first** to location near-misses (when criteria.md has those sections). Score each shortlisted listing 0–100 with a one-line why and red flags. Skip companies that already have an application folder dated in the last 60 days.
3. **Draft the top 3–5 at or above the draft threshold that pass the must-have gate** (criteria.md; fewer if fewer qualify). Gate failures and "Ask first" listings are never drafted here. For each, create `HUNT/applications/<YYYY-MM-DD>-<company-slug>-<role-slug>/`:
   - `job.md`: frontmatter (`company, role, url, source, posted, salary, score, status: drafted, next_action: review + send, next_action_date: <today>, updated: <today>`) + the full listing text (listings disappear). This frontmatter **is** the pipeline entry.
   - `fit.md`: score breakdown; requirement → evidence table (cite `data-src` / profile section); **Gaps** + honest framing; which stories (S1…) to tell; likely screening questions with draft answers (incl. salary: criteria.md → Ready answers); red flags / questions to ask; **How to apply** (exact URL, what goes in which field, a 3–4 sentence "why me" for form boxes).
   - `cv.html`: copy `cv-master.html`, then tailor: headline + where-line variant, rewrite Profile for this listing, keep/reorder bullets so the listing's needs come first, drop irrelevant `opt` bullets, reorder Skills. Keep `data-src` attributes. Target 1 page (lead roles: up to 2). Mirror the listing's own terms where they are true.
   - `cover-letter.html`: same `<style>` block as the CV; 180–280 words; follow `voice.md` (context first, concrete evidence, no AI tells); addressed to the company, names the role, ends with availability. No gap statements and no closing question about eligibility or location, even if `voice.md` says otherwise: gaps go in `fit.md` only. Skip only if the listing forbids cover letters (then note it in fit.md).
4. Don't write pipeline rows anywhere: the `job.md` frontmatter from step 3 is the entry. Never edit `dashboard.md`.
5. **Follow-ups**: follow criteria.md → **Follow-ups**. Without that section: list ones where `next_action_date` ≤ today, or `sent` with `applied` > 7 days ago. Either way, list `screen`/`interview` ones with `next_action_date` ≤ today or > 5 working days without `updated` changing. For each, draft a 2–4 sentence follow-up message inside the digest. **Interview prep**: each `screen`/`interview` application whose `next_action_date` falls between today and today + 2 days, and whose `prep.md` has no round for that date, gets one (see **prep**); list it under Do today.
6. Write `HUNT/daily/<YYYY-MM-DD>.md`:
   ```
   ---
   updated: <today>
   tags: [job-hunt]   (if criteria.md's frontmatter has `type` or other tags, copy them)
   ---
   # Jobs — <today>
   **<new> new · <shortlisted> shortlisted · <drafted> drafted · <due> follow-ups due**
   ## Do today        (numbered: review+send each draft with its link; send each follow-up; read each new prep round; answer each `→ ?` inbox line)
   ## Inbox            (one line per processed inbox entry: what changed, with the folder link; then the lines left with `→ ?`; omit if the inbox was empty)
   ## Drafted          (table: score | company | role | where/pay | folder link)
   ## Next up (≥ threshold, not drafted)   (table, max 10; one line why)
   ## Ask first        (location near-misses per criteria.md: company | role | why it fits | the 3-sentence message to send)
   ## Stretch (warm intro only)     (≥ threshold but fails the must-have gate: company | role | the requirement it fails; max 5)
   ## Worth a look (55 to threshold)       (table, max 10)
   ## Follow-ups       (row + drafted message)
   ## Skipped          (one line: counts by reason, e.g. "312 off-target title (prefilter), 40 hard-no location, …")
   ## Source health    (from the last runs.jsonl line: errors, sources with 0 new; an error starting "partial:" kept the rows read before it and names the failing ATS org or page: say which org to drop or check)
   ```
   Link application folders with relative markdown links (`[fit](../applications/<dir>/fit.md)`).
7. PDFs: if you can run Bash, `jobhunt.py render`; otherwise the wrapper renders after you finish. Don't mention PDFs in the digest.
8. Last line of your final reply, exactly: `JOBS: <new> new · <drafted> drafted · <due> follow-ups`.

## weekly (Mondays, after daily)
Write `HUNT/market/<YYYY>-W<ww>.md` (same frontmatter style):
- **Funnel vs deadline**: counts by status from the application frontmatter (the KPI row of `dashboard.md` has them); sent this week; response rate (screen+ / sent); weeks left to `goal.deadline`; applications needed at the current response rate to reach ~3 final rounds.
- **Yield by source and family**: from the last 7 digests + `runs.jsonl`: new, ≥ threshold, drafted, sent, replies. Name sources/ATS orgs that produced nothing in 3 weeks.
- **Market read**: the requirements that recur across ≥ 55 listings, pay ranges actually seen per family, which family converts best. Use WebSearch for 1–3 questions the data raises and cite sources with dates.
- **Proposals** (never applied automatically): concrete `sources.toml` diffs (new ATS orgs to verify, with the feed URL; orgs to drop; filter tweaks), `criteria.md` rubric tweaks, `cv-master.html` improvements, profile gaps worth fixing (e.g. a cert, a public repo). The user approves in an interactive session.

## draft <url>
Fetch the listing (WebFetch, or `curl -sL <url>` and strip HTML), score it with the rubric, and produce the same folder as daily step 3 even if the score is below the threshold or the must-have gate fails (the user asked; name the failed requirement at the top of `fit.md`). Its `job.md` frontmatter is the pipeline entry. Print the folder path.

## answers <application>
Draft answers to an application form's questions. Input: the application folder (or a company name: find its folder under `applications/`) plus the questions, as a pasted list or a screenshot. No folder → ask for the listing URL and run `draft <url>` first.
1. Read that application's `job.md` and `fit.md` (incl. any earlier **Form answers**: stay consistent with them), `PROFILE` (Corrections, stories), `cv-master.html`, criteria.md → **Ready answers** (salary, notice, availability) and → CV rules, and `voice.md`.
2. Answer each question from those sources only (hard rule 2). If a question can't be answered from them, say so and write a `TODO(<what's missing>)` placeholder instead of an answer; never make one up.
3. Respect each field's character limit (read it from the screenshot or the list); with no limit, 2–4 sentences. Answer in the language the form or recruiter uses.
4. Output, per question: the question, then the answer as a plain paragraph or a code block ready to paste, with its character count (e.g. `412/500 chars`). No blockquotes and no Markdown inside the answers.
5. Append the final answers to that application's `fit.md` under `## Form answers` with a `### <today>` heading (create the section if missing; never rewrite earlier entries).
Never fill in or submit the form (hard rule 1).

## prep <application> [round notes]
Prepare the next interview round. Input: the application folder (or a company name) plus anything known about the round (date and time, type such as recruiter / technical / system design / final, who, the invite text). Missing details: use `next_action` / `next_action_date` from `job.md`; interactively, ask once for what's still unknown.
1. Read the application's `job.md` (the listing), `fit.md` (requirement → evidence table, Gaps, Notes, Form answers), any earlier `prep.md` rounds, `PROFILE` (Corrections, stories), criteria.md → **Ready answers**, and `voice.md`.
2. Append to `applications/<dir>/prep.md` (create it with the same frontmatter style; never rewrite earlier rounds) a section `## Round <n>: <YYYY-MM-DD HH:MM> · <type> · <who>`, with:
   - **Getting ready**: at most 6 checklist lines for this round (what to re-read, what to have open, what to practise).
   - **Likely questions**: 6–10, chosen for the round type and the listing's requirements. Each maps to a story (S1…) or an evidence row, with a 2-sentence answer outline. A question with no evidence gets `TODO(<what's missing>)`, never an invented answer.
   - **Gaps they'll probe**: from `fit.md` → Gaps, each with the honest framing.
   - **Questions to ask them**: 3–5, specific to this company and round.
   - **Company brief**: 3–5 facts from WebSearch (product, size, funding or ownership, recent news, engineering blog), each with source and date.
   - **Logistics**: the time in the user's time zone and the interviewer's, the format or link if known, and what to send afterwards.
3. Evidence only (hard rule 2): the answer outlines use only `PROFILE`, `cv-master.html` and the application's own notes.
4. If the round's date isn't in `job.md` yet, set `next_action: <type> interview` and `next_action_date: <date>`.

## offer <application>
Record an offer, compare it, and draft replies. Input: the application (or company) plus the offer as text or a screenshot. Inbox lines that report an offer ("offer from X: €5k gross/month") run this too.
1. Set `status: offer` (see **Status updates**). In that application's `fit.md`, write or update `## Offer` with only the terms given: base, currency, period, gross or net, contract type, bonus or equity, start date, reply deadline, anything else stated. Write `TODO(ask)` for what's missing; never assume a term.
2. **Compare**: convert to net per month with criteria.md → **Money** (mark the conversion unverified when criteria.md does); put it against the floor and the target; place it in the listing's posted range (in `job.md`) as low, middle, high or above. If other applications are at `offer`, add a side-by-side table (net/month, contract, start, deadline, open questions).
3. **Draft replies** under `### Replies`, one each: accept; negotiate (name one number, anchored to the target and to evidence from `PROFILE`, never an invented competing offer); ask for time until a date before the deadline. Follow `voice.md`; 4–8 sentences each.
4. Never send anything (hard rule 1). Give the user the deadline and the open `TODO(ask)` items.

## Status updates the user reports ("Acme replied", "rejected by X", "sent Y")
`status` must be one of the allowed values above; anything else drops the application from Pipeline.base, the dashboard and the follow-ups (the dashboard lists it under "Needs action" as needs fixing). "Applied", "submitted", "mark as applied" and "sent" all mean `status: sent` + `applied: <date>`.
Edit that application's `job.md` frontmatter: `status`, `updated: <today>`; on `sent` set `applied: <today>` (or the date given) and `next_action` / `next_action_date` per criteria.md → Follow-ups (without that section: `follow up if silent`, applied + 7); on `screen`/`interview`/`offer` also raise `reached`; on `rejected`/`ghosted`/`withdrawn` keep `reached` and remove `next_action*`. A company with no folder gets a stub `applications/<date>-<company>-<role>/job.md` (frontmatter + a short body). Then run `jobhunt.py dashboard` if you can run Bash.

## Inbox (`HUNT/inbox.md`)
The user writes free-text lines under `## New` during the day ("applied to Acme", "rejected by Globex", "Initech call Thu 15:00"). `daily` processes them first; so does any interactive request to "process the inbox". No `inbox.md` → nothing to do (don't create one).
1. For each line under `## New`, find the application: match the company in `applications/*/job.md` (several folders for one company → the one the role words match, else the most recent open one). Lines about a company with no folder that report an application or a reply get the stub from **Status updates**.
2. Apply it as a status update (section above). The date is the one in the line, or the nearest `### YYYY-MM-DD` heading above it; without either, use yesterday in `daily` (the user wrote it the day before) and today interactively. A scheduled call or interview → `screen`/`interview` with `next_action` naming it and `next_action_date` = its date. An offer → **offer** steps 1–3. Anything else useful (a recruiter's name, salary they quoted, feedback) → append to that application's `fit.md` under `## Notes` with the date.
3. Move each handled line from `## New` to the top of `## Processed` as `- <today>: <the line as written> → <what you changed> ([<folder>](applications/<folder>/job.md))`. Never rewrite or drop the user's words.
4. A line you can't act on (no matching application and not an application/reply, ambiguous company, unclear outcome) stays under `## New` with ` → ? <what you need>` appended (replace an earlier `→ ?` note, don't stack them). Preference changes ("no more gambling companies") are never applied to `criteria.md` or `sources.toml`: move the line to `## Processed` with `→ proposal in digest` and put the concrete diff in the digest's Inbox section.

## status
If you can run Bash, run `jobhunt.py dashboard` first. Read `dashboard.md`, the latest `daily/` digest and the last `runs.jsonl` line. Reply in ≤ 10 bullets: counts by status, follow-ups due today, drafts waiting > 2 days, last fetch health, days left to `goal.deadline`.
