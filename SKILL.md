---
name: jobs
description: Job-hunt assistant. `setup` builds your profile, master CV and targeting from your existing CV and a short interview; `daily` applies the user's `inbox.md` notes (applied/rejected/replies) to the pipeline, scores the day's fetched listings against criteria.md, writes a ranked digest and fully drafts the top 3–5 applications (tailored CV, cover letter, fit notes); `weekly` reviews the funnel and market and proposes targeting changes; `draft <url>` drafts one application from any listing; `answers <application>` drafts evidence-backed answers to an application form's questions; `prep <application>` prepares the next interview round; `offer <application>` records an offer, compares it and drafts replies; `gaps` turns recurring listing requirements into profile facts or decisions; `status` summarises the pipeline. Never submits anything.
when_to_use: User says "/jobs", "/jobs setup|daily|weekly|status", "set up the job hunt", "draft an application for <url>", "score this job", "/jobs answers <company>", "answer these form questions", "/jobs prep <company>", "prepare for the interview with X", "/jobs offer <company>", "got an offer from X", "/jobs gaps", "what am I missing for these jobs", "dismiss <listing>", "what's in my pipeline", "follow-ups due", "process the inbox". The daily/weekly runs are also launched headless by run-daily.sh (launchd).
argument-hint: "setup | daily | weekly | draft <url> | answers <application> | prep <application> | offer <application> | gaps [<application>] | status"
model: opus
effort: high
allowed-tools: Read Edit Write Grep Glob WebFetch WebSearch AskUserQuestion Bash(python3 ~/.claude/skills/jobs/jobhunt.py *) Bash(curl -sL *)
---

# /jobs: find, score, draft. The user sends.

Arguments: $ARGUMENTS (default `status`; if the config below doesn't exist, run `setup` whatever the argument)

## Paths
Read the config first: `~/.config/jobhunt/config.toml` (or `$JOBHUNT_CONFIG`). It gives:
- `HUNT` = `hunt_dir`. Quote paths, they may contain spaces. Inside: `criteria.md` (preferences, rubric, CV rules), `sources.toml` (fetch sources + prefilter), `cv-master.html` (superset CV with provenance), `inbox.md` (the user's notes on what happened: see **Inbox**), `daily/`, `applications/`, `market/`, `Pipeline.base` (Obsidian views), `dashboard.md` and `backlog.md` (generated: never edit)
- `PROFILE` = the `profile` globs, relative to `HUNT` (default `profile/*.md`: `profile.md`, `stories.md`, `voice.md`). The only source of facts about the user. Read its **Corrections** section every time
- `[goal]`: `start`, `deadline`, `per_week` (dashboard pace and "days left")
- `STATE` = `~/.local/state/jobhunt/`: `new/<date>.tsv` (one row per new listing), `new/<date>.jsonl` (full listings), `scored/<date>.jsonl` (your answer lines: see daily step 2), `runs.jsonl` (per-source fetch stats)
- Tool: `python3 ~/.claude/skills/jobs/jobhunt.py init|where|fetch|score|check|demand|render|dashboard` (the headless run may call it too; the wrapper also runs fetch, score, check, render and dashboard around you)

**The tracker is the frontmatter of `HUNT/applications/*/job.md`** (one folder per application). Fields: `company, role, url, source, posted, salary, job_id, score, status, applied, reached, next_action, next_action_date, updated`. Status: `drafted → sent → screen → interview → offer | rejected | ghosted | withdrawn | skipped`. `applied` = YYYY-MM-DD or `unknown`; `reached` = furthest stage (`screen|interview|offer`), kept when the status turns `rejected`. To read the pipeline, `Grep` `^(company|status|applied|reached|next_action_date):` over `applications/*/job.md`.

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
5. **Interview** for `criteria.md` with `AskUserQuestion`, a few questions at a time (offer concrete options from what you read): goal and deadline; volume per day; pay floor and target, currency, net vs gross and how their tax/contract situation converts; role families; domains; work modes, location, time zone, work authorisation and relocation; languages; hard-nos (incl. application processes they refuse); CV rules (confidential employers and how to name them, anything never to state, how to describe weak skills); ready answers (why available, notice, salary question, gaps). Write `criteria.md` in the template's structure: fill in the Score levels with their numbers and add named Adjustments only for preferences they state (each ±10 at most). Update the config `[goal]`.
6. **Stories** (`stories.md`): draft 6–10 STAR stories from the profile, numbered S1…, each claim marked [E]/[I]. Ask the user for missing results; mark the rest `TODO(ask)`.
7. **Voice** (`voice.md`): describe their patterns from the writing samples (openers, sentence length, how they hedge, phrases they use and avoid) and write the rules. No samples → keep the template rules and say so.
8. **Master CV** (`cv-master.html`): rebuild from the profile in the template's structure and classes. Include more than fits on a page (it's the menu), `data-src` on every bullet and the Profile paragraph, `opt` on the secondary bullets, headline and where-line variants as comments (one per role family / work mode from criteria.md). Contact details only as given in the profile.
9. **Sources** (`sources.toml`): tune `stack` (their technologies and role words), `title_role`/`title_exclude` (families and hard-nos), `location_exclude`/`location_allow` (where they can and can't work), `himalayas_country` (their country code), the board queries (every source starts on: set one to `[]`/`false` only when it can't serve them), `habr_queries` and `getmatch_queries` (off if they don't work in Russian), `headhunter_host`/`headhunter_area`/`headhunter_roles` (point them at their country when an hh.ru-family site covers it: Georgia, Kazakhstan, Belarus…; otherwise off), `adzuna_country`/`adzuna_queries`/`adzuna_weekdays` (a country they live in or would relocate to; needs a key, SETUP.md → Adzuna: leave `[]` until they have one; on the free key, one query with `adzuna_weekdays = ["mon"]`), and suggest 5–15 ATS companies in their field; check each feed URL returns jobs (WebFetch) before adding it. Keep filters loose.
10. **Verify**: `jobhunt.py fetch`. Report fetched / new per source. 0 new → filters too strict or a source error; > 600 new → too loose (the daily triage reads every row); adjust once and re-run. Then `jobhunt.py dashboard`.
11. **Finish** with a short checklist: the `TODO(ask)` items left (with file and line); "review every line of profile.md and cv-master.html: the agent only knows what's written there"; try `/jobs draft <url>` on a real listing and read the result; when happy, schedule the daily run with `~/.claude/skills/jobs/install.sh` (SETUP.md → Schedule).

## daily
1. Read `criteria.md`, the pipeline (application frontmatter), `PROFILE` (skills matrix, Corrections), then `STATE/new/<today>.tsv`. If it's missing and you can run Bash, run `jobhunt.py fetch`; else write the digest with "no fetch today" and stop. Before triage, process `inbox.md` (see **Inbox**) so the pipeline you score against is current.
2. **Triage every row** of the TSV against criteria.md (title/company/location/salary/snippet are enough for most). Shortlist ≤ 25 plausible ones and read their full listing: `Grep` the jsonl for the id (`"id": "<id>"`); a row with `"snippet": true` (Adzuna; YC posts with no text) holds only a snippet or a title, so WebFetch its `url` first. For each shortlisted listing, append one **answer line** (one JSON object per line) to `STATE/scored/<today>.jsonl`. You judge each factor; `jobhunt.py score` adds up the points, so never write a score yourself:
   `{"id", "company", "title", "url", "source", "posted"` (copied from the jsonl row), `"requirements": [{"text": <the listing's own line>, "must": <true when required, per criteria.md → Must-have gate>, "met": "yes"|"partial"|"no", "skill": <short name, e.g. "Kubernetes">, "evidence": <data-src or profile section; "" when none>}]` (every requirement the listing states; `[]` when it lists none), `"role": 0–3, "seniority": "far-below"|"below"|"fits"|"above"|"far-above", "location": "fits"|"stretch"|"cannot", "pay": "above-target"|"between"|"unknown"|"borderline"|"below-floor"` (levels per criteria.md → Score), `"adjustments": [{"rule": <a name from criteria.md → Adjustments>, "points": <its points>}]`, `"hard_no": <the Hard no it hits, or null>, "thin": <true when too short to judge>, "why": <one line>, "red_flags": [...]}`. A row that is clearly off-target gets no line (count it under Skipped).
3. **Score and pick.** Run `jobhunt.py score`. Problems print as `scored/<date>.jsonl:<line>: <field>: <problem>`: fix those lines and run it again until it exits 0. Its ranked rows (also in `HUNT/backlog.md`) hold today's listings **and** the backlog: listings scored in the last 21 days that weren't drafted, dismissed or already applied to. **Draft the top 3–5 `ready` rows** (fewer if fewer exist; one per company). If criteria.md → Draft threshold names more buckets (e.g. `ask_first`, then `stretch`), fill the remaining slots from them in that order, putting the location question or the failed must-have and its framing at the top of `fit.md`. Otherwise `ask_first`, `stretch` and lower rows are never drafted here. For each, run `jobhunt.py score --id <id>` for its breakdown, then create `HUNT/applications/<YYYY-MM-DD>-<company-slug>-<role-slug>/`:
   - `job.md`: frontmatter (`company, role, url, source, posted, salary, job_id: <id>, score: <the score from code>, status: drafted, next_action: review + send, next_action_date: <today>, updated: <today>`) + the full listing text (listings disappear). This frontmatter **is** the pipeline entry; `job_id` takes the listing off the backlog.
   - `fit.md`: score breakdown (the lines `score --id` prints, unchanged); requirement → evidence table (cite `data-src` / profile section); **Gaps** + honest framing; which stories (S1…) to tell; likely screening questions with draft answers (incl. salary: criteria.md → Ready answers); red flags / questions to ask; **How to apply** (exact URL, what goes in which field, a 3–4 sentence "why me" for form boxes).
   - `cv.html`: copy `cv-master.html`, then tailor: headline + where-line variant, rewrite Profile for this listing, keep/reorder bullets so the listing's needs come first, drop irrelevant `opt` bullets, reorder Skills. Keep `data-src` attributes. Target 1 page (lead roles: up to 2). Mirror the listing's own terms where they are true.
   - `cover-letter.html`: same `<style>` block as the CV; 180–280 words; follow `voice.md` (context first, concrete evidence, no AI tells); addressed to the company, names the role, ends with availability. No gap statements and no closing question about eligibility or location, even if `voice.md` says otherwise: gaps go in `fit.md` only. Skip only if the listing forbids cover letters (then note it in fit.md).
   - **Fact check**: run `jobhunt.py check <folder>…` on the new folders. Each finding in `<folder>/check.md` is a number, name or credential that `PROFILE` and `cv-master.html` don't back, or a CV bullet without `data-src`. Fix the text (use the profile's wording, drop the claim, or add the missing `data-src`) and run it again. A translation of a backed term (Тбилиси for Tbilisi) is backed: leave it. A claim that is true but missing from the profile stays only if the user stated it; list it in `fit.md` under **Check this** with a `TODO` to add it to the profile, and name it under Do today.
4. Don't write pipeline rows anywhere: the `job.md` frontmatter from step 3 is the entry. Never edit `dashboard.md` or `backlog.md`.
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
   ## Next up (ready, not drafted)   (the `ready` rows of `score` left over: table, max 10; one line why; "carried from <first_seen>" on rows from earlier days)
   ## Ask first        (`ask_first` rows: company | role | why it fits | the 3-sentence message to send)
   ## Stretch (warm intro only)     (`stretch` rows: company | role | the requirement it fails; max 5)
   ## Worth a look     (`worth_a_look` rows: table, max 10; "carried from <date>" as above)
   ## Follow-ups       (row + drafted message)
   ## Skipped          (one line: counts by reason, e.g. "312 off-target title (prefilter), 40 hard-no location, …")
   ## Source health    (from the last runs.jsonl line: errors, sources with 0 new; an error starting "partial:" kept the rows read before it and names the failing ATS org or page: say which org to drop or check)
   ```
   Link application folders with relative markdown links (`[fit](../applications/<dir>/fit.md)`).
7. PDFs: if you can run Bash, `jobhunt.py render`; otherwise the wrapper renders after you finish. Don't mention PDFs in the digest.
8. Last line of your final reply, exactly: `JOBS: <new> new · <drafted> drafted · <due> follow-ups`.

## weekly (Mondays, after daily)
First run `jobhunt.py demand` (writes `HUNT/market/demand.md`). Then write `HUNT/market/<YYYY>-W<ww>.md` (same frontmatter style):
- **Funnel vs deadline**: counts by status from the application frontmatter (the KPI row of `dashboard.md` has them); sent this week; response rate (screen+ / sent); weeks left to `goal.deadline`; applications needed at the current response rate to reach ~3 final rounds.
- **Yield by source and family**: from the last 7 digests + `runs.jsonl`: new, ≥ threshold, drafted, sent, replies. Name sources/ATS orgs that produced nothing in 3 weeks.
- **Market read**: from `demand.md` → Asked for: the skills asked most and how often you meet them (quote its numbers; don't re-count digests), pay ranges actually seen per family, which family converts best. Use WebSearch for 1–3 questions the data raises and cite sources with dates.
- **Proposals** (never applied automatically): concrete `sources.toml` diffs (new ATS orgs to verify, with the feed URL; orgs to drop; filter tweaks), `criteria.md` rubric tweaks, `cv-master.html` improvements (bullets `demand.md` marks unused in the last 10 CVs: cut or rewrite; "written often" sources: add as bullets), the top 3 gaps from `demand.md` worth closing (e.g. a cert, a public repo; `market/learning.md` lists the ones the user wants to learn) with "run `/jobs gaps`" for the ones the user may already have. The user approves in an interactive session.

## draft <url>
Fetch the listing (WebFetch, or `curl -sL <url>` and strip HTML). Append its answer line to `STATE/scored/<today>.jsonl` as in daily step 2, with `id` = `url:<the url without query string or trailing slash>`, `source` = the site's host, `posted` = the date shown or `""`. Run `jobhunt.py score --id <id>` and produce the same folder as daily step 3 (fact check included) whatever the bucket (the user asked; for `stretch`, `ask_first` or lower, name the cap reason at the top of `fit.md`). Its `job.md` frontmatter is the pipeline entry. Print the folder path.

## gaps [<application>] (interactive only)
Turn recurring gaps into profile facts or decisions. Input: an application (use its `fit.md` → Gaps) or nothing (run `jobhunt.py demand` and use `demand.md` → Asked for: the top skills by missing + partly).
1. Drop skills already under the profile's **Not claimed** or already backed in `PROFILE`. Take up to 6.
2. Ask with `AskUserQuestion`, a few at a time, per skill: **Used it** (ask where, when and what they did with it; whether there is proof) · **Don't have it** · **Want to learn**.
3. **Used it** → add the claim in their own words to that role's block in `PROFILE`, marked [E] with where the proof lives, or [I]; ask whether an [I] may be used on CVs. Then add an `opt` bullet with a `data-src` naming that profile section to `cv-master.html` in that role. **Don't have it** → append `<skill> (<today>)` to **Not claimed**. **Want to learn** → append it to `HUNT/market/learning.md` (create it; one line each, with the date and the listings count from `demand.md`) for the weekly proposals.
4. Never write anything the user didn't say (hard rule 2). Show the diff of each profile and `cv-master.html` change before writing it.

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
2. Apply it as a status update (section above). The date is the one in the line, or the nearest `### YYYY-MM-DD` heading above it; without either, use yesterday in `daily` (the user wrote it the day before) and today interactively. A scheduled call or interview → `screen`/`interview` with `next_action` naming it and `next_action_date` = its date. An offer → **offer** steps 1–3. "Dismiss" / "skip" a backlog listing ("dismiss Acme backend") → find it in `backlog.md` (company + role words) and append `{"id": "<id>", "dismissed": "<today>", "reason": "<the user's words>"}` to `STATE/scored/<today>.jsonl`; the user telling you directly works the same way. Anything else useful (a recruiter's name, salary they quoted, feedback) → append to that application's `fit.md` under `## Notes` with the date.
3. Move each handled line from `## New` to the top of `## Processed` as `- <today>: <the line as written> → <what you changed> ([<folder>](applications/<folder>/job.md))`. Never rewrite or drop the user's words.
4. A line you can't act on (no matching application and not an application/reply, ambiguous company, unclear outcome) stays under `## New` with ` → ? <what you need>` appended (replace an earlier `→ ?` note, don't stack them). Preference changes ("no more gambling companies") are never applied to `criteria.md` or `sources.toml`: move the line to `## Processed` with `→ proposal in digest` and put the concrete diff in the digest's Inbox section.

## status
If you can run Bash, run `jobhunt.py dashboard` first. Read `dashboard.md`, the latest `daily/` digest and the last `runs.jsonl` line. Reply in ≤ 10 bullets: counts by status, follow-ups due today, drafts waiting > 2 days, last fetch health, days left to `goal.deadline`.
