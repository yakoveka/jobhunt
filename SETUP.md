# Setup

About an hour, most of it answering questions about yourself and checking what the agent wrote. Take the checking seriously: the drafts are only as accurate as your profile.

## 1. Install the prerequisites

```sh
# Pick one coding agent CLI and sign in once:
# Option A — Claude Code (other methods: https://code.claude.com/docs/en/setup):
curl -fsSL https://claude.ai/install.sh | bash
claude

# Option B — Antigravity CLI (`agy`, docs: https://antigravity.google/docs/install):
agy login

# Python 3.11+ (pick one)
brew install python
mise use -g python@3.13

python3 --version          # must print 3.11 or newer
```

Install Google Chrome if you don't have it (it renders the PDFs). Optional: [Obsidian](https://obsidian.md).

## 2. Get the code and link the skill

```sh
git clone https://github.com/<you>/jobhunt.git ~/jobhunt      # anywhere you like

# Link for Claude Code:
mkdir -p ~/.claude/skills
ln -s ~/jobhunt ~/.claude/skills/jobs                          # Claude Code now knows /jobs

# And/or link for Antigravity CLI (`agy`):
mkdir -p ~/.gemini/config/skills
ln -s ~/jobhunt ~/.gemini/config/skills/jobs                   # agy now knows /jobs
```

Updating later is just `git -C ~/jobhunt pull`. Where commands below use `~/jobhunt`, you can also run them through your skill symlink.

## 3. Run the guided setup

Gather first:
- your current CV (PDF, DOCX or Markdown); several versions are even better, because the agent spots where they disagree
- your LinkedIn profile as a PDF (your profile → **More** → **Save to PDF**)
- links: GitHub, portfolio, certificates
- 3–5 things you wrote yourself and liked (a past cover letter, a good email, a post), for the voice guide
- a rough idea of your pay floor and target, where you can work from, and what you refuse

Then start Claude Code or `agy` in any folder and run:

```
/jobs setup
```

It will:
1. Ask where your **hunt dir** should live. Suggestions: `~/JobHunt`, or a folder inside your Obsidian vault if you want the Kanban board. It then copies the templates there and writes `~/.config/jobhunt/config.toml`.
2. Read your CV, the LinkedIn PDF and the links, and draft `profile/profile.md`. Every claim is marked **[E]** (you can show proof) or **[I]** (self-reported). Where your sources disagree, it asks you, and records the answer under **Corrections**.
3. Interview you about the job you want, a few questions at a time. It writes your answers to `criteria.md`: goal and deadline, pay floor/target and net-vs-gross, role families, work modes and location, languages, hard-nos, CV rules, ready answers for forms.
4. Draft `profile/stories.md` (STAR stories), `profile/voice.md` (from your writing samples) and `cv-master.html` (a CV with more bullets than fit on a page, each one recording which profile item it came from).
5. Tune `sources.toml` to your stack and location, suggest companies whose career feeds to watch, and run a test fetch.

You can stop at any point. Running `/jobs setup` again continues from what's missing. Anything it couldn't find out is marked `TODO(ask)`, and the final checklist lists those items.

### Doing it by hand instead

```sh
python3 ~/jobhunt/jobhunt.py init ~/JobHunt
```

Then edit the files in `~/JobHunt` (each template explains itself and shows an example persona) and `~/.config/jobhunt/config.toml`.

## 4. Review: the step that matters

Read these yourself, line by line:
- **`profile/profile.md`**: is every claim true, and is the [E]/[I] marking honest? Add what's missing. Put anything an old CV gets wrong under **Corrections**.
- **`cv-master.html`**: open it in a browser. It should read like your best CV, with extra bullets. Fix any wording you wouldn't say out loud in an interview.
- **`criteria.md`**: especially the hard-nos, the pay floor and the CV rules (e.g. a confidential employer you must not name).

What makes a good profile:
- Prefer evidence you could show an interviewer: a repo, a commit count, a public page, a metric from a dashboard. Write down where it lives.
- Write achievements, not duties: "cut p95 latency from 900 ms to 250 ms", not "responsible for performance".
- Be explicit about weak spots ("Kubernetes: course only, no production"). The agent then frames those gaps honestly instead of overclaiming.

## 5. Try one application

Find a real listing you'd apply to and run:

```
/jobs draft https://example.com/jobs/123
```

Open the folder it prints and read `fit.md`, `cv.html` (headhunter and getmatch listings get none) and `cover-letter.html`. When something is off, fix the source (profile, criteria, voice), not just the draft, so the next drafts improve. Then render the PDFs:

```sh
python3 ~/jobhunt/jobhunt.py render
```

### Adzuna (optional)

Adzuna covers one country's job market (e.g. the Netherlands) through an API. The free key is for evaluation only: 25 calls a month and 5 a minute (account page, 2026-12-05), and each query costs 1–2 calls per run, so a daily run needs a paid plan (£8/month "API Access" at that date; check its limits in your account). Register at [developer.adzuna.com](https://developer.adzuna.com), then store the app id and key in the macOS Keychain (each command asks for the value, so it never lands in your shell history):

```sh
security add-generic-password -s jobhunt -a adzuna_app_id -w
security add-generic-password -s jobhunt -a adzuna_app_key -w
```

Set `adzuna_country` and `adzuna_queries` in `sources.toml`; on the free key, keep one query and set `adzuna_weekdays = ["mon"]` so it's called once a week. The keys are read at fetch time and redacted from every error message; `JOBHUNT_ADZUNA_APP_ID` / `JOBHUNT_ADZUNA_APP_KEY` override them (other OSes, tests).

### LinkedIn connections (optional)

Warm intros come from your own LinkedIn connections list. On LinkedIn open Settings → Data privacy → Get a copy of your data, pick **Connections**, and download the archive when LinkedIn emails you (usually within minutes). Unzip `Connections.csv` somewhere outside the repo and add its path to `~/.config/jobhunt/config.toml`:

```toml
linkedin_connections = "~/Documents/linkedin/Connections.csv"
```

Then run `python3 ~/jobhunt/jobhunt.py intros`. It reads the file locally (never the email column) and writes `market/intros.md`; nothing is fetched or sent. Re-export every few weeks to pick up new connections. If the file moves or is deleted, the daily digest says "warm intros off" under Source health until you fix the path.

## 6. Schedule the daily run

If you want the scheduled run to use Antigravity CLI (`agy`) instead of Claude Code, add an `[agent]` block to `~/.config/jobhunt/config.toml`:

```toml
[agent]
cli = "agy"                # "claude" (default) or "agy"
# model = "gemini-4-neon"  # optional override (defaults: "opus" for claude, "gemini-4-neon" for agy)
# daily_effort = "medium"  # optional override (default: "medium")
# weekly_effort = "high"   # optional override (default: "high")
```

Then install the launchd schedule:

```sh
~/jobhunt/install.sh          # daily at 08:40; or e.g. install.sh 07:30
```

- The first run starts immediately. macOS asks whether **JobHunt** may access your Documents (or Desktop, iCloud) folder: click **Allow**. If you never see the prompt and the log says "Operation not permitted", go to System Settings → Privacy & Security → Files and Folders (or Full Disk Access) and enable JobHunt.
- A run takes 15–40 minutes. When it's done you get a notification: "Job hunt: N new · D drafted · F follow-ups".
- If the Mac is asleep at the scheduled time, the run starts when it wakes. It runs at most once a day.
- The daily run uses medium effort (Opus on Claude Code, Gemini Neon on `agy`) and the Monday weekly review uses high effort. On Claude Code, interactive `/jobs` commands use `effort: high` from `SKILL.md`, and the wrapper sets `CLAUDE_CODE_EFFORT_LEVEL` alongside `--effort` because the skill frontmatter overrides `--effort`. On `agy`, `--model` takes a family slug such as `gemini-4-neon` with `--effort` (or a full effort-suffixed slug, in which case `--effort` is omitted).
- **Headless permissions:**
  - **Claude Code:** Bash is limited to `python3 …/jobhunt.py …`; any other command is denied. A PreToolUse hook that returns `allow` overrides that list, so if yours auto-approves commands (say, anything read-only), make it stand down when `JOBHUNT_HEADLESS` is set: the wrapper sets it for the run, which reads untrusted listings.
  - **Antigravity CLI (`agy`):** Runs with `--sandbox --mode accept-edits --no-server` and a session `--settings` policy (`toolPermission: "proceed-in-sandbox"`, `enableTerminalSandbox: true`) that auto-approves sandboxed commands and allows only `jobhunt.py` commands outside the Seatbelt sandbox. Workspace search commands (`rg`, `fd`) stay inside the sandbox without network access, and listing pages are fetched via the read-only `jobhunt.py page <url>` command.
- Afterwards the wrapper recomputes the backlog and re-checks today's drafts; the notification adds "· N claims to check" when the fact check flagged something.

## Daily routine

1. Open `daily/<today>.md` from the notification.
2. For each draft: skim `fit.md` (and `check.md`, if the notification says claims need checking), check `cv.pdf` (not for headhunter and getmatch) / `cover-letter.pdf`, and apply using the "How to apply" section (form questions: `/jobs answers <company>` with the questions or a screenshot). Then add "applied to Acme" to `inbox.md`, tell `/jobs` "sent Acme", set `status: sent` in its `job.md`, or drag the card in Obsidian.
3. Send the follow-ups drafted in the digest. When anyone replies, add a line to `inbox.md` ("rejected by Acme", "Acme call Thu 15:00") or update the status yourself (`screen`, `interview`, `rejected`, …). The next daily run applies the inbox and lists what it changed in the digest.
4. On Mondays, read `market/<week>.md` and tell `/jobs` which proposals to apply.
5. `/jobs status` gives you a summary at any time. `dashboard.md` has the charts; `backlog.md` lists good listings not drafted yet ("dismiss Acme backend" in `inbox.md` drops one).
6. When a screen is booked, read the round the daily run added to that application's `prep.md`, or run `/jobs prep <company>`. An offer: `/jobs offer <company>`.

## Operate

| What | How |
|---|---|
| Run now | `~/jobhunt/run-daily.sh --force` (override CLI once: `JOBHUNT_CLI=agy ~/jobhunt/run-daily.sh --force`) |
| Logs | `~/.local/state/jobhunt/logs/<date>.log` |
| Change the time | `install.sh HH:MM` |
| Switch CLI or model | `[agent]` in `~/.config/jobhunt/config.toml` |
| Pause / remove the schedule | `~/jobhunt/uninstall.sh` (keeps all your data) |
| Change targeting | edit `criteria.md` / `sources.toml`, or accept proposals from the weekly review |
| Change goal dates or pace | `[goal]` in `~/.config/jobhunt/config.toml` |
| Profile notes elsewhere (e.g. existing notes in a vault) | list them under `profile` in the config, relative to the hunt dir: `profile = ["../me/profile.md", "../me/roles/*.md"]` |

## Troubleshooting

- **"config … not found"**: run `/jobs setup` or `jobhunt.py init <dir>`. A config somewhere else can be selected with `JOBHUNT_CONFIG=/path/config.toml`.
- **`ModuleNotFoundError: tomllib`**: `python3` is older than 3.11 (see step 1).
- **0 new listings for days**: check "Source health" in the digest and the per-source `rejected=` counts in the log. Loosen the regexes in `sources.toml`.
- **Hundreds of irrelevant listings**: tighten `title_exclude` or `stack`. The agent still reads every row, which makes the run slower.
- **No PDFs**: Chrome must be at `/Applications/Google Chrome.app`. Run `jobhunt.py render` and read the error.
- **No notification**: System Settings → Notifications → Script Editor → allow.
