#!/usr/bin/env python3
"""jobhunt: deterministic job fetcher + PDF renderer for the /jobs skill.

  jobhunt.py init <hunt_dir>
      Copy templates/ into <hunt_dir> (never overwrites) and write the config if it doesn't exist yet.
  jobhunt.py where
      Print the hunt dir, then any profile dirs outside it (one per line; run-daily.sh reads this).
  jobhunt.py agent
      Print the resolved headless CLI settings (cli, model, daily_effort, weekly_effort, one per line;
      honors JOBHUNT_CLI env override; run-daily.sh reads this).
  jobhunt.py page URL [--limit N]
      Fetch one http(s) page with a plain GET, strip HTML and print plain text (used when the agent has no
      built-in WebFetch tool, e.g. headless agy).
  jobhunt.py fetch  [--sources F] [--state D] [--date YYYY-MM-DD]
      Pull public job sources, normalise, prefilter, dedupe against earlier runs.
      Writes <state>/new/<date>.jsonl (new candidates) and appends <state>/runs.jsonl.
  jobhunt.py render [--apps D]
      Print every applications/*/{cv,cover-letter}.html whose PDF is missing or stale to PDF
      via headless Google Chrome.
  jobhunt.py dashboard [--apps D] [--out F] [--date YYYY-MM-DD]
      Read applications/*/job.md frontmatter and write <hunt_dir>/dashboard.md (KPIs, sent-by-date
      chart, outcome Sankey, what needs action). Stamps a missing `applied` date on sent+ notes.
  jobhunt.py score [--state D] [--apps D] [--out F] [--date YYYY-MM-DD] [--id ID]
      Validate the agent's answers in <state>/scored/*.jsonl, add each up (weights + caps), and write the backlog
      (<hunt_dir>/backlog.md + a ranked TSV on stdout): scored in the last 21 days, not drafted, dismissed or
      already applied to. Exits 1 when today's answers have invalid lines. --id prints one listing's breakdown.
  jobhunt.py check [DIR …] [--apps D] [--date YYYY-MM-DD]
      Fact-check drafted cv.html / cover-letter.html (default: today's application folders) against the profile
      and cv-master.html: unbacked numbers, names, credentials, CV bullets without data-src. Writes
      <app>/check.md, with a separate advisory section for possible CV scope and citation issues.
      Prints "CHECK <n> to check in <m> folders"; exits 1 when there are automated findings.
  jobhunt.py demand [--state D] [--apps D] [--out F] [--days N] [--date YYYY-MM-DD]
      Write <hunt_dir>/market/demand.md: skills asked for in the last N days of scored listings (met / partly /
      missing) and how often each cv-master.html bullet is used in tailored CVs.
  jobhunt.py intros [--csv F] [--state D] [--apps D] [--out F] [--weak] [--date YYYY-MM-DD]
      Join your LinkedIn Connections.csv export (config linkedin_connections, or --csv) against open applications,
      the backlog and the ATS orgs in sources.toml. Writes <hunt_dir>/market/intros.md and prints one TSV row per
      contact. Weak name matches only with --weak. Never fetches anything.
  jobhunt.py live ID|URL … [--state D] [--dismiss] [--date YYYY-MM-DD]
      Check that scored listings (or raw URLs) are still open: the ATS API for Greenhouse/Lever/Ashby/Workable
      listings, else the page (404/410 or an explicit closure sentence). Prints "status<TAB>reason<TAB>id" and a
      LIVE summary; ambiguous answers are "unknown", never "closed". --dismiss takes closed scored listings off the
      backlog (a dismissal line in <state>/scored/<date>.jsonl).
  jobhunt.py sponsor COMPANY … [--state D] [--date YYYY-MM-DD]
      Look companies up in the Dutch IND public register of recognised sponsors (cached in <state>/sponsor/,
      re-fetched monthly). Prints "company<TAB>listed|check|not found<TAB>matches". Advisory: a company that isn't
      found may hire under another legal name, so "not found" is unconfirmed, never a no.

Paths and the goal come from ~/.config/jobhunt/config.toml (override: --config or $JOBHUNT_CONFIG).
Stdlib only. The LLM side (judging fit, drafting) lives in SKILL.md; this file never judges fit: `score` only adds up the agent's answers.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import email.utils
import glob
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE / "templates"
CONFIG_FILE = Path(os.environ.get("JOBHUNT_CONFIG", Path.home() / ".config" / "jobhunt" / "config.toml"))
DEFAULT_STATE = Path.home() / ".local" / "state" / "jobhunt"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
UA = "Mozilla/5.0 (Macintosh; personal job search) jobhunt/0.1"
SEEN_TTL_DAYS = 90
DESC_MAX = 6000
# Below this an "annual" USD figure is probably monthly or hourly: too ambiguous to filter on.
MIN_PLAUSIBLE_ANNUAL = 15000

Get = Callable[[str], bytes]
Job = dict


# ---------- secrets ----------

def secret(name: str) -> str | None:
    """A secret from the environment first, else the login keychain. Never printed or logged."""
    if value := os.environ.get(f"JOBHUNT_{name.upper()}"):
        return value
    try:
        r = subprocess.run(["security", "find-generic-password", "-s", "jobhunt", "-a", name, "-w"],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


SECRET_PARAMS = re.compile(r"\b(app_id|app_key)=[^&\s'\"]+")


def redact(s: str) -> str:
    return SECRET_PARAMS.sub(r"\1=REDACTED", s)


# ---------- helpers ----------

class _Text(HTMLParser):
    BLOCK = {"p", "br", "li", "div", "h1", "h2", "h3", "h4", "tr", "ul", "ol"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def text(markup: str | None, limit: int | None = DESC_MAX) -> str:
    """HTML → plain text, whitespace-collapsed, truncated to `limit` (None = whole text)."""
    if not markup:
        return ""
    p = _Text()
    p.feed(markup)
    lines = (re.sub(r"[ \t\xa0]+", " ", ln).strip() for ln in "".join(p.parts).splitlines())
    return "\n".join(ln for ln in lines if ln)[:limit]


def iso_date(value) -> str:
    """Best-effort posted date → YYYY-MM-DD ('' if unknown). Accepts ISO strings, RFC 822, epoch s/ms."""
    if value in (None, "", 0):
        return ""
    try:
        if isinstance(value, (int, float)):
            secs = value / 1000 if value > 10**11 else value
            return dt.datetime.fromtimestamp(secs, dt.timezone.utc).date().isoformat()
        s = str(value).strip()
        if re.match(r"\d{4}-\d{2}-\d{2}", s):
            return s[:10]
        return email.utils.parsedate_to_datetime(s).date().isoformat()
    except (ValueError, TypeError, OverflowError):
        return ""


def mk(source: str, kind: str, native_id, **kw) -> Job:
    j = {
        "id": f"{source}:{native_id}", "source": source, "kind": kind, "title": "", "company": "",
        "location": "", "url": "", "posted": "", "salary": "", "salary_min_usd": None,
        "salary_max_usd": None, "tags": [], "description": "",
    }
    j.update(kw)
    j["title"] = re.sub(r"\s+", " ", unmojibake(j["title"])).strip()
    j["company"] = unmojibake(j["company"]).strip()
    return j


def unmojibake(s: str) -> str:
    """Repair UTF-8 that a feed double-encoded as Latin-1 (e.g. 'Sothebyâ\\x80\\x99s')."""
    if not re.search("[Â-ô][\u0080-¿]", s):
        return s
    try:
        return s.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return s


def usd_range(lo, hi, currency="USD"):
    """Structured salary → (min, max) annual USD, or (None, None) when absent/non-USD."""
    if (currency or "USD").upper() != "USD":
        return None, None
    lo = int(lo) if lo else None
    hi = int(hi) if hi else None
    return lo, (hi or lo)


def salary_text(lo, hi, currency) -> str:
    if not lo and not hi:
        return ""
    return f"{currency or ''} {lo or '?'}–{hi or '?'}".strip()


REQUEST_DEADLINE_S = 90


def http_get(url: str) -> bytes:
    """GET with one retry and a hard total deadline (urlopen's timeout is per socket op, so a trickling
    server could otherwise hang the run forever)."""
    last = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
            deadline = time.monotonic() + REQUEST_DEADLINE_S
            chunks = []
            with urllib.request.urlopen(req, timeout=20) as r:
                while chunk := r.read(1 << 16):
                    chunks.append(chunk)
                    if time.monotonic() > deadline:
                        raise TimeoutError(f"exceeded {REQUEST_DEADLINE_S}s total: {url}")
            return b"".join(chunks)
        except Exception as e:  # noqa: BLE001 — retried once, then surfaced per source
            last = e
            time.sleep(2 * (attempt + 1))
    raise last  # type: ignore[misc]


def get_json(get: Get, url: str):
    return json.loads(get(url))


def rss_items(raw: bytes) -> list[dict]:
    root = ET.fromstring(raw)
    return [{c.tag: (c.text or "") for c in it} for it in root.iter("item")]


# ---------- sources: (cfg, get) -> list[Job] ----------

class PartialFetch(Exception):
    """A source failed after reading some rows: `run` keeps `jobs` and records the error."""

    def __init__(self, jobs: list[Job], error: str):
        super().__init__(error)
        self.jobs = jobs


def each_org(orgs: list[str], fetch_org: Callable[[str], list[Job]]) -> list[Job]:
    """Fetch every ATS org. One failing org (e.g. a board that went 404) is named in the error, and the rest's
    rows are kept: before 2026-12-01 a single dead greenhouse org took the whole source down for four days."""
    out, failed = [], []
    for org in orgs:
        try:
            out += fetch_org(org)
        except Exception as e:  # noqa: BLE001
            failed.append(f"{org}: {type(e).__name__}: {e}")
    if failed:
        raise PartialFetch(out, "; ".join(failed))
    return out


def src_remoteok(cfg, get: Get) -> list[Job]:
    out = []
    for r in get_json(get, "https://remoteok.com/api"):
        if "id" not in r:
            continue  # first row is the legal notice
        lo, hi = usd_range(r.get("salary_min"), r.get("salary_max"))
        out.append(mk("remoteok", "board", r["id"], title=r.get("position", ""), company=r.get("company", ""),
                      location=r.get("location") or "Remote", url=r.get("url", ""), posted=iso_date(r.get("date")),
                      salary=salary_text(r.get("salary_min"), r.get("salary_max"), "USD"),
                      salary_min_usd=lo, salary_max_usd=hi, tags=r.get("tags") or [],
                      description=text(r.get("description"))))
    return out


HIMALAYAS_PAGE = 20        # fixed page size of the search endpoint
HIMALAYAS_MAX_PAGES = 10
# Keyless callers share one allowance: 0.4 s between calls hit 429 after ~40 requests (2026-11-16).
HIMALAYAS_PAUSE_S = 1.5
HIMALAYAS_429_WAIT_S = 30


def _himalayas_page(get: Get, url: str) -> dict:
    try:
        return get_json(get, url)
    except urllib.error.HTTPError as e:
        if e.code != 429:
            raise
        time.sleep(HIMALAYAS_429_WAIT_S)
        return get_json(get, url)


def src_himalayas(cfg, get: Get) -> list[Job]:
    """Search each query, newest first, up to HIMALAYAS_MAX_PAGES pages. `himalayas_country` limits results to
    jobs open to that country (worldwide ones included); without it one page of a broad query is under a day."""
    out = []
    country = cfg["boards"].get("himalayas_country")
    calls = 0
    for q in cfg["boards"].get("himalayas_queries", []):
        for page in range(1, HIMALAYAS_MAX_PAGES + 1):
            params = {"q": q, "sort": "recent", "page": page} | ({"country": country} if country else {})
            if calls:
                time.sleep(HIMALAYAS_PAUSE_S)
            calls += 1
            url = "https://himalayas.app/jobs/api/search?" + urllib.parse.urlencode(params)
            rows = _himalayas_page(get, url).get("jobs", [])
            out += [_himalayas_job(r) for r in rows]
            if len(rows) < HIMALAYAS_PAGE:
                break
    return out


def _himalayas_job(r: dict) -> Job:
    cur = r.get("currency") or "USD"
    lo, hi = usd_range(r.get("minSalary"), r.get("maxSalary"), cur)
    return mk("himalayas", "board", r.get("guid"), title=r.get("title", ""), company=r.get("companyName", ""),
              location=", ".join(r.get("locationRestrictions") or []) or "Worldwide",
              url=r.get("guid") or r.get("applicationLink", ""), posted=iso_date(r.get("pubDate")),
              salary=salary_text(r.get("minSalary"), r.get("maxSalary"), cur),
              salary_min_usd=lo, salary_max_usd=hi,
              tags=(r.get("categories") or []) + (r.get("seniority") or []),
              description=text(r.get("description") or r.get("excerpt")))


def src_wwr(cfg, get: Get) -> list[Job]:
    out = []
    for cat in cfg["boards"].get("wwr_categories", []):
        for it in rss_items(get(f"https://weworkremotely.com/categories/{cat}.rss")):
            company, _, title = it.get("title", "").partition(": ")
            if not title:
                company, title = "", company
            out.append(mk("wwr", "board", it.get("guid") or it.get("link"), title=title, company=company,
                          location=it.get("region") or "Remote", url=it.get("link", ""),
                          posted=iso_date(it.get("pubDate")), tags=[it.get("category", "")],
                          description=text(it.get("description"))))
    return out


def src_remotive(cfg, get: Get) -> list[Job]:
    out = []
    for cat in cfg["boards"].get("remotive_categories", []):
        for r in get_json(get, f"https://remotive.com/api/remote-jobs?category={cat}").get("jobs", []):
            out.append(mk("remotive", "board", r.get("id"), title=r.get("title", ""), company=r.get("company_name", ""),
                          location=r.get("candidate_required_location") or "Remote", url=r.get("url", ""),
                          posted=iso_date(r.get("publication_date")), salary=r.get("salary") or "",
                          tags=r.get("tags") or [], description=text(r.get("description"))))
    return out


def src_workingnomads(cfg, get: Get) -> list[Job]:
    out = []
    for r in get_json(get, "https://www.workingnomads.com/api/exposed_jobs/"):
        out.append(mk("workingnomads", "board", r.get("url"), title=r.get("title", ""),
                      company=r.get("company_name", ""), location=r.get("location") or "Remote",
                      url=r.get("url", ""), posted=iso_date(r.get("pub_date")),
                      tags=[t for t in (r.get("tags") or "").split(",") if t],
                      description=text(r.get("description"))))
    return out


def src_jobicy(cfg, get: Get) -> list[Job]:
    """The API caps a call at 100 rows (~2 days of `dev`). Each `jobicy_geos` entry (a slug from
    `?get=locations`) is its own call, so per-region calls reach further back; none = one unfiltered call."""
    out: dict[str, Job] = {}
    geos = cfg["boards"].get("jobicy_geos") or [None]
    for ind in cfg["boards"].get("jobicy_industries", []):
        for geo in geos:
            url = f"https://jobicy.com/api/v2/remote-jobs?count=100&industry={ind}" + (f"&geo={geo}" if geo else "")
            for r in get_json(get, url).get("jobs", []):
                cur = r.get("salaryCurrency") or "USD"
                lo, hi = usd_range(r.get("annualSalaryMin"), r.get("annualSalaryMax"), cur)
                j = mk("jobicy", "board", r.get("id"), title=html.unescape(r.get("jobTitle", "")),
                       company=r.get("companyName", ""), location=r.get("jobGeo") or "Remote",
                       url=r.get("url", ""), posted=iso_date(r.get("pubDate")),
                       salary=salary_text(r.get("annualSalaryMin"), r.get("annualSalaryMax"), cur),
                       salary_min_usd=lo, salary_max_usd=hi,
                       tags=(r.get("jobIndustry") or []) + (r.get("jobLevel") or "").split(", "),
                       description=text(r.get("jobDescription") or r.get("jobExcerpt")))
                out.setdefault(j["id"], j)
    return list(out.values())


def src_hn(cfg, get: Get) -> list[Job]:
    """Top-level comments of the latest 'Ask HN: Who is hiring?' thread."""
    stories = get_json(get, "https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&hitsPerPage=10")
    story = next((s for s in stories.get("hits", []) if s.get("title", "").startswith("Ask HN: Who is hiring?")), None)
    if not story:
        return []
    sid = int(story["objectID"])
    out, page, pages = [], 0, 1
    while page < pages and page < 5:
        data = get_json(get, f"https://hn.algolia.com/api/v1/search?tags=comment,story_{sid}&hitsPerPage=1000&page={page}")
        pages = data.get("nbPages", 1)
        page += 1
        for c in data.get("hits", []):
            if c.get("parent_id") != sid or not c.get("comment_text"):
                continue
            body = text(c["comment_text"].replace("<p>", "\n", 1))
            head, _, rest = body.partition("\n")
            segs = [s.strip() for s in head.split("|")]
            out.append(mk("hn", "hn", c["objectID"], title=" | ".join(segs[1:])[:200] or head[:200],
                          company=segs[0][:80], location=head, posted=iso_date(c.get("created_at")),
                          url=f"https://news.ycombinator.com/item?id={c['objectID']}", description=body))
    return out


def src_habr(cfg, get: Get) -> list[Job]:
    out = []
    for q in cfg["boards"].get("habr_queries", []):
        url = "https://career.habr.com/vacancies/rss?" + urllib.parse.urlencode({"q": q, "type": "all", "remote": "true"})
        for it in rss_items(get(url)):
            raw = re.sub(r"^Требуется\s*", "", it.get("title", ""))
            m = re.match(r"«(.+?)»\s*(.*)$", raw)  # «Role» (City)
            title = f"{m.group(1)} {m.group(2)}" if m else raw.strip("«» ")
            desc = it.get("description", "")
            out.append(mk("habr", "board", it.get("guid") or it.get("link"), title=title, company=it.get("author", ""),
                          location="Можно удалённо" if "удалённо" in desc else "", url=it.get("link", ""),
                          posted=iso_date(it.get("pubDate")), tags=re.findall(r"#([\w.+-]+)", desc),
                          description=text(desc)))
    return out


ADZUNA_PAGES = 2
ADZUNA_PER_PAGE = 50
ADZUNA_COUNTRIES = {
    "at": ("Austria", "EUR"), "au": ("Australia", "AUD"), "be": ("Belgium", "EUR"), "br": ("Brazil", "BRL"),
    "ca": ("Canada", "CAD"), "ch": ("Switzerland", "CHF"), "de": ("Germany", "EUR"), "es": ("Spain", "EUR"),
    "fr": ("France", "EUR"), "gb": ("United Kingdom", "GBP"), "in": ("India", "INR"), "it": ("Italy", "EUR"),
    "mx": ("Mexico", "MXN"), "nl": ("Netherlands", "EUR"), "nz": ("New Zealand", "NZD"), "pl": ("Poland", "PLN"),
    "sg": ("Singapore", "SGD"), "us": ("United States", "USD"), "za": ("South Africa", "ZAR"),
}


def _adzuna_job(r: dict, country_name: str, currency: str) -> Job:
    loc = ((r.get("location") or {}).get("display_name") or "").strip()
    if loc and not loc.endswith(country_name):
        loc = f"{loc}, {country_name}"
    predicted = r.get("salary_is_predicted") in ("1", 1)
    lo, hi = r.get("salary_min"), r.get("salary_max")
    salary = ""
    if lo or hi:
        salary = salary_text(int(lo) if lo else None, int(hi) if hi else None, currency)
        salary += " /year (estimate)" if predicted else " /year"
    lo_usd, hi_usd = (None, None) if predicted else usd_range(lo, hi, currency)
    return mk("adzuna", "adzuna", r["id"], title=text(r.get("title")),
              company=(r.get("company") or {}).get("display_name", ""), location=loc or country_name,
              url=r["redirect_url"], posted=iso_date(r.get("created")), salary=salary,
              salary_min_usd=lo_usd, salary_max_usd=hi_usd,
              tags=[t for t in (r.get("contract_type"), r.get("contract_time"),
                                (r.get("category") or {}).get("label")) if t],
              description=text(r.get("description")), snippet=True)


def weekday() -> str:
    """Today's weekday as 'mon' … 'sun'."""
    return dt.date.today().strftime("%a").lower()


def src_adzuna(cfg, get: Get) -> list[Job]:
    """Adzuna country search API. The app id/key come from the keychain via `secret` and are redacted from errors.
    `adzuna_weekdays` (e.g. ["mon"]) limits the calls to those days, for small API quotas."""
    days = [d.lower() for d in cfg["boards"].get("adzuna_weekdays", [])]
    if days and weekday() not in days:
        return []
    country = cfg["boards"].get("adzuna_country", "nl")
    if country not in ADZUNA_COUNTRIES:
        raise ValueError(f"adzuna_country {country!r} not supported")
    country_name, currency = ADZUNA_COUNTRIES[country]
    app_id, app_key = secret("adzuna_app_id"), secret("adzuna_app_key")
    if not app_id or not app_key:
        raise RuntimeError("no Adzuna key: see SETUP.md (Adzuna)")
    out: dict[str, Job] = {}
    for q in cfg["boards"].get("adzuna_queries", []):
        for page in range(1, ADZUNA_PAGES + 1):
            params = {"app_id": app_id, "app_key": app_key, "what": q, "results_per_page": ADZUNA_PER_PAGE,
                      "sort_by": "date", "content-type": "application/json"}
            url = f"https://api.adzuna.com/v1/api/jobs/{country}/search/{page}?" + urllib.parse.urlencode(params)
            rows = get_json(get, url).get("results", [])
            for r in rows:
                j = _adzuna_job(r, country_name, currency)
                out.setdefault(j["id"], j)
            if len(rows) < ADZUNA_PER_PAGE:
                break
    return list(out.values())


YC_PAUSE_S = 0.2           # between item requests
YC_TITLE = re.compile(r"^(?P<company>.+?)\s*\((?P<batch>YC [A-Z]\d{2})\)\s*(?:[-–—:|]\s*)?"
                      r"(?:is\s+hiring\b\s*(?:an?\s+)?)?(?P<role>.*)$", re.I)


def parse_yc_title(title: str) -> dict:
    """'Acme (YC W24) Is Hiring a Senior Backend Engineer' → company, batch, role and place."""
    m = YC_TITLE.match(title)
    if not m:
        return {"company": "", "batch": "", "role": title, "place": ""}
    role, place = m.group("role").strip(), ""
    if pm := re.match(r"^(.*?)\s*\((.+)\)$", role):
        role, place = pm.group(1), pm.group(2)
    elif pm := re.match(r"^(.*?)\s+in\s+([A-Z].*)$", role):
        role, place = pm.group(1), pm.group(2)
    return {"company": m.group("company").strip(), "batch": m.group("batch"),
            "role": role.strip(" :-–—|"), "place": place.strip()}


def src_yc(cfg, get: Get) -> list[Job]:
    """YC company jobs from the Hacker News jobstories API. The page is read only for kept titles without text."""
    out: list[Job] = []
    robots: urllib.robotparser.RobotFileParser | None = None
    robots_read = False
    for n, i in enumerate(get_json(get, "https://hacker-news.firebaseio.com/v0/jobstories.json")):
        if n:
            time.sleep(YC_PAUSE_S)
        item = get_json(get, f"https://hacker-news.firebaseio.com/v0/item/{i}.json")
        if not item or item.get("dead") or item.get("deleted") or item.get("type") != "job":
            continue
        title = item.get("title", "")
        p = parse_yc_title(title)
        role = p["role"] or title
        url = item.get("url") or f"https://news.ycombinator.com/item?id={i}"
        desc = text(item.get("text"))
        if not desc and "ycombinator.com" in url and re.search(cfg["filters"]["title_role"], title, re.I):
            if not robots_read:  # once per call; a failed read means no page fetch, not a failed source
                robots_read = True
                try:
                    robots = urllib.robotparser.RobotFileParser()
                    robots.parse(get("https://www.ycombinator.com/robots.txt").decode("utf-8", "replace").splitlines())
                except Exception:  # noqa: BLE001
                    robots = None
            if robots and robots.can_fetch("jobhunt", url):
                try:
                    desc = text(get(url).decode("utf-8", "replace"))
                except Exception:  # noqa: BLE001
                    pass
        out.append(mk("yc", "yc", i, title=role, company=p["company"], location=p["place"], url=url,
                      posted=iso_date(item.get("time")), tags=[p["batch"]] if p["batch"] else [], description=desc,
                      snippet=not desc))
    return out


HH_STATE = re.compile(r'<template[^>]*id="HH-Lux-InitialState"[^>]*>(.*?)</template>', re.S)
HH_PER_PAGE = 100
HH_MAX_PAGES = 5
HH_PAUSE_S = 1.0           # between vacancy-page requests


def _hh_state(raw: bytes) -> dict:
    m = HH_STATE.search(raw.decode("utf-8", "replace"))
    if not m:
        raise ValueError("headhunter: page has no embedded state (captcha or layout change?)")
    return json.loads(html.unescape(m.group(1)))


def _hh_job(r: dict) -> Job:
    comp = r.get("compensation") or {}
    cur, lo, hi = comp.get("currencyCode") or "", comp.get("from"), comp.get("to")
    salary = f"{salary_text(lo, hi, cur)} /month {'gross' if comp.get('gross') else 'net'}" if lo or hi else ""
    monthly = comp.get("mode") == "MONTH"
    lo_usd, hi_usd = usd_range(lo and lo * 12, hi and hi * 12, cur) if monthly else (None, None)
    formats = [f.lower().replace("_", "-") for w in r.get("workFormats") or [] for f in w.get("workFormatsElement", [])]
    loc = (r.get("area") or {}).get("name", "") + (f" ({', '.join(formats)})" if formats else "")
    company = r.get("company") or {}
    return mk("headhunter", "hh", r["vacancyId"], title=r.get("name", ""),
              company=company.get("visibleName") or company.get("name", ""), location=loc,
              url=(r.get("links") or {}).get("desktop", ""), posted=iso_date((r.get("publicationTime") or {}).get("$")),
              salary=salary, salary_min_usd=lo_usd, salary_max_usd=hi_usd,
              tags=[r["workExperience"]] if r.get("workExperience") else [])


def src_headhunter(cfg, get: Get) -> list[Job]:
    """hh.ru-family site (default headhunter.ge). The anonymous /vacancies API answers 403 (2026-11-28), so this
    reads the JSON state that the search and vacancy pages embed. One search per professional role in
    `headhunter_area`; the description (a request per vacancy) is fetched only for titles the prefilter keeps.
    A page without state (a captcha, 2026-11-30) ends the run, keeping the rows already read."""
    out: list[Job] = []
    try:
        _hh_fetch(cfg, get, out)
    except ValueError as e:
        if not out:
            raise
        raise PartialFetch(out, str(e)) from e
    return out


def _hh_fetch(cfg, get: Get, out: list[Job]) -> None:
    b, f = cfg["boards"], cfg["filters"]
    host = b.get("headhunter_host", "headhunter.ge")
    ids = set()
    for role in b.get("headhunter_roles", []):
        for page in range(HH_MAX_PAGES):
            params = {"area": b.get("headhunter_area", "28"), "professional_role": role,
                      "items_on_page": HH_PER_PAGE, "order_by": "publication_time", "page": page}
            res = _hh_state(get(f"https://{host}/search/vacancy?" + urllib.parse.urlencode(params)))
            res = res.get("vacancySearchResult") or {}
            for r in res.get("vacancies", []):
                if r["vacancyId"] in ids:
                    continue
                ids.add(r["vacancyId"])
                j = _hh_job(r)
                if j["url"] and re.search(f["title_role"], j["title"], re.I) and not re.search(f["title_exclude"], j["title"], re.I):
                    time.sleep(HH_PAUSE_S)
                    v = _hh_state(get(j["url"]))["vacancyView"]["vacancyFull"]["vacancy"]
                    j["description"] = text(v.get("description"))
                out.append(j)
            if (page + 1) * HH_PER_PAGE >= res.get("totalResults", 0):
                break


GETMATCH_PER_PAGE = 100
GETMATCH_PAUSE_S = 1.0     # between vacancy-page requests
GETMATCH_DESC = re.compile(r'<section class="b-vacancy-description[^"]*">(.*?)</section>', re.S)


def _getmatch_job(r: dict) -> Job:
    loc = ", ".join(f"{i['label']} ({i['format'].replace('relocation_company', 'relocation')})"
                    for i in r.get("location_items") or [])
    return mk("getmatch", "getmatch", r["id"], title=r.get("position", ""), company=(r.get("company") or {}).get("name", ""),
              location=loc, url="https://getmatch.ru" + r["url"], posted=iso_date(r.get("published_at")),
              salary=(r.get("salary_description") or "").replace("‍", ""),
              tags=[s["name"] for s in r.get("skills_objects") or []], description=text(r.get("offer_description")))


def src_getmatch(cfg, get: Get) -> list[Job]:
    """getmatch.ru (Russian-speaking IT market). Each `getmatch_queries` entry is the query string of a filtered
    getmatch.ru/vacancies URL; the public /api/offers endpoint takes the same parameters. It returns a short summary
    only, so the full text is read from the vacancy page, fetched only for titles the prefilter keeps."""
    f = cfg["filters"]
    out, ids = [], set()
    for q in cfg["boards"].get("getmatch_queries", []):
        offset, total = 0, 1
        while offset < total:
            res = get_json(get, f"https://getmatch.ru/api/offers?{q}&limit={GETMATCH_PER_PAGE}&offset={offset}")
            total, offset = res["meta"]["total"], offset + GETMATCH_PER_PAGE
            for r in res["offers"]:
                if r["id"] in ids:
                    continue
                ids.add(r["id"])
                j = _getmatch_job(r)
                if re.search(f["title_role"], j["title"], re.I) and not re.search(f["title_exclude"], j["title"], re.I):
                    time.sleep(GETMATCH_PAUSE_S)
                    m = GETMATCH_DESC.search(get(j["url"]).decode("utf-8", "replace"))
                    j["description"] = text(m.group(1)) if m else j["description"]
                out.append(j)
    return out


def src_greenhouse(cfg, get: Get) -> list[Job]:
    def org_jobs(org):
        rows = get_json(get, f"https://boards-api.greenhouse.io/v1/boards/{org}/jobs?content=true").get("jobs", [])
        return [mk("greenhouse", "ats", f"{org}:{r['id']}", title=r.get("title", ""), company=org,
                   location=(r.get("location") or {}).get("name", ""), url=r.get("absolute_url", ""),
                   posted=iso_date(r.get("first_published") or r.get("updated_at")),
                   description=text(html.unescape(r.get("content") or ""))) for r in rows]
    return each_org(cfg["ats"].get("greenhouse", []), org_jobs)


def src_ashby(cfg, get: Get) -> list[Job]:
    def org_jobs(org):
        out = []
        data = get_json(get, f"https://api.ashbyhq.com/posting-api/job-board/{org}?includeCompensation=true")
        for r in data.get("jobs", []):
            loc = r.get("location") or ""
            if r.get("isRemote"):
                loc = f"{loc} (remote)".strip()
            comp = (r.get("compensation") or {}).get("compensationTierSummary") or ""
            out.append(mk("ashby", "ats", f"{org}:{r['id']}", title=r.get("title", ""), company=org, location=loc,
                          url=r.get("jobUrl", ""), posted=iso_date(r.get("publishedAt")), salary=comp,
                          description=text(r.get("descriptionPlain") or r.get("descriptionHtml"))))
        return out
    return each_org(cfg["ats"].get("ashby", []), org_jobs)


def src_lever(cfg, get: Get) -> list[Job]:
    def org_jobs(org):
        return [mk("lever", "ats", f"{org}:{r['id']}", title=r.get("text", ""), company=org,
                   location=(r.get("categories") or {}).get("location", ""), url=r.get("hostedUrl", ""),
                   posted=iso_date(r.get("createdAt")),
                   description=text(r.get("descriptionPlain") or r.get("description")))
                for r in get_json(get, f"https://api.lever.co/v0/postings/{org}?mode=json")]
    return each_org(cfg["ats"].get("lever", []), org_jobs)


def src_workable(cfg, get: Get) -> list[Job]:
    def org_jobs(org):
        out = []
        data = get_json(get, f"https://apply.workable.com/api/v1/widget/accounts/{org}?details=true")
        rows: dict[str, list[dict]] = {}
        for r in data.get("jobs", []):  # the widget returns one row per country: merge them
            rows.setdefault(r["shortcode"], []).append(r)
        for code, group in rows.items():
            r = group[0]
            countries = list(dict.fromkeys(g["country"] for g in group if g.get("country")))
            remote = " (remote)" if r.get("telecommuting") else ""
            out.append(mk("workable", "ats", f"{org}:{code}", title=r.get("title", ""),
                          company=data.get("name") or org, location=", ".join(countries) + remote,
                          url=r.get("url", ""), posted=iso_date(r.get("published_on")),
                          description=text(r.get("description"))))
        return out
    return each_org(cfg["ats"].get("workable", []), org_jobs)


SOURCES: dict[str, Callable] = {
    "remoteok": src_remoteok, "himalayas": src_himalayas, "wwr": src_wwr, "remotive": src_remotive,
    "workingnomads": src_workingnomads, "jobicy": src_jobicy, "hn": src_hn, "habr": src_habr,
    "headhunter": src_headhunter, "getmatch": src_getmatch, "greenhouse": src_greenhouse, "ashby": src_ashby, "lever": src_lever, "workable": src_workable,
    "adzuna": src_adzuna, "yc": src_yc,
}
# Which config key switches each source on (a truthy bool or a non-empty list).
SOURCE_KEYS = {
    "remoteok": ("boards", "remoteok"), "himalayas": ("boards", "himalayas_queries"),
    "wwr": ("boards", "wwr_categories"), "remotive": ("boards", "remotive_categories"),
    "workingnomads": ("boards", "workingnomads"), "jobicy": ("boards", "jobicy_industries"),
    "hn": ("boards", "hn"), "habr": ("boards", "habr_queries"), "headhunter": ("boards", "headhunter_roles"),
    "getmatch": ("boards", "getmatch_queries"),
    "greenhouse": ("ats", "greenhouse"), "ashby": ("ats", "ashby"), "lever": ("ats", "lever"),
    "workable": ("ats", "workable"), "adzuna": ("boards", "adzuna_queries"), "yc": ("boards", "yc"),
}


def enabled_sources(cfg) -> dict[str, Callable]:
    return {n: f for n, f in SOURCES.items() if cfg.get(SOURCE_KEYS[n][0], {}).get(SOURCE_KEYS[n][1])}


# ---------- filtering & dedupe ----------

def reject_reason(j: Job, cfg, today: dt.date) -> str | None:
    """Return why a job is dropped before the LLM sees it, or None to keep it."""
    f = cfg["filters"]
    rx = lambda key, s: re.search(f[key], s, re.I)  # noqa: E731
    if not rx("title_role", j["title"]) or rx("title_exclude", j["title"]):
        return "title"
    # Most YC posts link off-site with no text: past the title filter, the agent fetches the page and judges it.
    if j["kind"] == "yc" and not j["description"]:
        return None
    blob = " ".join([j["title"], " ".join(j["tags"]), j["description"][:4000]])
    if not rx("stack", blob):
        return "stack"
    if rx("location_exclude", j["location"]):
        return "location"
    # ATS feeds and HN/YC mix onsite roles in: require an allowed location, or a relocation/visa phrase in the text.
    if j["kind"] in ("ats", "hn", "yc") and not (rx("location_allow", j["location"]) or rx("text_allow", j["description"])):
        return "location"
    if j["posted"]:
        # hh and getmatch list only open vacancies, so a listed one is still open, like a role on a company's own board.
        limit = cfg["max_age_days_ats"] if j["kind"] in ("ats", "hn", "hh", "getmatch") else cfg["max_age_days"]
        if (today - dt.date.fromisoformat(j["posted"])).days > limit:
            return "age"
    hi = j["salary_max_usd"]
    if hi and MIN_PLAUSIBLE_ANNUAL <= hi < cfg["salary_floor_usd_year"]:
        return "salary"
    return None


LEGAL_FORMS = re.compile(r"(?:[\s,]+(?:&\s*co\.?\s*kg|inc|llc|ltd|limited|gmbh|ag|se|b\.?v|plc|s\.?a|sas|srl|oy|ab|as|aps|kg|corp|corporation))+\.?$", re.I)
GENDER_TAGS = re.compile(r"\(\s*(?:[mwfhd]\s*/\s*[mwfhd](?:\s*/\s*[mwfhdx])?|all genders?)\s*\)|\b[mwf]/[mwf]/[dx]\b", re.I)
REMOTE_WORDS = re.compile(r"remote|anywhere|worldwide|distributed|удал[её]нн", re.I)
BOARD_HOSTS = re.compile(r"(^|\.)(remoteok\.com|weworkremotely\.com|remotive\.com|workingnomads\.com|jobicy\.com|himalayas\.app"
                         r"|ycombinator\.com|habr\.com|headhunter\.[a-z]+|hh\.[a-z]+|rabota\.by|getmatch\.ru|adzuna\.[a-z.]+)$")
TRACKING_PARAMS = re.compile(r"^(utm_.*|gh_src|source|src|ref|lever-source|trk)$", re.I)


def norm_company(name: str) -> str:
    """'Zalando SE', 'Acme GmbH & Co. KG', 'ООО «Ромашка»' → 'zalando', 'acme', 'ромашка'."""
    s = re.sub(r"^\s*ооо\s+", "", name.strip(), flags=re.I)
    return re.sub(r"[^a-z0-9а-яё]+", "", LEGAL_FORMS.sub("", s).lower())


def norm_title(title: str) -> str:
    """Gender tags and punctuation drop out; level words stay, so Senior and Lead never match."""
    return re.sub(r"[^a-z0-9а-яё+#]+", "", GENDER_TAGS.sub("", title).lower())


def norm_place(j: Job) -> str:
    """'remote' for remote-only boards and remote listings, else the city: the location's first part, letters only."""
    if j["kind"] == "board" or REMOTE_WORDS.search(j["location"]):
        return "remote"
    return re.sub(r"[^a-zа-яё]+", "", re.split(r"[,/|;(·–—]| - ", j["location"], maxsplit=1)[0].lower())


def apply_key(url: str) -> str:
    """The employer's own job link without tracking parameters; '' for job-board links."""
    p = urllib.parse.urlsplit(url.strip())
    host = p.netloc.lower().removeprefix("www.")
    if not host or BOARD_HOSTS.search(host):
        return ""
    query = urllib.parse.urlencode([(k, v) for k, v in urllib.parse.parse_qsl(p.query) if not TRACKING_PARAMS.match(k)])
    return host + p.path.rstrip("/") + (f"?{query}" if query else "")


def dupkeys(j: Job) -> list[str]:
    """Keys a listing is deduped by: its id, company+title+place (never across companies, cities or levels),
    and the employer's own link. A listing without a company gets no title key."""
    keys = [j["id"]]
    if company := norm_company(j["company"]):
        keys.append(f"t:{company}|{norm_title(j['title'])}|{norm_place(j)}")
    if link := apply_key(j["url"]):
        keys.append(f"u:{link}")
    return keys


def run(cfg, state: Path, today: dt.date, get: Get | None, sources: dict | None = None,
        recent: set[str] = frozenset()) -> dict:
    """One fetch pass. Returns the run summary (also appended to runs.jsonl).

    `recent` holds normalised companies applied to lately (see recent_companies): their rows are dropped before
    triage and not marked seen, so they come back once the window is over.
    """
    state.mkdir(parents=True, exist_ok=True)
    seen_path = state / "seen.json"
    seen: dict[str, str] = json.loads(seen_path.read_text()) if seen_path.exists() else {}
    cutoff = (today - dt.timedelta(days=SEEN_TTL_DAYS)).isoformat()
    seen = {k: v for k, v in seen.items() if v >= cutoff}

    summary = {"date": today.isoformat(), "sources": {}, "new": 0}
    fresh: list[Job] = []
    for name, fn in (sources if sources is not None else enabled_sources(cfg)).items():
        stat = {"fetched": 0, "kept": 0, "rejected": {}, "error": None, "secs": 0.0}
        summary["sources"][name] = stat
        t0 = time.monotonic()
        try:
            jobs = fn(cfg, get)
        except PartialFetch as e:
            stat["error"] = redact(f"partial: {e}")
            jobs = e.jobs
        except Exception as e:  # noqa: BLE001 — one broken source must not stop the run
            stat["error"] = redact(f"{type(e).__name__}: {e}")
            continue
        finally:
            stat["secs"] = round(time.monotonic() - t0, 1)
            print(f"  {name}: {stat['secs']}s", file=sys.stderr, flush=True)
        stat["fetched"] = len(jobs)
        for j in jobs:
            why = reject_reason(j, cfg, today) or ("applied" if norm_company(j["company"]) in recent else None)
            if why:
                stat["rejected"][why] = stat["rejected"].get(why, 0) + 1
                continue
            keys = dupkeys(j)
            if any(k in seen for k in keys):
                continue
            for k in keys:
                seen[k] = today.isoformat()
            stat["kept"] += 1
            fresh.append(j)

    summary["new"] = len(fresh)
    (state / "new").mkdir(exist_ok=True)
    stem = state / "new" / today.isoformat()
    with open(f"{stem}.jsonl", "a", encoding="utf-8") as fh:
        for j in fresh:
            fh.write(json.dumps(j, ensure_ascii=False) + "\n")
    write_tsv(Path(f"{stem}.tsv"), Path(f"{stem}.jsonl"))
    seen_path.write_text(json.dumps(seen, ensure_ascii=False))
    with open(state / "runs.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(summary, ensure_ascii=False) + "\n")
    return summary


TSV_COLS = ["id", "source", "company", "title", "location", "salary", "posted", "snippet"]


def write_tsv(tsv: Path, jsonl: Path) -> None:
    """Compact triage view of the day's jsonl (one row per job) so the LLM can scan hundreds cheaply."""
    clean = lambda s: re.sub(r"[\t\n\r]+", " ", str(s or ""))  # noqa: E731
    rows = ["\t".join(TSV_COLS)]
    for line in jsonl.read_text(encoding="utf-8").splitlines():
        j = json.loads(line)
        j["snippet"] = j["description"][:160]
        rows.append("\t".join(clean(j[c])[:200] for c in TSV_COLS))
    tsv.write_text("\n".join(rows) + "\n", encoding="utf-8")


# ---------- scoring ----------
# The agent (SKILL.md) judges fit and writes one JSON line per listing into <state>/scored/<date>.jsonl.
# This code only validates those lines, adds them up and keeps the caps.

WEIGHTS = {"requirements": 45, "role": 20, "location": 15, "seniority": 10, "pay": 10}
MET = {"yes": 1.0, "partial": 0.5, "no": 0.0}
MUST_WEIGHT = 3                     # a must-have counts this many times a nice-to-have
ROLE_LEVELS = ("unrelated", "loosely related", "related", "closely matching")
SENIORITY = {"fits": 1.0, "below": 0.5, "above": 0.5, "far-below": 0.0, "far-above": 0.0}
LOCATION = {"fits": 1.0, "stretch": 0.5, "cannot": 0.0}
PAY = {"above-target": 1.0, "between": 0.75, "unknown": 0.5, "borderline": 0.25, "below-floor": 0.0}
ADJUST_EACH, ADJUST_TOTAL = 10, 15
DRAFT_AT, LOOK_AT, ASK_FIRST_AT = 70, 55, 75
BUCKETS = ("ready", "ask_first", "stretch", "worth_a_look", "low", "skipped")   # also the rank order


def validate_answer(a: dict) -> list[str]:
    """Problems with one answer or dismissal line, as '<field>: <problem>' (empty = valid)."""
    if not isinstance(a, dict):
        return ["line: not a JSON object"]
    p: list[str] = []
    if not isinstance(a.get("id"), str) or not a["id"]:
        p.append("id: must be a non-empty string")
    if "dismissed" in a:
        d = a["dismissed"]
        ok = isinstance(d, str)
        if ok:
            try:
                dt.date.fromisoformat(d)
            except ValueError:
                ok = False
        if not ok:
            p.append("dismissed: must be a YYYY-MM-DD date")
        if "reason" in a and not isinstance(a["reason"], str):
            p.append("reason: must be a string")
        return p
    for key in ("company", "title", "url", "source", "posted", "why"):
        if key not in a:
            p.append(f"{key}: missing")
        elif not isinstance(a[key], str):
            p.append(f"{key}: must be a string")
    if "requirements" not in a:
        p.append("requirements: missing")
    elif not isinstance(a["requirements"], list):
        p.append("requirements: must be a list")
    else:
        for i, r in enumerate(a["requirements"]):
            if not isinstance(r, dict):
                p.append(f"requirements[{i}]: not a JSON object")
                continue
            if not isinstance(r.get("text"), str) or not r["text"]:
                p.append(f"requirements[{i}].text: must be a non-empty string")
            if not isinstance(r.get("must"), bool):
                p.append(f"requirements[{i}].must: must be a bool")
            if r.get("met") not in MET:
                p.append(f"requirements[{i}].met: must be one of {'|'.join(MET)}")
            for key in ("skill", "evidence"):
                if not isinstance(r.get(key), str):
                    p.append(f"requirements[{i}].{key}: must be a string")
    if "role" not in a:
        p.append("role: missing")
    elif isinstance(a["role"], bool) or not isinstance(a["role"], int) or not 0 <= a["role"] <= 3:
        p.append("role: must be an int 0-3")
    for key, enum in (("seniority", SENIORITY), ("location", LOCATION), ("pay", PAY)):
        if key not in a:
            p.append(f"{key}: missing")
        elif a[key] not in enum:
            p.append(f"{key}: must be one of {'|'.join(enum)}")
    if "adjustments" not in a:
        p.append("adjustments: missing")
    elif not isinstance(a["adjustments"], list):
        p.append("adjustments: must be a list")
    else:
        for i, x in enumerate(a["adjustments"]):
            if not isinstance(x, dict):
                p.append(f"adjustments[{i}]: not a JSON object")
                continue
            if not isinstance(x.get("rule"), str) or not x["rule"]:
                p.append(f"adjustments[{i}].rule: must be a non-empty string")
            points = x.get("points")
            if isinstance(points, bool) or not isinstance(points, int) or abs(points) > ADJUST_EACH:
                p.append(f"adjustments[{i}].points: must be an int with abs <= {ADJUST_EACH}")
    if "hard_no" not in a:
        p.append("hard_no: missing")
    elif a["hard_no"] is not None and (not isinstance(a["hard_no"], str) or not a["hard_no"]):
        p.append("hard_no: must be null or a non-empty string")
    if "thin" not in a:
        p.append("thin: missing")
    elif not isinstance(a["thin"], bool):
        p.append("thin: must be a bool")
    if "red_flags" not in a:
        p.append("red_flags: missing")
    elif not isinstance(a["red_flags"], list) or not all(isinstance(x, str) for x in a["red_flags"]):
        p.append("red_flags: must be a list of strings")
    return p


def score_answer(a: dict) -> dict:
    """Adds up one answer: each factor's share of its weight (factors that can't be judged are left out and the
    rest rescaled), plus the adjustments, then the lowest cap that holds. Code never judges fit."""
    reqs = a["requirements"]
    shares = {"role": a["role"] / (len(ROLE_LEVELS) - 1), "location": LOCATION[a["location"]],
              "seniority": SENIORITY[a["seniority"]], "pay": PAY[a["pay"]]}
    if reqs:
        weights = [MUST_WEIGHT if r["must"] else 1 for r in reqs]
        shares["requirements"] = sum(w * MET[r["met"]] for w, r in zip(weights, reqs)) / sum(weights)
    judged = sum(WEIGHTS[f] for f in shares)
    adjust = max(-ADJUST_TOTAL, min(ADJUST_TOTAL, sum(x["points"] for x in a["adjustments"])))

    def raw(location_share: float) -> int:
        parts = {**shares, "location": location_share}
        return max(0, min(100, round(100 * sum(WEIGHTS[f] * s for f, s in parts.items()) / judged + adjust)))

    must = [r for r in reqs if r["must"]]
    missed = [r["text"] for r in must if r["met"] == "no"]
    caps = {}
    if a["hard_no"]:
        caps["hard_no"] = (0, f"hard no: {a['hard_no']}")
    if len(missed) >= 2:
        caps["must"] = (49, f"{len(missed)} must-haves not met")
    elif missed:
        caps["must"] = (69, f"must-have not met: {missed[0]}")
    # Calibrated 2026-12-05 on past digests: without these two caps, Middle roles and loosely related ones
    # (old scores 60-62) landed at 77-88 and would have been drafted.
    if a["role"] <= 1:
        caps["role"] = (69, f"role {ROLE_LEVELS[a['role']]}")
    if a["seniority"] not in ("fits", "above"):
        caps["seniority"] = (69, f"seniority {a['seniority']}")
    if a["location"] == "cannot":
        caps["location"] = (49, "location: can't work there")
    elif a["location"] == "stretch":
        caps["location"] = (69, "location near-miss: ask first")
    if a["pay"] == "below-floor":
        caps["pay"] = (49, "pay below the floor")
    if a["thin"]:
        caps["thin"] = (60, "listing too thin to judge")

    def capped(value: int, skip: tuple[str, ...] = ()) -> tuple[int, str]:
        held = [c for k, c in caps.items() if k not in skip and c[0] < value]
        return min(held) if held else (value, "")

    uncapped = raw(shares["location"])
    score, cap_reason = capped(uncapped)
    if a["hard_no"]:
        bucket = "skipped"
    elif a["location"] == "stretch" and not missed and capped(raw(1.0), ("location",))[0] >= ASK_FIRST_AT:
        bucket = "ask_first"
    elif len(missed) == 1 and capped(uncapped, ("must",))[0] >= DRAFT_AT:
        bucket = "stretch"
    elif score >= DRAFT_AT:
        bucket = "ready"
    elif score >= LOOK_AT:
        bucket = "worth_a_look"
    else:
        bucket = "low"
    lines = [f"{f.title()} {round(WEIGHTS[f] * s * 100 / judged)}/{round(WEIGHTS[f] * 100 / judged)}: {why}"
             for f, s, why in factor_reasons(a, shares)]
    if adjust:
        lines.append(f"Adjustments {adjust:+d}: " + ", ".join(f"{x['rule']} ({x['points']:+d})" for x in a["adjustments"]))
    if cap_reason:
        lines.append(f"Capped at {score}: {cap_reason}")
    met = lambda rs: sum(r["met"] == "yes" for r in rs)  # noqa: E731
    return {"score": score, "bucket": bucket, "cap_reason": cap_reason, "missing_must": len(missed),
            "share": shares.get("requirements", -1.0),
            "coverage": f"{met(must)}/{len(must)} must · {met(reqs)}/{len(reqs)} all", "lines": lines}


def factor_reasons(a: dict, shares: dict) -> list[tuple[str, float, str]]:
    """(factor, share, reason) per judged factor, in the order requirements, role, location, seniority, pay."""
    reqs = a["requirements"]
    out = []
    if reqs:
        yes = sum(r["met"] == "yes" for r in reqs)
        partial = sum(r["met"] == "partial" for r in reqs)
        out.append(("requirements", shares["requirements"], f"{yes}/{len(reqs)} met, {partial} partly"))
    out += [("role", shares["role"], ROLE_LEVELS[a["role"]]),
            ("location", shares["location"], a["location"]),
            ("seniority", shares["seniority"], a["seniority"]),
            ("pay", shares["pay"], a["pay"])]
    return out


BACKLOG_DAYS = 21                   # a listing first scored longer ago drops out
RECENT_COMPANY_DAYS = 60


def load_scored(state: Path) -> tuple[dict[str, dict], list[str]]:
    """Every answer line under <state>/scored/, latest per id, with the first date it was scored."""
    records: dict[str, dict] = {}
    problems: list[str] = []
    for path in sorted((state / "scored").glob("*.jsonl")):
        day = dt.date.fromisoformat(path.stem)
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            where = f"scored/{path.name}:{n}: "
            try:
                a = json.loads(line)
            except json.JSONDecodeError:
                problems.append(where + "line: not valid JSON")
                continue
            bad = validate_answer(a)
            if bad:
                problems.extend(where + p for p in bad)
                continue
            if "dismissed" in a:
                if a["id"] in records:
                    records[a["id"]]["dismissed"] = day
                continue
            prev = records.get(a["id"])
            records[a["id"]] = {"answer": a, "first": prev["first"] if prev else day,
                                "dismissed": prev["dismissed"] if prev else None}
    return records, problems


def recent_companies(apps: Path, today: dt.date) -> set[str]:
    """Normalised companies with an application folder dated in the last RECENT_COMPANY_DAYS (skipped ones aside)."""
    recent = set()
    for note in apps.glob("*/job.md"):
        fm = read_frontmatter(note)
        d = _date(note.parent.name)
        if fm.get("company") and fm.get("status") != "skipped" and d and (today - d).days <= RECENT_COMPANY_DAYS:
            recent.add(norm_company(fm["company"]))
    recent.discard("")
    return recent


def backlog(records: dict, apps: Path, today: dt.date) -> tuple[list[dict], dict[str, int]]:
    """Scored listings still worth showing: not dismissed, drafted, expired or already applied to."""
    job_ids, links, counts = set(), set(), {}
    recent = recent_companies(apps, today)

    def drop(why: str) -> None:
        counts[why] = counts.get(why, 0) + 1

    for note in apps.glob("*/job.md"):
        fm = read_frontmatter(note)
        if fm.get("job_id"):
            job_ids.add(fm["job_id"])
        if fm.get("url"):
            links |= {fm["url"], apply_key(fm["url"])}
    links.discard("")
    rows = []
    for jid, rec in records.items():
        a = rec["answer"]
        s = score_answer(a)
        if rec["dismissed"]:
            drop("dismissed")
        elif jid in job_ids or a["url"] in links or apply_key(a["url"]) in links:
            drop("drafted")
        elif (today - rec["first"]).days > BACKLOG_DAYS:
            drop("expired")
        elif norm_company(a["company"]) in recent:
            drop("already applied")
        elif s["bucket"] == "skipped":
            drop("skipped")
        elif s["bucket"] == "low":
            drop("low")
        else:
            rows.append({**s, "id": jid, "company": a["company"], "title": a["title"], "url": a["url"],
                         "source": a["source"], "why": a["why"], "red_flags": a["red_flags"],
                         "first": rec["first"].isoformat()})
    rows.sort(key=lambda r: (BUCKETS.index(r["bucket"]), r["missing_must"], -r["share"], -r["score"],
                             -dt.date.fromisoformat(r["first"]).toordinal()))
    return rows, counts


def render_backlog(rows: list[dict], counts: dict[str, int], today: dt.date) -> str:
    """Markdown backlog in the style of render_dashboard: one table per non-empty bucket."""
    clean = lambda s: str(s).replace("|", "/")  # noqa: E731
    sections = [("ready", "## Ready to draft (≥ 70)"), ("ask_first", "## Ask first (location near-miss)"),
                ("stretch", "## Stretch (a must-have not met)"), ("worth_a_look", "## Worth a look (55–69)")]
    parts = [f"""---
type: career
updated: {today.isoformat()}
tags:
  - career
  - job-hunt
---
# Job backlog

> Generated by `jobhunt.py score` (daily run): don't edit. Listings scored in the last 21 days, not drafted, dismissed or already applied to. Dismiss one by telling /jobs (or a line in inbox.md).
"""]
    for bucket, heading in sections:
        group = [r for r in rows if r["bucket"] == bucket]
        if not group:
            continue
        lines = [heading, "", "| Score | Coverage | Company | Role | First seen | Why |", "|---|---|---|---|---|---|"]
        for r in group:
            company = f"[{r['company']}]({r['url']})" if r["url"] else r["company"]
            why = r["why"] + (f" · {r['cap_reason']}" if r["cap_reason"] else "")
            lines.append(f"| {r['score']} | {clean(r['coverage'])} | {clean(company)} | {clean(r['title'])} | "
                         f"{r['first']} | {clean(why)} |")
        parts.append("\n".join(lines) + "\n")
    dropped = ", ".join(f"{n} {k}" for k, n in counts.items()) if counts else "none"
    parts.append(f"Dropped: {dropped}\n")
    return "\n".join(parts)


# ---------- fact check ----------
NUM = re.compile(r"(?<![\w.,])(\d{1,3}(?:[, ]\d{3})+(?![\d])|\d{1,3}(?:\.\d{3})+(?![\d.])|\d+(?:[.,]\d+)?)(?:\s?([kKmM])\b|(%|\+))?")
NUM_WORDS = dict(zip("two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
                     "seventeen eighteen nineteen twenty".split(), range(2, 21)))
NAME = re.compile(r"(?<![\w./])[A-ZА-ЯЁ][\w+#./]*[\w+#]")
CREDENTIAL = re.compile(r"certif|licen[cs]ed|accredit|сертифи|лиценз", re.I)
CREDENTIAL_WINDOW = 40     # chars either side of the credential word whose names are checked
NAME_STOPWORDS = set("I January February March April May June July August September October November December "
                     "Jan Feb Mar Apr Jun Jul Aug Sep Sept Oct Nov Dec Monday Tuesday Wednesday Thursday Friday "
                     "Saturday Sunday Dear Hi Hello Regards Best Kind Sincerely Thanks Thank Hiring Team".split())

# A short list of verbs that can turn a contribution into ownership. These are review cues, not findings.
# Building is only a cue when the matching source describes contributing or supporting.
BUILD_VERBS = ("built", "создал", "создала", "построил", "построила")
SUPPORT_VERBS = ("contributed", "supported", "участвовал", "участвовала", "поддерживал", "поддерживала")
SCOPE_VERBS = re.compile(r"\b(?:" + "|".join((
    "designed", "architected", "led", "owned", "managed", "headed", "spearheaded",
    "спроектировал", "спроектировала", "руководил", "руководила", "возглавил", "возглавила",
    "отвечал за", "отвечала за", *BUILD_VERBS, *SUPPORT_VERBS,
)) + r")\b")


def numbers(s: str) -> list[tuple[str, float]]:
    """Every number in s as (as written, value): '4,000', '4 000', '4.000' and '4k' are all 4000; '2.5m' is 2.5e6;
    '30%' and '10+' are 30 and 10. Number words two to twenty count too ('one' is too common to check)."""
    out = []
    for m in NUM.finditer(s):
        raw, mult = m.group(1), (m.group(2) or "").lower()
        thousands = re.fullmatch(r"\d{1,3}(?:[, ]\d{3})+|\d{1,3}(?:\.\d{3})+", raw)
        value = float(re.sub(r"[,. ]", "", raw)) if thousands else float(raw.replace(",", "."))
        out.append((m.group(0).strip(), value * {"k": 1e3, "m": 1e6}.get(mult, 1)))
    for m in re.finditer(r"\b(" + "|".join(NUM_WORDS) + r")\b", s, re.I):
        out.append((m.group(1), float(NUM_WORDS[m.group(1).lower()])))
    return out


def sentences(s: str) -> list[str]:
    """Lines, then sentences: what a finding quotes, and where 'mid-sentence' starts."""
    return [x.strip() for line in s.splitlines() for x in re.split(r"(?<=[.!?])\s+", line) if x.strip()]


def names(sentence: str, everywhere: bool = False) -> list[str]:
    """Capitalised words (PostgreSQL, Node.js, C#, AWS…) except the sentence's first word and NAME_STOPWORDS;
    with everywhere=True the first word counts too (used for credential sentences)."""
    return [m.group(0) for m in NAME.finditer(sentence)
            if (everywhere or m.start() > 0) and m.group(0) not in NAME_STOPWORDS]


def backed_name(token: str, backing: str) -> bool:
    """Backed as written, or (for 'CI/CD', 'TypeScript/JavaScript') when every slash part is."""
    found = lambda t: re.search(rf"(?<![\w]){re.escape(t)}(?![\w])", backing, re.I) is not None  # noqa: E731
    return found(token) or all(p in NAME_STOPWORDS or (p and found(p)) for p in token.split("/"))


def load_backing(hunt: Path, profile: list[str]) -> tuple[str, str | None]:
    """Return the combined backing text and the master HTML, if present."""
    backing = "\n".join(Path(f).read_text(encoding="utf-8")
                        for pattern in profile
                        for f in sorted(glob.glob(os.path.normpath(str(hunt / pattern)))))
    master = hunt / "cv-master.html"
    if not master.exists():
        return backing, None
    markup = master.read_text(encoding="utf-8")
    return "\n".join((backing, text(markup, limit=None))), markup


class _Provenance(HTMLParser):
    """Capture the tag, source, and full text of bullets and the summary."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[tuple[str, str | None, str]] = []
        self.header = 0
        self.section = 0
        self.captured_p = False
        self.open: list[dict] = []

    def handle_starttag(self, tag, attrs):
        if tag == "header":
            self.header += 1
            return
        if self.header:
            return
        if tag == "section":
            self.section += 1
        keep = tag == "li" or (tag == "p" and self.section == 1 and not self.captured_p)
        if keep:
            if tag == "p":
                self.captured_p = True
            self.open.append({"tag": tag, "src": dict(attrs).get("data-src"), "parts": []})

    def handle_endtag(self, tag):
        if tag == "header":
            self.header = max(0, self.header - 1)
            return
        for i in range(len(self.open) - 1, -1, -1):
            if self.open[i]["tag"] == tag:
                frame = self.open.pop(i)
                claim = re.sub(r"\s+", " ", "".join(frame["parts"])).strip()
                self.out.append((tag, frame["src"], claim))
                break

    def handle_data(self, data):
        if not self.header:
            for frame in self.open:
                frame["parts"].append(data)


def cv_claims(markup: str) -> list[tuple[str, str | None, str]]:
    """Return the CV's bullets and summary with their sources."""
    p = _Provenance()
    p.feed(markup)
    return p.out


def provenance(markup: str) -> list[tuple[str | None, str]]:
    """Source and text snippet for each CV bullet and the summary."""
    return [(src, claim[:60]) for _, src, claim in cv_claims(markup)]


def master_scope(markup: str) -> dict[str, set[str]]:
    """Group scope verbs from master bullets by exact citation."""
    sources: dict[str, set[str]] = {}
    for tag, src, claim in cv_claims(markup):
        if tag == "li" and src is not None:
            sources.setdefault(src, set()).update(SCOPE_VERBS.findall(claim.casefold()))
    return sources


def review_bullet(src: str, claim: str, scope: dict[str, set[str]]) -> str:
    """Return an advisory reason for a citation or possible scope change."""
    if src not in scope:
        return "" if src.startswith("profile:") else "Unknown citation"
    original = scope[src]
    new_verbs = dict.fromkeys(SCOPE_VERBS.findall(claim.casefold()))
    escalations = [verb for verb in new_verbs if verb not in original and verb not in SUPPORT_VERBS
                   and (verb not in BUILD_VERBS or original.intersection(SUPPORT_VERBS))]
    return f"Possible verb escalation: {', '.join(escalations)}" if escalations else ""


def body(markup: str) -> str:
    """The draft's text after the header: name and contact details are never checked."""
    return text(markup.split("</header>", 1)[-1], limit=None)


def check_app(
    app: Path, backing: str, scope: dict[str, set[str]] | None = None,
) -> tuple[list[tuple[str, str, str, str]], list[tuple[str, str, str]]]:
    """Return automated findings and advisory CV review rows."""
    seen: set[tuple[str, str, str]] = set()
    out: list[tuple[str, str, str, str]] = []
    review: list[tuple[str, str, str]] = []

    def add(fname: str, kind: str, token: str, sentence: str = "") -> None:
        if (fname, kind, token) not in seen:
            seen.add((fname, kind, token))
            out.append((fname, kind, token, sentence))

    backed_numbers = {round(v, 6) for _, v in numbers(backing)}
    for fname in ("cv.html", "cover-letter.html"):
        path = app / fname
        if not path.exists():
            continue
        markup = path.read_text(encoding="utf-8")
        name_backing = backing
        if fname == "cover-letter.html" and (app / "job.md").exists():
            name_backing += "\n" + (app / "job.md").read_text(encoding="utf-8")
        for sentence in sentences(body(markup)):
            for raw, value in numbers(sentence):
                if round(value, 6) not in backed_numbers:
                    add(fname, "number", raw, sentence)
            for token in names(sentence):
                if not backed_name(token, name_backing):
                    add(fname, "name", token, sentence)
            cred = CREDENTIAL.search(sentence)
            if cred:
                # Only the names next to the credential word name the credential; the sentence's first word
                # (a capitalised verb in Russian) usually doesn't.
                near = sentence[max(0, cred.start() - CREDENTIAL_WINDOW):cred.end() + CREDENTIAL_WINDOW]
                suspect = [t for t in names(sentence, everywhere=True) if not CREDENTIAL.search(t) and t in near]
                if not CREDENTIAL.search(backing) or any(not backed_name(t, name_backing) for t in suspect):
                    add(fname, "credential", cred.group(0), sentence)
        if fname == "cv.html":
            for tag, src, claim in cv_claims(markup):
                if src is None:
                    add(fname, "no data-src", claim[:60])
                elif tag == "li" and scope is not None:
                    reason = review_bullet(src, claim, scope)
                    if reason:
                        review.append((src, reason, claim))
    return out, review


def render_check(app_name: str, findings: list[tuple[str, str, str, str]], today: dt.date,
                 review: list[tuple[str, str, str]]) -> str:
    """Render check.md with automated findings and a separate advisory review."""
    parts = [f"""---
updated: {today.isoformat()}
tags: [job-hunt]
---
# Fact check: {app_name}

> Generated by `jobhunt.py check`. The automated check flags selected numbers, names, credentials and missing CV source attributes. Review each claim in context.
"""]
    clean = lambda s: str(s).replace("|", "/")  # noqa: E731
    if not findings:
        parts.append("No automated findings for numbers, names, credentials or missing CV source attributes. "
                     "Still read each claim against its source.\n")
    else:
        lines = ["| File | Kind | Token | Sentence |", "|---|---|---|---|"]
        lines += [f"| {clean(f)} | {clean(k)} | {clean(t)} | {clean(s)[:160]} |" for f, k, t, s in findings]
        parts.append("\n".join(lines) + "\n")
    if review:
        lines = ["## Review by hand", "", "These rows do not count as automated findings.", "",
                 "| Citation | Reason | CV bullet |", "|---|---|---|"]
        lines += [f"| {clean(src)} | {clean(reason)} | {clean(claim)} |" for src, reason, claim in review]
        parts.append("\n".join(lines) + "\n")
    return "\n".join(parts)


def check(apps: list[Path], hunt: Path, profile: list[str], today: dt.date) -> dict[str, int]:
    """Write check.md for each drafted application; {folder name: findings}. Folders without drafts are skipped."""
    backing, master = load_backing(hunt, profile)
    scope = master_scope(master) if master is not None else None
    out = {}
    for app in apps:
        if not ((app / "cv.html").exists() or (app / "cover-letter.html").exists()):
            continue
        name = app.resolve().name
        findings, review = check_app(app, backing, scope)
        (app / "check.md").write_text(render_check(name, findings, today, review), encoding="utf-8")
        out[name] = len(findings)
    return out


# ---------- demand ----------
# What recent listings ask for: the skills of the agent's scored answers, counted once per listing.
# Which master-CV bullets the tailored CVs actually use: the data-src provenance of applications/*/cv.html.

def norm_skill(s: str) -> str:
    """'Node.js', 'node js' → 'nodejs'; 'C#' and 'C++' keep their suffix; 'Ci-CD' → 'cicd'."""
    return re.sub(r"[\s.\-]+", "", s.lower())


SKILL_MET = ("no", "partial", "yes")     # rank order, best last


def skill_demand(records: dict, today: dt.date, days: int) -> tuple[list[dict], int]:
    """Skills asked for in the last `days` days of scored listings, once per listing: a skill is met as well as
    its best requirement (yes > partial > no) and is a must when any of its requirements is one."""
    by_key: dict[str, dict] = {}
    listings = 0
    for rec in records.values():
        a = rec["answer"]
        if (today - rec["first"]).days > days or a["hard_no"]:
            continue
        listings += 1
        grouped: dict[str, list[dict]] = {}
        for r in a["requirements"]:
            key = norm_skill(r["skill"])
            if key:
                grouped.setdefault(key, []).append(r)
        for key, group in grouped.items():
            row = by_key.setdefault(key, {"spellings": {}, "listings": 0, "must": 0, "met": 0,
                                          "partial": 0, "missing": 0})
            for r in group:
                row["spellings"][r["skill"]] = row["spellings"].get(r["skill"], 0) + 1
            row["listings"] += 1
            row["must"] += any(r["must"] for r in group)
            best = max((r["met"] for r in group), key=SKILL_MET.index)
            row[{"yes": "met", "partial": "partial", "no": "missing"}[best]] += 1
    rows = []
    for row in by_key.values():
        spellings = row.pop("spellings")
        rows.append({"skill": max(spellings, key=lambda s: spellings[s]), **row})
    rows.sort(key=lambda r: (-((r["missing"] + r["partial"]) * r["listings"]), -r["listings"], r["skill"]))
    return rows, listings


def data_srcs(markup: str) -> list[str]:
    """Every data-src value in document order, unescaped and whitespace-collapsed."""
    return [re.sub(r"\s+", " ", html.unescape(v)).strip() for v in re.findall(r'data-src="([^"]*)"', markup)]


BULLET_MATCH = 0.5


def src_words(s: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", s.lower()))


def match_bullet(value: str, master_values: list[str], master_words: list[set[str]]) -> str | None:
    """The master bullet a tailored data-src comes from: itself when equal, else the closest by word overlap
    (tailored CVs cite the profile in their own words), or None; ties go to the first in master order."""
    if value in master_values:
        return value
    words = src_words(value)
    best, best_score = None, 0.0
    for master_value, master_set in zip(master_values, master_words):
        union = words | master_set
        score = len(words & master_set) / len(union) if union else 0.0
        if score > best_score:
            best, best_score = master_value, score
    return best if best_score >= BULLET_MATCH else None


def bullet_usage(apps: Path, master: Path) -> dict:
    """How often each cv-master.html bullet appears in tailored CVs: used, in sent ones, last used and stale
    (none of the newest 10 uses it); plus tailored values that match no master bullet."""
    master_values = list(dict.fromkeys(data_srcs(master.read_text(encoding="utf-8"))))
    master_words = [src_words(v) for v in master_values]
    cvs = sorted(apps.glob("*/cv.html"))
    used: dict[str, list[str]] = {v: [] for v in master_values}
    extra: dict[str, int] = {}
    sent_dirs: set[str] = set()
    for cv in cvs:
        note = cv.parent / "job.md"
        if note.exists() and read_frontmatter(note).get("status") in SENT_PLUS:
            sent_dirs.add(cv.parent.name)
        seen: set[str] = set()
        for value in data_srcs(cv.read_text(encoding="utf-8")):
            match = match_bullet(value, master_values, master_words)
            if match is None:
                extra[value] = extra.get(value, 0) + 1
            elif match not in seen:
                seen.add(match)
                used[match].append(cv.parent.name)
    newest = {cv.parent.name for cv in cvs[-10:]}
    bullets = [{"value": value, "used": len(dirs), "sent": sum(1 for d in dirs if d in sent_dirs),
                "last": max((d[:10] for d in dirs), default=""),
                "stale": len(cvs) >= 10 and not (set(dirs) & newest)} for value, dirs in used.items()]
    return {"cvs": len(cvs), "sent_cvs": len(sent_dirs), "bullets": bullets, "extra": extra}


def render_demand(skills: list[dict], listings: int, days: int, usage: dict, today: dt.date) -> str:
    """demand.md: skills asked for in the window and how often each master-CV bullet is used."""
    clean = lambda s: str(s).replace("|", "/")  # noqa: E731
    parts = [f"""---
type: career
updated: {today.isoformat()}
tags:
  - career
  - job-hunt
---
# Market demand

> Generated by `jobhunt.py demand` (weekly run): don't edit. Skills come from the agent's scored answers; bullets from the data-src of tailored CVs.
"""]
    lines = [f"## Asked for (last {days} days, {listings} listings)", "",
             "| Skill | Listings | Must-have | Met | Partly | Missing |", "|---|---|---|---|---|---|"]
    for r in skills[:40]:
        lines.append(f"| {clean(r['skill'])} | {r['listings']} | {r['must']} | {r['met']} | {r['partial']} | "
                     f"{r['missing']} |")
    if not skills:
        lines.append("No scored listings in this window.")
    parts.append("\n".join(lines) + "\n")
    lines = [f"## CV bullet usage ({usage['cvs']} tailored CVs, {usage['sent_cvs']} sent)", "",
             "| Bullet (data-src) | Used | In sent | Last used | |", "|---|---|---|---|---|"]
    for b in usage["bullets"]:
        lines.append(f"| {clean(b['value'])} | {b['used']} | {b['sent']} | {b['last']} | "
                     f"{'unused in the last 10' if b['stale'] else ''} |")
    parts.append("\n".join(lines) + "\n")
    extra = {value: n for value, n in usage["extra"].items() if n >= 2}
    if extra:
        lines = ["### Written often, not in cv-master.html (candidates to add)", ""]
        lines += [f"- {clean(value)} ({n} CVs)" for value, n in sorted(extra.items(), key=lambda kv: -kv[1])[:15]]
        parts.append("\n".join(lines) + "\n")
    return "\n".join(parts)


# ---------- warm intros ----------
# Words that say nothing about which company it is: "Siemens Software" is still Siemens, "Epic Games" is not Epic Systems.
GENERIC_WORDS = frozenset("""the a an and of for co com io inc llc ltd gmbh ag sa sas bv nv plc oy ab as
    group holding holdings international global worldwide enterprises ventures partners consulting foundation
    technologies technology tech software systems solutions services labs lab digital""".split())


def company_words(name: str) -> set[str]:
    """Distinctive lowercase words of a company name (legal forms, generic words and single letters dropped:
    'Adyen N.V.' is {'adyen'})."""
    s = LEGAL_FORMS.sub("", re.sub(r"^\s*ооо\s+", "", name.strip(), flags=re.I)).lower()
    return {w for w in re.findall(r"[a-z0-9а-яё]+", s) if len(w) > 1 and w not in GENERIC_WORDS}


def match_company(a: str, b: str) -> str | None:
    """'exact' (same normalised name), 'strong' (same distinctive words), 'weak' (some shared) or None.
    No substring matching: 'Loop' never matches 'Loopio'."""
    if norm_company(a) and norm_company(a) == norm_company(b):
        return "exact"
    wa, wb = company_words(a), company_words(b)
    shared = wa & wb
    if not shared:
        return None
    return "strong" if wa == wb and any(len(w) >= 3 for w in shared) else "weak"


def read_connections(path: Path) -> list[dict]:
    """People in a LinkedIn Connections.csv export: name, company, position, url. The export opens with a
    free-text Notes preamble, so the header row is found by content. The email column is never read."""
    rows = list(csv.reader(path.read_text(encoding="utf-8-sig").splitlines()))
    for i, row in enumerate(rows):
        cells = [c.strip().lower() for c in row]
        if "first name" in cells and "company" in cells:
            col = {name: cells.index(name) for name in ("first name", "last name", "url", "company", "position")
                   if name in cells}
            break
    else:
        raise ValueError(f"{path}: no header row with 'First Name' and 'Company'")
    cell = lambda r, k: r[col[k]].strip() if k in col and col[k] < len(r) else ""  # noqa: E731
    out = []
    for r in rows[i + 1:]:
        if cell(r, "company"):
            out.append({"name": f"{cell(r, 'first name')} {cell(r, 'last name')}".strip(),
                        "company": cell(r, "company"), "position": cell(r, "position"), "url": cell(r, "url")})
    return out


CLOSED_STATUSES = ("rejected", "withdrawn", "skipped")


def intro_targets(apps: Path, sources: dict, backlog_rows: list[dict]) -> dict[str, tuple[str, str]]:
    """Companies worth a warm intro, keyed by norm_company: (display name, where it is in the hunt).
    Open applications first, then backlog listings, then the ATS orgs in sources.toml; the first of any names
    that match strongly ('Wikimedia Foundation', the org 'wikimedia') wins."""
    targets: dict[str, tuple[str, str]] = {}

    def add(name: str, where: str) -> None:
        key = norm_company(name)
        if key and not any(match_company(name, n) in ("exact", "strong") for n, _ in targets.values()):
            targets[key] = (name, where)

    for note in sorted(apps.glob("*/job.md")):
        fm = read_frontmatter(note)
        if fm.get("company") and fm.get("status") not in CLOSED_STATUSES:
            add(fm["company"], f"application: {fm.get('status') or 'unknown'}")
    for r in backlog_rows:
        add(r["company"], f"backlog: {r['bucket']}")
    for ats, orgs in sorted(sources.get("ats", {}).items()):
        for org in orgs:
            add(org, f"watchlist: {ats}")
    return targets


def join_intros(people: list[dict], targets: dict[str, tuple[str, str]], weak: bool = False) -> list[dict]:
    """One row per (person, target company) match: exact and strong always, weak only when asked."""
    out = []
    for name, where in targets.values():
        for p in people:
            tier = match_company(p["company"], name)
            if tier and (tier != "weak" or weak):
                out.append({"company": name, "where": where, "tier": tier, "name": p["name"],
                            "position": p["position"], "url": p["url"], "company_seen": p["company"]})
    out.sort(key=lambda r: (r["where"].split(":")[0] != "application", r["company"].lower(), r["tier"], r["name"]))
    return out


def people_search_url(company: str) -> str:
    """LinkedIn people search for 2nd-degree contacts at a company. Built, never fetched: the user opens it."""
    return ("https://www.linkedin.com/search/results/people/?keywords="
            f"{urllib.parse.quote(company)}&network=%5B%22S%22%5D")


def render_intros(rows: list[dict], targets: dict[str, tuple[str, str]], people: int, today: dt.date) -> str:
    """market/intros.md: who you know at each target company, then a 2nd-degree search link for the
    applications and backlog companies where you know nobody."""
    known = {norm_company(r["company"]) for r in rows}
    lines = ["---", f"updated: {today.isoformat()}", "tags: [job-hunt]", "---", "# Warm intros", "",
             "> Generated by `jobhunt.py intros` from your LinkedIn connections export: don't edit. "
             "A match is a name match: check the person really works there before asking.", "",
             f"**{len(rows)} contacts at {len(known)} of {len(targets)} target companies** (from {people} connections)", ""]
    company = None
    for r in rows:
        if r["company"] != company:
            company = r["company"]
            lines += ["", f"## {company} · {r['where']}", f"- [2nd-degree search]({people_search_url(company)})"]
        who = f"{r['name']}, {r['position']}" if r["position"] else r["name"]
        lines.append(f"- {who} · works at \"{r['company_seen']}\" ({r['tier']}) · [profile]({r['url']})")
    rest = [(n, w) for k, (n, w) in targets.items() if k not in known and not w.startswith("watchlist")]
    if rest:
        lines += ["", "## No first-degree contact"]
        lines += [f"- {n} · {w} · [2nd-degree search]({people_search_url(n)})" for n, w in sorted(rest, key=lambda t: t[0].lower())]
    return "\n".join(lines) + "\n"


# ---------- liveness ----------
# Closure sentences only. Guards keep live copy out: "no longer open to relocation", "accepting applications from agencies",
# "closed-loop control".
CLOSED_TEXT = re.compile(
    r"no longer (?:accepting applications|available|open)\b(?! (?:to|from|via|by)\b)"
    r"|(?:job|position|role|posting|vacancy|opening) (?:is|has been) (?:now )?(?:closed|filled|expired)\b(?!-)"
    r"|(?:job|position|role|posting|vacancy) (?:has )?expired\b"
    r"|вакансия (?:закрыта|в архиве)", re.I)
HH_ARCHIVED = re.compile(r'"status":\{"archived":(true|false)')


def liveness(jid: str, url: str, get: Get) -> tuple[str, str]:
    """('open' | 'closed' | 'unknown', reason) for one listing. ATS listings ask the ATS API; others read the page."""
    source, _, native = jid.partition(":")
    org, _, job = native.partition(":")
    q = lambda s: urllib.parse.quote(s, safe="")  # noqa: E731
    try:
        if source in ("greenhouse", "lever") and job:
            api = (f"https://boards-api.greenhouse.io/v1/boards/{q(org)}/jobs/{q(job)}" if source == "greenhouse"
                   else f"https://api.lever.co/v0/postings/{q(org)}/{q(job)}")
            get(api)
            return "open", f"{source} API lists it"
        if source in ("ashby", "workable") and job:
            board, key = (("https://api.ashbyhq.com/posting-api/job-board/", "id") if source == "ashby"
                          else ("https://apply.workable.com/api/v1/widget/accounts/", "shortcode"))
            ids = {r.get(key) for r in get_json(get, board + q(org)).get("jobs", [])}
            if not ids:   # an empty board is more likely an outage or a moved board than every job closing at once
                return "unknown", f"the {source} board lists no jobs"
            return ("open", f"on the {source} board") if job in ids else ("closed", f"gone from the {source} board")
        markup = get(url).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            return "closed", f"HTTP {e.code}"
        return "unknown", f"HTTP {e.code}"
    except Exception as e:  # noqa: BLE001 — network trouble is never evidence of a closed listing
        return "unknown", f"{type(e).__name__}: {e}"
    # hh-family pages embed the vacancy's state, and a UI string bundle that contains "вакансия закрыта" on every page.
    if m := HH_ARCHIVED.search(html.unescape(markup)):
        return ("closed", "page state: archived") if m[1] == "true" else ("open", "page state: not archived")
    if m := CLOSED_TEXT.search(text(markup, None)):
        return "closed", f'page says "{m[0]}"'
    return "unknown", "page answered, no closure text"


# ---------- visa sponsors ----------
IND_REGISTER_URL = ("https://ind.nl/en/public-register-recognised-sponsors/"
                    "public-register-regular-labour-and-highly-skilled-migrants")
REGISTER_MAX_AGE_DAYS = 31   # IND updates it monthly


def parse_ind_register(markup: str) -> tuple[list[tuple[str, str]], str]:
    """(organisation, KvK number) rows of the IND register page, and its 'last updated' date as written."""
    rows = [(html.unescape(n).strip(), k.strip())
            for n, k in re.findall(r'<th scope="row">([^<]*)</th>\s*<td>([^<]*)</td>', markup)]
    m = re.search(r"last updated on (\d{1,2} \w+ \d{4})", markup)
    return rows, m[1] if m else "unknown date"


def load_ind_register(state: Path, today: dt.date, get: Get) -> tuple[list[tuple[str, str]], str]:
    """The register from <state>/sponsor/nl-ind.tsv, re-fetched when missing or older than REGISTER_MAX_AGE_DAYS."""
    cache = state / "sponsor" / "nl-ind.tsv"
    if cache.exists():
        head, *lines = cache.read_text(encoding="utf-8").splitlines()
        fetched, updated = head.removeprefix("# ").split("\t")
        if (today - dt.date.fromisoformat(fetched)).days <= REGISTER_MAX_AGE_DAYS:
            return [tuple(line.split("\t")) for line in lines], updated
    rows, updated = parse_ind_register(get(IND_REGISTER_URL).decode("utf-8", "replace"))
    if not rows:
        raise ValueError(f"no rows parsed from {IND_REGISTER_URL}: the page layout changed")
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(f"# {today.isoformat()}\t{updated}\n" + "".join(f"{n}\t{k}\n" for n, k in rows), encoding="utf-8")
    return rows, updated


def sponsor_verdict(company: str, register: list[tuple[str, str]]) -> tuple[str, list[str]]:
    """('listed', exact/strong matches) | ('check', up to 5 weak matches) | ('not found', []).
    Not found is never 'does not sponsor': brands, subsidiaries and new licences miss."""
    tiers: dict[str, list[str]] = {"exact": [], "strong": [], "weak": []}
    for name, kvk in register:
        if tier := match_company(name, company):
            tiers[tier].append(f"{name} (KvK {kvk})")
    if tiers["exact"] or tiers["strong"]:
        return "listed", tiers["exact"] + tiers["strong"]
    if tiers["weak"]:
        return "check", tiers["weak"][:5]
    return "not found", []


# ---------- dashboard ----------
# Source of truth: frontmatter of applications/*/job.md (status, applied, reached, next_action_date…).
# Pipeline.base gives the live views; this writes the infographic panels Bases can't draw.

STAGES = ("screen", "interview", "offer")          # progress after sending, in order
SENT_PLUS = {"sent", "rejected", "ghosted", "withdrawn", *STAGES}
OPEN = {"sent", *STAGES}
STATUSES = ("drafted", "sent", *STAGES, "rejected", "ghosted", "withdrawn", "skipped")
OUTCOME_NODE = {"rejected": "Rejected", "ghosted": "Ghosted", "withdrawn": "Withdrawn"}


def read_frontmatter(path: Path) -> dict[str, str]:
    """Top-level scalar keys of a note's YAML frontmatter (list items and nested keys are skipped)."""
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != "---":
        return {}
    out = {}
    for line in lines[1:]:
        if line == "---":
            break
        m = re.match(r"([A-Za-z_][\w-]*):\s*(.*)$", line)
        if m:
            out[m[1]] = m[2].strip().strip("\"'")
    return out


def _stamp_applied(path: Path, day: str) -> None:
    text = path.read_text(encoding="utf-8")
    end = text.index("\n---", 3)
    path.write_text(f"{text[:end]}\napplied: {day}{text[end:]}", encoding="utf-8")


def load_apps(apps: Path) -> tuple[list[dict], list[Path]]:
    """Read every application's frontmatter. A sent+ application with no `applied` key gets it stamped
    from the note's mtime (the kanban drag that moved it). `applied: unknown` is left alone."""
    rows, stamped = [], []
    for note in sorted(apps.glob("*/job.md")):
        fm = read_frontmatter(note)
        if fm.get("status") in SENT_PLUS and "applied" not in fm:
            day = dt.date.fromtimestamp(note.stat().st_mtime).isoformat()
            _stamp_applied(note, day)
            fm["applied"] = day
            stamped.append(note)
        rows.append({**fm, "dir": note.parent.name})
    return rows, stamped


def _date(value) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _rank(row: dict) -> int:
    """Furthest stage reached: 0 none, 1 screen, 2 interview, 3 offer (from `reached` or the status)."""
    return max((STAGES.index(v) + 1 for v in (row.get("reached"), row.get("status")) if v in STAGES), default=0)


def metrics(rows: list[dict], today: dt.date, deadline: dt.date) -> dict:
    sent = [r for r in rows if r.get("status") in SENT_PLUS]
    due = lambda r: (d := _date(r.get("next_action_date"))) is not None and d <= today
    return {
        "sent": len(sent),
        "skipped": sum(r.get("status") == "skipped" for r in rows),
        "in_review": sum(r.get("status") == "drafted" for r in rows),
        "screen_plus": sum(_rank(r) >= 1 for r in sent),
        "interview_plus": sum(_rank(r) >= 2 for r in sent),
        "offers": sum(_rank(r) >= 3 for r in sent),
        "replied": sum(_rank(r) >= 1 or r.get("status") == "rejected" for r in sent),
        "active": sum(r.get("status") in OPEN for r in rows),
        "days_left": (deadline - today).days,
        "followups": [r for r in rows if r.get("status") in OPEN and due(r)],
        "stale_drafts": [r for r in rows if r.get("status") == "drafted"
                         and (d := _date(r["dir"])) and (today - d).days > 2],
        "ghost_candidates": [r for r in rows if r.get("status") == "sent"
                             and (d := _date(r.get("applied"))) and (today - d).days >= 21],
    }


def by_date(rows: list[dict], start: dt.date, today: dt.date, per_week: int):
    """Daily sent counts from `start` to `today`, their running total, and the target-pace total."""
    span = [start + dt.timedelta(n) for n in range((today - start).days + 1)]
    sent_days = [_date(r.get("applied")) for r in rows if r.get("status") in SENT_PLUS]
    daily = [sent_days.count(d) for d in span]
    cumulative = [sum(daily[: i + 1]) for i in range(len(daily))]
    pace = [round(per_week / 7 * (i + 1), 1) for i in range(len(span))]
    return [d.strftime("%m-%d") for d in span], daily, cumulative, pace


def sankey(rows: list[dict]) -> list[tuple[str, str, int]]:
    """Flows Applications → Sent → furthest stage → outcome, aggregated per edge."""
    counts: dict[tuple[str, str], int] = {}
    for r in rows:
        status = r.get("status")
        if status in SENT_PLUS:
            path = ["Applications", "Sent"] + [s.title() for s in STAGES[: _rank(r)]]
            leaf = OUTCOME_NODE.get(status) or ("Awaiting reply" if status == "sent"
                                                else None if status == "offer" else "In process")
        else:
            path, leaf = ["Applications"], {"skipped": "Skipped", "drafted": "In review"}.get(status, "Other")
        if leaf:
            path.append(leaf)
        for edge in zip(path, path[1:]):
            counts[edge] = counts.get(edge, 0) + 1
    return [(s, t, n) for (s, t), n in counts.items()]


def _pct(part: int, whole: int) -> str:
    return f"{part} ({round(100 * part / whole)}%)" if whole else str(part)


def _link(r: dict) -> str:
    return f"[{r.get('company', r['dir'])}](applications/{r['dir']}/job.md)"


def render_dashboard(rows: list[dict], today: dt.date, goal: dict) -> str:
    start, deadline, per_week = goal["start"], goal["deadline"], goal["per_week"]
    m = metrics(rows, today, deadline)
    days, daily, cumulative, pace = by_date(rows, start, today, per_week)
    before = sum(1 for r in rows if r.get("status") in SENT_PLUS
                 and ((d := _date(r.get("applied"))) is None or d < start))
    top = max(cumulative + pace + daily + [1])
    q = lambda xs: "[" + ", ".join(f'"{x}"' for x in xs) + "]"
    nums = lambda xs: "[" + ", ".join(str(x) for x in xs) + "]"
    flows = "\n".join(f"{s},{t},{n}" for s, t, n in sankey(rows))
    todo = [f"- {_link(r)}: {r.get('next_action', 'follow up')} (due {r['next_action_date']})"
            for r in m["followups"]]
    todo += [f"- {_link(r)}: silent since {r['applied']} → mark `ghosted` or follow up" for r in m["ghost_candidates"]]
    todo += [f"- {_link(r)}: draft waiting since {r['dir'][:10]} → send or skip" for r in m["stale_drafts"]]
    todo += [f"- {_link(r)}: needs fixing: status `{r.get('status', '')}` is not one of {', '.join(STATUSES)}"
             for r in rows if r.get("status") not in STATUSES]
    return f"""---
type: career
updated: {today.isoformat()}
tags:
  - career
  - job-hunt
---
# Job hunt dashboard

> Generated by `jobhunt.py dashboard` (daily run and `/jobs status`): don't edit, change the application notes instead. As of **{today.isoformat()}**. Live views (Obsidian): [Pipeline](Pipeline.base).

| Sent | Any reply | Screen+ | Interview+ | Offers | Active | In review | Skipped | Days to {deadline.isoformat()} |
|---|---|---|---|---|---|---|---|---|
| **{m['sent']}** | {_pct(m['replied'], m['sent'])} | {_pct(m['screen_plus'], m['sent'])} | {_pct(m['interview_plus'], m['sent'])} | {m['offers']} | {m['active']} | {m['in_review']} | {m['skipped']} | {m['days_left']} |

## Applications sent by date
Bars: sent per day · line 1: cumulative · line 2: target pace ({per_week}/week). Counted from {start.isoformat()}; {before} earlier or undated sends are in the totals above only.

```mermaid
xychart-beta
  title "Sent: {cumulative[-1] if cumulative else 0} vs pace {pace[-1] if pace else 0}"
  x-axis {q(days)}
  y-axis "Applications" 0 --> {int(top) + 1}
  bar {nums(daily)}
  line {nums(cumulative)}
  line {nums(pace)}
```

## Where applications end up
```mermaid
sankey-beta
{flows}
```

## Needs action
{chr(10).join(todo) if todo else "Nothing due."}

## Board
![[Pipeline.base#Kanban]]
"""


def dashboard(apps: Path, out: Path, today: dt.date, goal: dict) -> list[Path]:
    rows, stamped = load_apps(apps)
    out.write_text(render_dashboard(rows, today, goal), encoding="utf-8")
    return stamped


# ---------- rendering ----------

def pending_renders(apps: Path) -> list[Path]:
    out = []
    for html_file in sorted(apps.glob("*/*.html")):
        if html_file.stem not in ("cv", "cover-letter"):
            continue
        pdf = html_file.with_suffix(".pdf")
        if not pdf.exists() or pdf.stat().st_mtime < html_file.stat().st_mtime:
            out.append(html_file)
    return out


def chrome_cmd(src: Path, pdf: Path, profile: Path) -> list[str]:
    # A throwaway profile keeps headless Chrome off the user's running profile (shared one = hang on exit).
    return [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
            "--no-pdf-header-footer", f"--user-data-dir={profile}", f"--print-to-pdf={pdf}",
            src.resolve().as_uri() if src.exists() else f"file://{src}"]


def _run_chrome(cmd: list[str], timeout: int) -> None:
    subprocess.run(cmd, check=True, capture_output=True, timeout=timeout)


def render(apps: Path, runner=_run_chrome) -> tuple[list[Path], list[Path]]:
    """Render pending HTML → PDF. A PDF that was written counts even if Chrome then hangs; one failure
    never stops the rest. Returns (rendered, failed)."""
    import tempfile
    done, failed = [], []
    with tempfile.TemporaryDirectory(prefix="jobhunt-chrome-") as profile:
        for src in pending_renders(apps):
            pdf = src.with_suffix(".pdf")
            started = time.time()
            try:
                runner(chrome_cmd(src, pdf, Path(profile)), 60)
            except (subprocess.TimeoutExpired, subprocess.CalledProcessError, OSError):
                pass
            fresh = pdf.exists() and pdf.stat().st_size > 0 and pdf.stat().st_mtime >= started - 1
            (done if fresh else failed).append(pdf)
    return done, failed


# ---------- page fetch ----------
PAGE_LIMIT = 12000


def fetch_page(url: str, get: Get, limit: int = PAGE_LIMIT) -> str:
    """Plain HTTP(S) GET → stripped plain text. Rejects non-HTTP(S) schemes so local paths cannot be read."""
    clean = url.strip()
    p = urllib.parse.urlsplit(clean)
    if p.scheme not in ("http", "https") or not p.netloc:
        raise ValueError(f"page URL must be http(s): {clean}")
    return text(get(clean).decode("utf-8", "replace"), limit=limit)


# ---------- CLI ----------

AGENT_DEFAULTS = {"claude": "opus", "agy": "gemini-4-neon"}
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")


class ConfigError(Exception):
    pass


def load_config(path: Path) -> dict:
    """Read and validate the config: {hunt_dir: Path, profile: [glob], goal: {start, deadline, per_week},
    linkedin_connections: Path | None, agent: {cli, model, daily_effort, weekly_effort}}.
    Profile globs are relative to hunt_dir."""
    if not path.exists():
        raise ConfigError(f"config {path} not found: run `/jobs setup` or `jobhunt.py init <hunt_dir>`")
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from e
    if not isinstance(raw.get("hunt_dir"), str):
        raise ConfigError(f"{path}: hunt_dir must be a path string")
    profile = raw.get("profile", ["profile/*.md"])
    if not (isinstance(profile, list) and profile and all(isinstance(p, str) for p in profile)):
        raise ConfigError(f"{path}: profile must be a non-empty list of path globs")
    goal = raw.get("goal")
    if not isinstance(goal, dict):
        raise ConfigError(f"{path}: missing [goal] table (start, deadline, per_week)")
    for key, kind in (("start", dt.date), ("deadline", dt.date), ("per_week", int)):
        if not isinstance(goal.get(key), kind) or isinstance(goal.get(key), (dt.datetime, bool)):
            raise ConfigError(f"{path}: goal.{key} must be {'a date like 2026-12-31' if kind is dt.date else 'an integer'}")
    linkedin = raw.get("linkedin_connections")
    if linkedin is not None and not isinstance(linkedin, str):
        raise ConfigError(f"{path}: linkedin_connections must be a path string")
    agent_raw = raw.get("agent", {})
    if not isinstance(agent_raw, dict):
        raise ConfigError(f"{path}: [agent] must be a table (cli, model, daily_effort, weekly_effort)")
    cli = agent_raw.get("cli", "claude")
    if not isinstance(cli, str) or cli not in AGENT_DEFAULTS:
        raise ConfigError(f"{path}: agent.cli must be one of {', '.join(AGENT_DEFAULTS)}")
    model = agent_raw.get("model", "")
    if not isinstance(model, str):
        raise ConfigError(f"{path}: agent.model must be a string")
    efforts = {}
    for key, default in (("daily_effort", "medium"), ("weekly_effort", "high")):
        val = agent_raw.get(key, default)
        if not isinstance(val, str) or val not in EFFORT_LEVELS:
            raise ConfigError(f"{path}: agent.{key} must be one of {', '.join(EFFORT_LEVELS)}")
        efforts[key] = val
    return {"hunt_dir": Path(raw["hunt_dir"]).expanduser(), "profile": profile,
            "goal": {k: goal[k] for k in ("start", "deadline", "per_week")},
            "linkedin_connections": Path(linkedin).expanduser() if linkedin else None,
            "agent": {"cli": cli, "model": model.strip(), **efforts}}


def resolve_agent(c: dict, cli_override: str | None = None) -> tuple[str, str, str, str]:
    """Resolve (cli, model, daily_effort, weekly_effort). Overriding cli resets model to that CLI's default."""
    a = c["agent"]
    cli = (cli_override or "").strip() or a["cli"]
    if cli not in AGENT_DEFAULTS:
        raise ConfigError(f"JOBHUNT_CLI must be one of {', '.join(AGENT_DEFAULTS)} (got {cli!r})")
    model = a["model"] if (cli == a["cli"] and a["model"]) else AGENT_DEFAULTS[cli]
    return cli, model, a["daily_effort"], a["weekly_effort"]


def where(c: dict) -> list[Path]:
    """The hunt dir, then each directory outside it that holds profile files (headless runs must read them)."""
    hunt = c["hunt_dir"]
    dirs = [hunt]
    for pattern in c["profile"]:
        d = Path(os.path.normpath(hunt / pattern)).parent
        if d not in dirs and not d.is_relative_to(hunt):
            dirs.append(d)
    return dirs


def init(hunt: Path, config: Path, today: dt.date, templates: Path = TEMPLATES) -> list[Path]:
    """Copy templates into the hunt dir without overwriting, create the working folders, and write the
    config unless one exists. Returns the files created."""
    created = []
    for src in sorted(p for p in templates.rglob("*") if p.is_file() and p.name != ".DS_Store"):
        dst = hunt / src.relative_to(templates)
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            created.append(dst)
    for d in ("applications", "daily", "market"):
        (hunt / d).mkdir(parents=True, exist_ok=True)
    if not config.exists():
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(f"""# jobhunt config, see SETUP.md. Paths may use ~.
hunt_dir = "{hunt}"
# Profile notes the agent reads for facts (globs, relative to hunt_dir).
profile = ["profile/*.md"]

[goal]
start = {today.isoformat()}        # first day counted on the dashboard chart
deadline = {(today + dt.timedelta(90)).isoformat()}     # "days left" on the dashboard and in weekly reviews
per_week = 10              # target applications sent per week (the pace line)
""", encoding="utf-8")
        created.append(config)
    return created


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, default=CONFIG_FILE, help="default: %(default)s")
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init")
    i.add_argument("hunt_dir", type=Path)
    sub.add_parser("where")
    sub.add_parser("agent")
    pg = sub.add_parser("page")
    pg.add_argument("url")
    pg.add_argument("--limit", type=int, default=PAGE_LIMIT)
    f = sub.add_parser("fetch")
    f.add_argument("--sources", type=Path, help="default: <hunt_dir>/sources.toml")
    f.add_argument("--state", type=Path, default=DEFAULT_STATE)
    f.add_argument("--date", type=dt.date.fromisoformat, default=dt.date.today())
    r = sub.add_parser("render")
    r.add_argument("--apps", type=Path, help="default: <hunt_dir>/applications")
    d = sub.add_parser("dashboard")
    d.add_argument("--apps", type=Path, help="default: <hunt_dir>/applications")
    d.add_argument("--out", type=Path, help="default: <hunt_dir>/dashboard.md")
    d.add_argument("--date", type=dt.date.fromisoformat, default=dt.date.today())
    s = sub.add_parser("score")
    s.add_argument("--state", type=Path, default=DEFAULT_STATE)
    s.add_argument("--apps", type=Path, help="default: <hunt_dir>/applications")
    s.add_argument("--out", type=Path, help="default: <hunt_dir>/backlog.md")
    s.add_argument("--date", type=dt.date.fromisoformat, default=dt.date.today())
    s.add_argument("--id", help="print one listing's breakdown (for fit.md) instead of the backlog")
    c = sub.add_parser("check")
    c.add_argument("dirs", nargs="*", help="application folders or names under --apps; default: today's drafts")
    c.add_argument("--apps", type=Path, help="default: <hunt_dir>/applications")
    c.add_argument("--date", type=dt.date.fromisoformat, default=dt.date.today())
    m = sub.add_parser("demand")
    m.add_argument("--state", type=Path, default=DEFAULT_STATE)
    m.add_argument("--apps", type=Path, help="default: <hunt_dir>/applications")
    m.add_argument("--out", type=Path, help="default: <hunt_dir>/market/demand.md")
    m.add_argument("--days", type=int, default=90)
    m.add_argument("--date", type=dt.date.fromisoformat, default=dt.date.today())
    n = sub.add_parser("intros")
    n.add_argument("--csv", type=Path, help="LinkedIn Connections.csv export; default: config linkedin_connections")
    n.add_argument("--state", type=Path, default=DEFAULT_STATE)
    n.add_argument("--apps", type=Path, help="default: <hunt_dir>/applications")
    n.add_argument("--out", type=Path, help="default: <hunt_dir>/market/intros.md")
    n.add_argument("--weak", action="store_true")
    n.add_argument("--date", type=dt.date.fromisoformat, default=dt.date.today())
    l = sub.add_parser("live")
    l.add_argument("items", nargs="+")
    l.add_argument("--state", type=Path, default=DEFAULT_STATE)
    l.add_argument("--dismiss", action="store_true")
    l.add_argument("--date", type=dt.date.fromisoformat, default=dt.date.today())
    sp = sub.add_parser("sponsor")
    sp.add_argument("companies", nargs="+")
    sp.add_argument("--state", type=Path, default=DEFAULT_STATE)
    sp.add_argument("--date", type=dt.date.fromisoformat, default=dt.date.today())
    a = ap.parse_args(argv)

    if a.cmd == "init":
        hunt = a.hunt_dir.expanduser().resolve()
        for path in init(hunt, a.config, dt.date.today()):
            print(f"created {path}")
        print(f"hunt dir: {hunt}\nconfig:   {a.config}")
        return 0

    if a.cmd == "page":
        try:
            print(fetch_page(a.url, http_get, limit=a.limit))
        except Exception as e:  # noqa: BLE001
            print(f"jobhunt: {redact(f'{type(e).__name__}: {e}')}", file=sys.stderr)
            return 1
        return 0

    try:
        c = load_config(a.config)
    except ConfigError as e:
        print(f"jobhunt: {e}", file=sys.stderr)
        return 2
    hunt = c["hunt_dir"]

    if a.cmd == "where":
        print("\n".join(str(p) for p in where(c)))
        return 0

    if a.cmd == "agent":
        try:
            print("\n".join(resolve_agent(c, os.environ.get("JOBHUNT_CLI"))))
        except ConfigError as e:
            print(f"jobhunt: {e}", file=sys.stderr)
            return 2
        return 0

    if a.cmd == "dashboard":
        out = a.out or hunt / "dashboard.md"
        for note in dashboard(a.apps or hunt / "applications", out, a.date, c["goal"]):
            print(f"stamped applied date from mtime: {note}")
        print(f"wrote {out}")
        return 0

    if a.cmd == "fetch":
        cfg = tomllib.loads((a.sources or hunt / "sources.toml").read_text(encoding="utf-8"))
        s = run(cfg, a.state, a.date, http_get, recent=recent_companies(hunt / "applications", a.date))
        for name, st in s["sources"].items():
            extra = f" ERROR {st['error']}" if st["error"] else f" rejected={st['rejected']}"
            print(f"{name:14} fetched={st['fetched']:4} new={st['kept']:3}{extra}")
        print(f"NEW {s['new']} → {a.state / 'new' / (a.date.isoformat() + '.jsonl')}")
        return 0

    if a.cmd == "score":
        records, problems = load_scored(a.state)
        for problem in problems:
            print(problem, file=sys.stderr)
        if a.id:
            if a.id not in records:
                print(f"no scored answer for id {a.id}", file=sys.stderr)
                return 1
            s = score_answer(records[a.id]["answer"])
            print(f"score {s['score']} · {s['bucket']} · {s['coverage']}")
            print("\n".join(s["lines"]))
            return 0
        rows, counts = backlog(records, a.apps or hunt / "applications", a.date)
        out = a.out or hunt / "backlog.md"
        out.write_text(render_backlog(rows, counts, a.date), encoding="utf-8")
        clean = lambda v: re.sub(r"[\t\n\r]+", " ", str(v or ""))  # noqa: E731
        cols = ("bucket", "score", "coverage", "cap_reason", "company", "title", "first", "id")
        print("\t".join(("bucket", "score", "coverage", "cap", "company", "title", "first_seen", "id")))
        for r in rows:
            print("\t".join(clean(r[k]) for k in cols))
        print(f"wrote {out}", file=sys.stderr)
        return 1 if any(Path(p.split(":")[0]).stem == a.date.isoformat() for p in problems) else 0

    if a.cmd == "intros":
        csv_path = a.csv or c["linkedin_connections"]
        if not csv_path:
            print("jobhunt: no LinkedIn export: set linkedin_connections in the config or pass --csv", file=sys.stderr)
            return 1
        if not csv_path.is_file():
            print(f"jobhunt: LinkedIn export not found: {csv_path} "
                  "(re-export Connections.csv: SETUP.md → LinkedIn connections)", file=sys.stderr)
            return 1
        people = read_connections(csv_path)
        records, _ = load_scored(a.state)
        apps = a.apps or hunt / "applications"
        rows_b, _ = backlog(records, apps, a.date)
        sources_file = hunt / "sources.toml"
        sources = tomllib.loads(sources_file.read_text(encoding="utf-8")) if sources_file.exists() else {}
        targets = intro_targets(apps, sources, rows_b)
        rows = join_intros(people, targets, a.weak)
        out = a.out or hunt / "market" / "intros.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_intros(rows, targets, len(people), a.date), encoding="utf-8")
        for r in rows:
            print("\t".join((r["company"], r["where"], r["tier"], r["name"], r["position"], r["url"])))
        print(f"INTROS {len(rows)} contacts at {len({norm_company(r['company']) for r in rows})} companies → {out}")
        return 0

    if a.cmd == "live":
        records, _ = load_scored(a.state)
        counts = {"open": 0, "closed": 0, "unknown": 0}
        dismissals = []
        for item in a.items:
            if item in records:
                jid, url = item, records[item]["answer"]["url"]
            elif item.startswith(("http://", "https://")):
                jid, url = "url:" + item.split("?")[0].rstrip("/"), item
            else:
                print(f"unknown\tnot a scored id or URL\t{item}")
                counts["unknown"] += 1
                continue
            status, reason = liveness(jid, url, http_get)
            counts[status] += 1
            print(f"{status}\t{reason}\t{jid}")
            if status == "closed" and a.dismiss and jid in records:
                dismissals.append({"id": jid, "dismissed": a.date.isoformat(), "reason": f"closed: {reason}"})
        if dismissals:
            path = a.state / "scored" / f"{a.date.isoformat()}.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.writelines(json.dumps(d, ensure_ascii=False) + "\n" for d in dismissals)
        print(f"LIVE {counts['open']} open · {counts['closed']} closed · {counts['unknown']} unknown"
              + (f" · {len(dismissals)} dismissed" if dismissals else ""))
        return 0

    if a.cmd == "sponsor":
        register, updated = load_ind_register(a.state, a.date, http_get)
        for company in a.companies:
            verdict, matches = sponsor_verdict(company, register)
            note = "; ".join(matches) if matches else "unconfirmed: it may hire under another legal name"
            print(f"{company}\t{verdict}\t{note}")
        print(f"SPONSOR IND register updated {updated}, {len(register)} sponsors")
        return 0

    if a.cmd == "check":
        apps = a.apps or hunt / "applications"
        if a.dirs:
            dirs = [Path(d) if Path(d).is_dir() else apps / d for d in a.dirs]
        else:
            dirs = [p for p in sorted(apps.iterdir()) if p.is_dir() and p.name.startswith(a.date.isoformat() + "-")]
        results = check(dirs, hunt, c["profile"], a.date)
        for name, n in results.items():
            print(f"{name}: {'clean' if not n else f'{n} to check'}")
        total = sum(results.values())
        print(f"CHECK {total} to check in {len(results)} folders")
        return 1 if total else 0

    if a.cmd == "demand":
        records, problems = load_scored(a.state)
        for problem in problems:
            print(problem, file=sys.stderr)
        skills, listings = skill_demand(records, a.date, a.days)
        usage = bullet_usage(a.apps or hunt / "applications", hunt / "cv-master.html")
        out = a.out or hunt / "market" / "demand.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_demand(skills, listings, a.days, usage, a.date), encoding="utf-8")
        print(f"wrote {out}")
        return 0

    if not Path(CHROME).exists():
        print(f"jobhunt: Google Chrome not found at {CHROME}; install it to render PDFs", file=sys.stderr)
        return 1
    done, failed = render(a.apps or hunt / "applications")
    for pdf in done:
        print(f"rendered {pdf}")
    for pdf in failed:
        print(f"FAILED {pdf}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
