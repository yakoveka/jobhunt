# jobhunt

A job-search assistant that runs on your Mac with [Claude Code](https://claude.com/claude-code) or [Antigravity CLI](https://antigravity.google/docs/cli/reference) (`agy`). Every morning it:

1. pulls fresh listings from public job boards and company career pages,
2. scores each one against **your** criteria (requirements met, role, location, seniority, pay, hard-nos): the agent judges each factor and code adds up the points, so scores don't drift,
3. fully drafts the best 3–5 applications from today's listings and a 21-day backlog of good ones waiting to be drafted. It produces a tailored CV and cover letter as PDFs, plus fit notes with screening answers and application steps. Headhunter.ge and getmatch applications skip the CV file. The draft check flags selected numbers, names, credentials, and missing CV source attributes,
4. drafts follow-up messages for applications that went quiet, and prep notes before each interview,
5. updates a pipeline dashboard and sends you a notification.

**It never applies, emails or messages anyone.** You review the drafts and send them yourself.

Setup builds a **profile** that distinguishes evidenced claims from self-reported ones and a **master CV** with sources on its summary and bullets. A draft can pass the automated check even when it attributes a number or achievement to the wrong project. Compare each claim with its source and review the wording before sending.

## How it works

```mermaid
flowchart LR
  L[launchd, daily] --> F[jobhunt.py fetch<br/>public sources, prefilter, dedupe]
  F --> T[~/.local/state/jobhunt/new/date.tsv + .jsonl]
  T --> C["claude -p / agy -p /jobs daily"]
  C --> S[scored/date.jsonl: per-factor answers]
  S --> K[jobhunt.py score → ranking + backlog.md]
  K --> C
  C --> D[daily/date.md digest]
  C --> A[applications/dir: job.md, fit.md, cv.html, cover-letter.html]
  A --> X[jobhunt.py check → check.md]
  X --> R[jobhunt.py render → PDFs]
  R --> B[jobhunt.py dashboard → dashboard.md]
  B --> N[macOS notification]
  C -. Mondays .-> W[jobhunt.py demand + market/week.md: funnel review + targeting proposals]
```

- `jobhunt.py`: stdlib-only Python. It fetches, prefilters (including companies you applied to in the last 60 days), dedupes, reads individual listing pages (`page`), adds up scores and keeps the backlog, fact-checks drafts, counts market demand, finds people you know at target companies, checks listings are still open and looks employers up in the Dutch sponsor register, renders PDFs and builds the dashboard. It never judges fit.
- `SKILL.md`: the `/jobs` skill (Claude Code and Antigravity CLI) that does the judging and writing (`setup`, `daily`, `weekly`, `draft <url>`, `answers <application>`, `prep <application>`, `debrief <application>`, `contact <application>`, `offer <application>`, `gaps`, `status`).
- `run-daily.sh` + `install.sh`: the daily schedule (launchd).
- `templates/`: what your hunt dir starts from, filled with an example persona.

Your data lives in a **hunt dir** that you choose, outside this repo. Nothing personal ever goes into the repo.

```
<hunt dir>/
  profile/profile.md     facts about you, each marked [E] evidenced or [I] self-reported, plus Corrections
  profile/stories.md     STAR stories for interviews and cover letters
  profile/voice.md       how you write, so letters sound like you
  cv-master.html         superset CV: every bullet carries data-src provenance
  criteria.md            goal, pay floor, role families, hard-nos, scoring rubric, CV rules, ready answers
  sources.toml           which boards/companies to fetch and the loose prefilter
  inbox.md               your notes on the day ("applied to Acme", "rejected by X"); the next daily run applies them
  daily/                 one digest per day
  applications/<date>-<company>-<role>/   job.md (tracker entry), fit.md (incl. form answers, offer), cv.html/.pdf (not for headhunter/getmatch), cover-letter.html/.pdf,
                         check.md (fact check), prep.md (interview rounds and debriefs)
  market/                weekly reviews; demand.md (skills asked for vs. met, CV bullet usage); intros.md (who you know where)
  backlog.md             generated: scored listings not drafted yet, kept 21 days
  dashboard.md           generated KPIs, charts, what needs action
  Pipeline.base          Obsidian Kanban/table views (optional)
```

The tracker is the frontmatter of each `applications/*/job.md` (`status: drafted → sent → screen → interview → offer | rejected | ghosted | withdrawn | skipped`). Tell `/jobs` "sent Acme" or "rejected by X" and it updates it, jot it in `inbox.md` for the next morning's run, or edit the file yourself, or drag cards in Obsidian. Any other status value drops the application from the views and metrics, so `dashboard.md` lists it under "Needs action" until you fix it.

For the free-text questions on an application form, run `/jobs answers <company>` with the questions pasted or as a screenshot: it drafts answers from your evidence within each field's character limit, shows the character counts, and saves them to that application's `fit.md` so later answers stay consistent.

After a screen is booked, `/jobs prep <company>` adds a round to `prep.md`: likely questions mapped to your stories, the gaps they'll probe, questions to ask, a dated company brief and logistics (the daily run does this two days ahead). After the round, `/jobs debrief <company>` records what they asked, what landed and what didn't, and the gaps they probed; the next `prep` builds on it. `/jobs offer <company>` records an offer, compares it with your floor, target and other offers, and drafts accept / negotiate / ask-for-time replies. `/jobs gaps` walks you through the skills listings keep asking for: each one becomes a profile fact in your words, a "not claimed" line, or something to learn.

Referrals beat cold applications. Export your LinkedIn connections (SETUP.md → LinkedIn connections) and `jobhunt.py intros` lists the people you know at your open applications, backlog listings and watched companies in `market/intros.md`. The daily run writes a referral ask into the fit notes of each draft where you know someone, and `/jobs contact <company>` drafts a short note to them (or to a hiring manager or recruiter it finds) for you to send.

Listings close. Before drafting one from the backlog, the daily run checks it's still open (`jobhunt.py live`: the company's ATS API, or the page itself) and drops the closed ones. If you need a Dutch work visa, `jobhunt.py sponsor <company>` looks the employer up in the IND register of recognised sponsors and the fit notes say what it found; a company that isn't found may hire under another legal name, so that's a question to ask, not a reason to skip.

## Sources

RemoteOK, Himalayas, We Work Remotely, Remotive, Working Nomads, Jobicy, Hacker News "Who is hiring", Habr Career (Russian-speaking market), headhunter.ge and the other hh.ru-family sites (one country's on-site and remote listings; read from the state the pages embed, because the anonymous hh API answers 403), getmatch.ru (any filtered search, e.g. relocation abroad), Y Combinator companies' job posts (Hacker News jobs API), Adzuna (one country's job search; needs a free API key kept in the macOS Keychain, see SETUP.md), and the public Greenhouse / Ashby / Lever / Workable job feeds of any companies you list. All of them except Adzuna start on in `sources.toml`; set one to `false` or `[]` to turn it off. The same job found on two sources is shown once: matching ignores legal forms ("GmbH", "Inc."), gender tags ("(m/w/d)") and tracking parameters in the apply link, but keeps different cities and levels apart. LinkedIn isn't included: its terms forbid scraping. To add a source, write a `src_*` function in `jobhunt.py`, with a test.

Respect each source's terms: RemoteOK and Remotive ask for attribution if you republish listings (this tool doesn't), and Remotive allows at most 4 fetches a day.

## Requirements

- macOS (the scheduler uses launchd; the rest is plain Python and would run elsewhere by hand)
- [Claude Code](https://claude.com/claude-code) or [Antigravity CLI](https://antigravity.google/docs/cli/reference) (`agy`), logged in with a plan that covers daily use: one session a day at medium effort (Opus on Claude Code, Gemini Neon on `agy`), plus a high-effort one on Mondays. Check the cost against your plan
- Python ≥ 3.11 (`brew install python` or `mise use -g python@3.13`; macOS's built-in `python3` is too old)
- Google Chrome (renders the PDFs)
- Optional: [Obsidian](https://obsidian.md) for browsing the hunt dir, with the community plugin **Kanban Bases View** for the drag-and-drop board. Plain Markdown works too

## Get started

See **[SETUP.md](SETUP.md)**. In short: clone the repo, link it as a Claude Code or Antigravity skill, run `/jobs setup` and answer its questions (bring your CV), review what it wrote, try `/jobs draft <url>`, then `./install.sh`.

## Resume template and customization

For applications that need a CV, JobHunt copies your hunt directory’s `cv-master.html` to the application’s `cv.html` and tailors its content. `jobhunt.py render` uses headless Google Chrome to produce `cv.pdf`. The starter template is in [`templates/cv-master.html`](templates/cv-master.html).

Tailoring changes which achievements you feature, their order, and how you describe them. Keep claims tied to the approved evidence in your profile and master CV. Follow your profile’s **Corrections** and honor the CV rules in `criteria.md`, including confidentiality and skill caveats. The skill uses the general editorial guidance after those rules and borrows vacancy wording only where it accurately describes your experience. Cover letters share the same factual basis and follow `voice.md`. See [the resume editorial guidelines](references/resume-editorial.md).

In your personal master, customize the header and contact details, summary, experience, skills, and optional sections. Keep `data-src` on the summary and each bullet, and use `class="opt"` for optional bullets. Make any layout changes in the master so drafts share the same styling.

The template prefers Lato, then Arial and other system sans-serif fonts. Install Lato locally to reproduce the intended typography. On macOS with Homebrew, run `brew install --cask font-lato`. The repository ships without font files.

### Existing installations

Update the checkout linked as the `jobs` skill in Claude Code or Antigravity to get the editorial reference on your next CV writing or revision request. Your existing hunt directory, profile, and master work with the reference as they are. Use `/jobs revise <application>` to edit an existing draft against its newest saved listing. If there has been no refresh, the skill uses the original listing in `job.md`. Before editing, the skill saves the existing CV and cover-letter HTML and PDFs under `versions/<YYYY-MM-DD>/<HHMMSS>/`, including for unsent drafts. Find the snapshot path and the status at the time of the revision in `fit.md` → Notes.

Running `/jobs draft <url>` again fetches the current vacancy, saves the full text in the application folder as `listing-<YYYY-MM-DD>-<HHMMSS>.md`, and uses it for the revision. The original listing stays in `job.md`. If the posting is closed or the refresh fails, the skill offers to revise against the newest saved listing. Daily drafting skips applications it already has and considers the next eligible listing.

If you also want to adopt the redesigned HTML layout, back up your personal master, start with a separate copy of the template, and transfer your content, experience entries, `data-src` attributes, and `opt` markers. The stylesheet expects separate title and date spans in each `.role` entry. Review the copy before replacing your master. To apply the layout to an earlier application, update its HTML and render its PDF again.

## Privacy

- Your profile, CVs and applications stay on your machine, in your hunt dir. Fetch state goes to `~/.local/state/jobhunt/`. Config goes to `~/.config/jobhunt/config.toml`.
- Content is sent only to the model provider of the CLI you choose (Anthropic via Claude Code, or Google via Antigravity CLI), the same as any session you run.
- Fetching sends plain GET requests to public job APIs, job pages (to check a listing is still open) and the IND sponsor register. No accounts, no cookies.

## Development

```sh
python3 -B -m unittest discover -s .
python3 jobhunt.py --help
```

### PDF rendering and tests

The PDF integration test requires Google Chrome in `/Applications` and PyMuPDF in the Python environment running the tests. Install PyMuPDF with `python3 -m pip install PyMuPDF` in a development virtual environment. The test is skipped if either dependency is unavailable. The HTML checks run with the standard library alone.

```sh
python3 -B -m unittest test_resume_layout -v
```

To check which fonts Chrome embedded, run `pdffonts "path/to/application/cv.pdf"` from Poppler (`brew install poppler` on macOS). Use the `name` and `emb` columns to identify the embedded fonts. Installed fonts can change line wrapping and pagination slightly.

## License

MIT, see [LICENSE](LICENSE).
