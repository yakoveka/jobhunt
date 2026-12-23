#!/usr/bin/env python3
# Tests for jobhunt.py. Run: python3 -B -m unittest discover -s ~/.claude/skills/jobs
import datetime as dt
import contextlib
import io
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import urllib.error
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import jobhunt as jh  # noqa: E402

TODAY = dt.date(2026, 11, 1)

CFG = {
    "max_age_days": 14,
    "max_age_days_ats": 45,
    "salary_floor_usd_year": 36000,
    "filters": {
        "title_role": r"engineer|developer|cto|devops|sre|architect|разработчик|тимлид",
        "title_exclude": r"junior|intern|designer|sales|account exec|ios|android",
        "stack": r"php|drupal|wordpress|symfony|node|typescript|nestjs|postgres|backend|devops|platform",
        "location_exclude": r"\bus only\b|united states only|u\.s\. based",
        "location_allow": r"remote|anywhere|worldwide|europe|emea|netherlands|amsterdam",
        "text_allow": r"relocat|visa sponsor",
    },
    "boards": {
        "remoteok": True,
        "himalayas_queries": ["php"],
        "wwr_categories": ["remote-back-end-programming-jobs"],
        "remotive_categories": ["software-dev"],
        "workingnomads": True,
        "jobicy_industries": ["dev"],
        "hn": True,
        "habr_queries": ["php"],
    },
    "ats": {"greenhouse": ["acme"], "ashby": ["beta"], "lever": ["gamma"]},
}


def job(**kw):
    base = {
        "id": "x:1", "source": "x", "kind": "board", "title": "Senior Backend Engineer",
        "company": "Acme", "location": "Remote", "url": "https://e.x/1",
        "posted": "2026-10-30", "salary": "", "salary_min_usd": None, "salary_max_usd": None,
        "tags": ["php"], "description": "We use PHP and Postgres.",
    }
    base.update(kw)
    return base


class FakeGet:
    """Maps URL substrings to payloads; records calls."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        for frag, payload in self.routes.items():
            if frag in url:
                if isinstance(payload, Exception):
                    raise payload
                return payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        raise AssertionError(f"unexpected url {url}")


RSS = b"""<?xml version="1.0"?><rss><channel>
<item><title>Dropbox: Backend Product Software Engineer</title><region>Anywhere in the World</region>
<category>Back-End Programming</category><description>&lt;p&gt;We use &lt;b&gt;Node&lt;/b&gt;&lt;/p&gt;</description>
<pubDate>Sat, 31 Oct 2026 07:31:12 +0000</pubDate>
<guid>https://weworkremotely.com/remote-jobs/dropbox-1</guid><link>https://weworkremotely.com/remote-jobs/dropbox-1</link></item>
</channel></rss>"""

HABR = """<?xml version="1.0"?><rss><channel>
<item><title>Требуется «Senior PHP-разработчик»</title>
<description>Компания «IT_One» ищет специалиста. Можно удалённо. Требуемые навыки: #PHP, #Symfony.</description>
<author>IT_One</author><pubDate>Sat, 31 Oct 2026 07:28:03 +0300</pubDate>
<link>https://career.habr.com/vacancies/1000168718</link><guid>1000168718</guid></item>
</channel></rss>""".encode()


def hh_page(state: dict) -> bytes:
    """An hh.ru-family page: the JSON state sits HTML-escaped inside a <template>."""
    import html as _html
    return (f'<html><template style="display:none" id="HH-Lux-InitialState">'
            f'{_html.escape(json.dumps(state, ensure_ascii=False))}</template></html>').encode()


def hh_row(vid, name, **kw):
    r = {"vacancyId": vid, "name": name, "company": {"visibleName": "Genesis Group AG", "name": "genesis"},
         "area": {"name": "Тбилиси"}, "compensation": {"noCompensation": {}},
         "workFormats": [{"workFormatsElement": ["REMOTE"]}], "workExperience": "between3And6",
         "publicationTime": {"$": "2026-10-31T17:57:18.110+03:00"},
         "links": {"desktop": f"https://tbilisi.headhunter.ge/vacancy/{vid}"}}
    r.update(kw)
    return r


class TestNormalizers(unittest.TestCase):
    def test_headhunter_reads_embedded_state_and_fetches_details_for_kept_titles(self):
        search = {"vacancySearchResult": {"totalResults": 2, "vacancies": [
            hh_row(1, "Backend Senior PHP Developer", compensation={
                "from": 4000, "currencyCode": "USD", "gross": False, "mode": "MONTH"}),
            hh_row(2, "Junior PHP Developer", workFormats=[{"workFormatsElement": ["ON_SITE", "REMOTE"]}]),
        ]}}
        detail = {"vacancyView": {"vacancyFull": {"vacancy": {"description": "<p>We use <b>Symfony</b></p>"}}}}
        get = FakeGet({"search/vacancy": hh_page(search), "/vacancy/1": hh_page(detail)})
        cfg = {**CFG, "boards": {"headhunter_area": "28", "headhunter_roles": [96]}}
        with unittest.mock.patch.object(jh, "HH_PAUSE_S", 0):
            jobs = jh.src_headhunter(cfg, get)
        a, b = jobs
        self.assertEqual((a["id"], a["kind"]), ("headhunter:1", "hh"))
        self.assertEqual((a["title"], a["company"]), ("Backend Senior PHP Developer", "Genesis Group AG"))
        self.assertEqual(a["location"], "Тбилиси (remote)")
        self.assertEqual(a["url"], "https://tbilisi.headhunter.ge/vacancy/1")
        self.assertEqual(a["posted"], "2026-10-31")
        self.assertEqual(a["salary"], "USD 4000–? /month net")
        self.assertEqual((a["salary_min_usd"], a["salary_max_usd"]), (48000, 48000))
        self.assertEqual(a["description"], "We use Symfony")
        self.assertEqual(b["location"], "Тбилиси (on-site, remote)")
        self.assertEqual(b["description"], "")  # junior title: no detail request
        self.assertNotIn("https://tbilisi.headhunter.ge/vacancy/2", get.calls)
        self.assertIn("area=28", get.calls[0])
        self.assertIn("professional_role=96", get.calls[0])

    def test_headhunter_pages_and_skips_rows_repeated_across_roles(self):
        rows = [hh_row(i, "Junior Dev") for i in range(100)]
        page0 = {"vacancySearchResult": {"totalResults": 101, "vacancies": rows}}
        page1 = {"vacancySearchResult": {"totalResults": 101, "vacancies": [hh_row(100, "Junior Dev")]}}
        get = FakeGet({"page=0": hh_page(page0), "page=1": hh_page(page1)})
        cfg = {**CFG, "boards": {"headhunter_roles": [96, 160]}}
        jobs = jh.src_headhunter(cfg, get)
        self.assertEqual(len(jobs), 101)
        self.assertEqual(len(get.calls), 4)  # 2 pages per role; the second role's rows are all repeats

    def test_headhunter_page_without_state_is_an_error(self):
        get = FakeGet({"search/vacancy": b"<html>captcha</html>"})
        with self.assertRaises(ValueError):
            jh.src_headhunter({**CFG, "boards": {"headhunter_roles": [96]}}, get)

    def test_headhunter_captcha_mid_run_keeps_rows_already_read(self):
        page = {"vacancySearchResult": {"totalResults": 1, "vacancies": [hh_row(1, "Junior Dev")]}}
        get = FakeGet({"professional_role=96": hh_page(page), "professional_role=160": b"<html>captcha</html>"})
        with self.assertRaises(jh.PartialFetch) as cm:
            jh.src_headhunter({**CFG, "boards": {"headhunter_roles": [96, 160, 104]}}, get)
        self.assertEqual([j["id"] for j in cm.exception.jobs], ["headhunter:1"])
        self.assertIn("no embedded state", str(cm.exception))
        self.assertEqual(len(get.calls), 2, "stops at the first page without state")

    def test_getmatch_reads_offers_and_fetches_pages_for_kept_titles(self):
        offer = {"id": 1, "position": "Senior Go/PHP Developer", "company": {"name": "Mayflower"},
                 "url": "/vacancies/1-senior-go-php-developer", "published_at": "2026-11-25T12:30:39.150310",
                 "salary_description": "от 5 500 €/‍мес на руки", "skills_objects": [{"name": "PHP"}, {"name": "Go"}],
                 "location_items": [{"label": "Лимассол (Кипр)", "format": "office"},
                                    {"label": "Лимассол (Кипр)", "format": "relocation_company"}],
                 "offer_description": "<b>Что делать:</b> PHP"}
        junior = {**offer, "id": 2, "position": "Junior Go Developer", "url": "/vacancies/2-junior"}
        page = b'<section class="b-vacancy-stack">PHP</section><section class="b-vacancy-description markdown"><p>Kafka &amp; Go</p></section>'
        get = FakeGet({"api/offers": {"meta": {"total": 2}, "offers": [offer, junior, offer]}, "/vacancies/1-": page})
        with unittest.mock.patch.object(jh, "GETMATCH_PAUSE_S", 0):
            a, b = jh.src_getmatch({**CFG, "boards": {"getmatch_queries": ["l=relocate"]}}, get)
        self.assertEqual((a["id"], a["kind"], a["company"]), ("getmatch:1", "getmatch", "Mayflower"))
        self.assertEqual(a["location"], "Лимассол (Кипр) (office), Лимассол (Кипр) (relocation)")
        self.assertEqual(a["url"], "https://getmatch.ru/vacancies/1-senior-go-php-developer")
        self.assertEqual((a["posted"], a["salary"], a["tags"]), ("2026-11-25", "от 5 500 €/мес на руки", ["PHP", "Go"]))
        self.assertEqual(a["description"], "Kafka & Go")
        self.assertEqual(b["description"], "Что делать: PHP")  # junior title: summary only, no page request
        self.assertEqual(get.calls, ["https://getmatch.ru/api/offers?l=relocate&limit=100&offset=0",
                                     "https://getmatch.ru/vacancies/1-senior-go-php-developer"])

    def test_remoteok_skips_legal_row_and_reads_salary(self):
        get = FakeGet({"remoteok.com": [
            {"legal": "terms"},
            {"id": "11", "date": "2026-10-31T00:00:04+00:00", "company": "Acme", "position": "Senior PHP Developer",
             "tags": ["php"], "location": "Worldwide", "salary_min": 60000, "salary_max": 80000,
             "url": "https://remoteOK.com/remote-jobs/11", "description": "<p>PHP</p>"},
        ]})
        jobs = jh.src_remoteok(CFG, get)
        self.assertEqual(len(jobs), 1)
        j = jobs[0]
        self.assertEqual(j["id"], "remoteok:11")
        self.assertEqual(j["posted"], "2026-10-31")
        self.assertEqual((j["salary_min_usd"], j["salary_max_usd"]), (60000, 80000))
        self.assertEqual(j["description"], "PHP")

    def test_remoteok_zero_salary_is_unknown(self):
        get = FakeGet({"remoteok.com": [{"legal": "t"}, {"id": "2", "date": "2026-10-31T00:00:00+00:00",
                       "company": "A", "position": "Dev", "salary_min": 0, "salary_max": 0, "url": "u"}]})
        j = jh.src_remoteok(CFG, get)[0]
        self.assertIsNone(j["salary_max_usd"])

    def test_himalayas_epoch_and_currency(self):
        get = FakeGet({"himalayas.app": {"jobs": [
            {"title": "Senior Backend Engineer", "companyName": "Nerdio", "locationRestrictions": ["Germany", "Poland"],
             "minSalary": 90000, "maxSalary": 120000, "currency": "EUR", "categories": ["Backend"],
             "applicationLink": "https://himalayas.app/x?utm_source=api", "guid": "https://himalayas.app/companies/nerdio/jobs/x",
             "pubDate": 1793485525, "excerpt": "Node and Postgres"}]}})
        j = jh.src_himalayas(CFG, get)[0]
        self.assertEqual(j["id"], "himalayas:https://himalayas.app/companies/nerdio/jobs/x")
        self.assertEqual(j["location"], "Germany, Poland")
        self.assertIsNone(j["salary_max_usd"], "non-USD salary must not be compared against the USD floor")
        self.assertIn("EUR", j["salary"])
        self.assertTrue(j["posted"].startswith("2026-"))

    def test_himalayas_empty_restrictions_means_worldwide(self):
        get = FakeGet({"himalayas.app": {"jobs": [{"title": "Dev", "companyName": "A", "locationRestrictions": [],
                                                    "guid": "g", "pubDate": 1793485525}]}})
        self.assertEqual(jh.src_himalayas(CFG, get)[0]["location"], "Worldwide")

    def test_himalayas_country_filter_and_paging(self):
        def row(i):
            return {"title": f"Backend {i}", "companyName": "A", "guid": f"g{i}", "pubDate": 1793485525}
        pages = {"page=1": {"jobs": [row(i) for i in range(20)]}, "page=2": {"jobs": [row(i) for i in range(20, 25)]}}
        get = FakeGet(pages)
        cfg = {**CFG, "boards": {**CFG["boards"], "himalayas_queries": ["php"], "himalayas_country": "GE"}}
        with unittest.mock.patch.object(jh, "HIMALAYAS_PAUSE_S", 0):
            jobs = jh.src_himalayas(cfg, get)
        self.assertEqual(len(jobs), 25)
        self.assertEqual(len(get.calls), 2, "a short page ends the query")
        self.assertTrue(all("country=GE" in u for u in get.calls))

    def test_himalayas_page_cap(self):
        full = {"jobs": [{"title": "B", "companyName": "A", "guid": f"g{i}", "pubDate": 1} for i in range(20)]}
        get = FakeGet({"himalayas.app": full})
        with unittest.mock.patch.object(jh, "HIMALAYAS_PAUSE_S", 0):
            jh.src_himalayas(CFG, get)
        self.assertEqual(len(get.calls), jh.HIMALAYAS_MAX_PAGES)
        self.assertNotIn("country=", get.calls[0], "no country filter unless configured")

    def test_himalayas_waits_and_retries_once_on_429(self):
        calls = []

        def get(url):
            calls.append(url)
            if len(calls) == 1:
                raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)
            return json.dumps({"jobs": [{"title": "B", "companyName": "A", "guid": "g", "pubDate": 1}]}).encode()
        with unittest.mock.patch.object(jh, "HIMALAYAS_PAUSE_S", 0), \
                unittest.mock.patch.object(jh, "HIMALAYAS_429_WAIT_S", 0):
            self.assertEqual(len(jh.src_himalayas(CFG, get)), 1)
        self.assertEqual(len(calls), 2)

    def test_wwr_rss_splits_company_from_title(self):
        get = FakeGet({"weworkremotely.com": RSS})
        j = jh.src_wwr(CFG, get)[0]
        self.assertEqual((j["company"], j["title"]), ("Dropbox", "Backend Product Software Engineer"))
        self.assertEqual(j["location"], "Anywhere in the World")
        self.assertEqual(j["posted"], "2026-10-31")
        self.assertEqual(j["description"], "We use Node")

    def test_habr_strips_prefix_and_uses_author(self):
        get = FakeGet({"career.habr.com": HABR})
        j = jh.src_habr(CFG, get)[0]
        self.assertEqual((j["title"], j["company"]), ("Senior PHP-разработчик", "IT_One"))
        self.assertEqual(j["id"], "habr:1000168718")
        self.assertIn("удалённо", j["location"])

    def test_habr_title_with_city_suffix(self):
        raw = HABR.replace("«Senior PHP-разработчик»".encode(), "«Team Lead PHP» (Москва)".encode())
        j = jh.src_habr(CFG, FakeGet({"career.habr.com": raw}))[0]
        self.assertEqual(j["title"], "Team Lead PHP (Москва)")

    def test_mojibake_is_repaired(self):
        self.assertEqual(jh.mk("x", "board", 1, company="Sothebyâ\u0080\u0099s")["company"], "Sotheby’s")
        self.assertEqual(jh.mk("x", "board", 1, company="Café")["company"], "Café")

    def test_hn_takes_latest_whos_hiring_top_level_comments_only(self):
        get = FakeGet({
            "author_whoishiring": {"hits": [
                {"title": "Ask HN: Who wants to be hired? (October 2026)", "objectID": "9"},
                {"title": "Ask HN: Who is hiring? (October 2026)", "objectID": "100", "created_at": "2026-10-01T15:00:00Z"},
            ]},
            "story_100": {"nbPages": 1, "hits": [
                {"objectID": "1", "parent_id": 100, "created_at": "2026-10-02T10:00:00Z",
                 "comment_text": "Acme | Senior Backend Engineer (PHP) | REMOTE (EU) | $90k<p>We build things."},
                {"objectID": "2", "parent_id": 1, "created_at": "2026-10-02T11:00:00Z", "comment_text": "reply"},
            ]},
        })
        jobs = jh.src_hn(CFG, get)
        self.assertEqual([j["id"] for j in jobs], ["hn:1"])
        self.assertEqual(jobs[0]["company"], "Acme")
        self.assertIn("Senior Backend Engineer", jobs[0]["title"])
        self.assertIn("We build things.", jobs[0]["description"])

    def test_greenhouse_unescapes_content(self):
        get = FakeGet({"boards-api.greenhouse.io": {"jobs": [
            {"id": 5, "title": "Senior Backend Engineer", "location": {"name": "Remote, EMEA"},
             "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/5", "first_published": "2026-10-20T10:00:00-04:00",
             "updated_at": "2026-10-28T10:00:00-04:00", "content": "&lt;p&gt;PHP &amp;amp; Go&lt;/p&gt;"}]}})
        j = jh.src_greenhouse(CFG, get)[0]
        self.assertEqual(j["id"], "greenhouse:acme:5")
        self.assertEqual(j["company"], "acme")
        self.assertEqual(j["kind"], "ats")
        self.assertEqual(j["description"], "PHP & Go")
        self.assertEqual(j["posted"], "2026-10-20")

    def test_ats_org_that_fails_keeps_the_other_orgs_rows(self):
        gone = urllib.error.HTTPError("u", 404, "Not Found", {}, None)
        row = {"id": 5, "title": "Backend Engineer", "absolute_url": "u", "content": ""}
        get = FakeGet({"boards/dead/": gone, "boards/acme/": {"jobs": [row]}})
        with self.assertRaises(jh.PartialFetch) as cm:
            jh.src_greenhouse({**CFG, "ats": {"greenhouse": ["dead", "acme"]}}, get)
        self.assertEqual([j["id"] for j in cm.exception.jobs], ["greenhouse:acme:5"])
        self.assertEqual(str(cm.exception), "dead: HTTPError: HTTP Error 404: Not Found")
        for src, key, frag in [(jh.src_ashby, "ashby", "api.ashbyhq.com"), (jh.src_lever, "lever", "api.lever.co"),
                               (jh.src_workable, "workable", "apply.workable.com")]:
            with self.subTest(src=key), self.assertRaises(jh.PartialFetch):
                src({**CFG, "ats": {key: ["dead"]}}, FakeGet({frag: gone}))

    def test_jobicy_one_call_per_geo_without_repeats(self):
        def row(i, geo):
            return {"id": i, "jobTitle": "Backend Engineer", "companyName": "A", "jobGeo": geo, "url": f"u{i}"}
        get = FakeGet({"geo=emea": {"jobs": [row(1, "UK"), row(2, "Anywhere")]},
                       "geo=anywhere": {"jobs": [row(2, "Anywhere"), row(3, "Anywhere")]}})
        cfg = {**CFG, "boards": {"jobicy_industries": ["dev"], "jobicy_geos": ["emea", "anywhere"]}}
        self.assertEqual([j["id"] for j in jh.src_jobicy(cfg, get)], ["jobicy:1", "jobicy:2", "jobicy:3"])
        self.assertEqual(len(get.calls), 2)
        plain = FakeGet({"jobicy.com": {"jobs": [row(1, "UK")]}})
        jh.src_jobicy(CFG, plain)
        self.assertNotIn("geo=", plain.calls[0], "no jobicy_geos: one unfiltered call")

    def test_ashby_and_lever(self):
        get = FakeGet({
            "api.ashbyhq.com": {"jobs": [{"id": "u1", "title": "Senior Fullstack Engineer", "location": "Europe",
                                          "isRemote": True, "jobUrl": "https://jobs.ashbyhq.com/beta/u1",
                                          "publishedAt": "2026-10-25T20:13:45.158+00:00", "descriptionPlain": "TypeScript",
                                          "compensation": {"compensationTierSummary": "€80K – €100K"}}]},
            "api.lever.co": [{"id": "l1", "text": "Platform Engineer", "categories": {"location": "Remote - Europe"},
                              "hostedUrl": "https://jobs.lever.co/gamma/l1", "createdAt": 1793000000000,
                              "descriptionPlain": "Kubernetes", "workplaceType": "remote"}],
        })
        a = jh.src_ashby(CFG, get)[0]
        self.assertEqual((a["id"], a["location"], a["salary"]), ("ashby:beta:u1", "Europe (remote)", "€80K – €100K"))
        lv = jh.src_lever(CFG, get)[0]
        self.assertEqual((lv["id"], lv["title"], lv["location"]), ("lever:gamma:l1", "Platform Engineer", "Remote - Europe"))


class TestFilter(unittest.TestCase):
    def reason(self, j):
        return jh.reject_reason(j, CFG, TODAY)

    def test_keeps_good_board_job(self):
        self.assertIsNone(self.reason(job()))

    def test_title_must_be_a_role_and_not_excluded(self):
        self.assertEqual(self.reason(job(title="Account Manager")), "title")
        self.assertEqual(self.reason(job(title="Junior PHP Developer")), "title")

    def test_stack_checked_over_title_tags_description(self):
        self.assertEqual(self.reason(job(title="Senior Software Engineer", tags=[], description="Swift and UIKit")),
                         "stack")
        self.assertIsNone(self.reason(job(title="Senior Drupal Developer", tags=[], description="")))

    def test_location_exclude(self):
        self.assertEqual(self.reason(job(location="US Only")), "location")

    def test_ats_needs_allowed_location_or_relocation_in_text(self):
        onsite = job(kind="ats", location="San Francisco, CA", description="PHP")
        self.assertEqual(self.reason(onsite), "location")
        self.assertIsNone(self.reason(job(kind="ats", location="Amsterdam", description="PHP")))
        self.assertIsNone(self.reason(job(kind="ats", location="Zurich", description="PHP. We offer visa sponsorship.")))
        boilerplate = job(kind="ats", location="New York, NY", description="PHP. Some teams are remote-friendly.")
        self.assertEqual(self.reason(boilerplate), "location", "'remote' in the description alone is not enough")

    def test_age_limits_differ_for_boards_and_ats(self):
        self.assertEqual(self.reason(job(posted="2026-10-01")), "age")
        self.assertIsNone(self.reason(job(kind="ats", location="Remote", posted="2026-10-01")))
        self.assertEqual(self.reason(job(kind="ats", location="Remote", posted="2026-08-01")), "age")
        self.assertIsNone(self.reason(job(kind="hn", location="Acme | REMOTE", posted="2026-10-02")),
                          "monthly HN thread uses the long window")
        self.assertIsNone(self.reason(job(kind="hh", location="Тбилиси (on-site)", posted="2026-10-01")),
                          "hh search only lists open vacancies: long window, no location_allow needed")
        self.assertIsNone(self.reason(job(kind="getmatch", location="Кипр (relocation)", posted="2026-10-01")),
                          "getmatch only lists open vacancies too")
        self.assertIsNone(self.reason(job(posted="")), "unknown date is kept")

    def test_salary_floor_only_on_known_annual_usd(self):
        self.assertEqual(self.reason(job(salary_max_usd=30000)), "salary")
        self.assertIsNone(self.reason(job(salary_max_usd=40000)))
        self.assertIsNone(self.reason(job(salary_max_usd=4000)), "small numbers look monthly: ambiguous, keep")


class TestDedupe(unittest.TestCase):
    def test_norm_company_drops_legal_forms(self):
        for raw, want in [("Zalando SE", "zalando"), ("Acme GmbH & Co. KG", "acme"), ("ООО «Ромашка»", "ромашка"),
                          ("Mozilla Corporation", "mozilla"), ("Atlas", "atlas"), ("Visma AS", "visma")]:
            with self.subTest(raw=raw):
                self.assertEqual(jh.norm_company(raw), want)

    def test_norm_title_drops_gender_tags_keeps_level(self):
        base = jh.norm_title("Senior Backend Engineer")
        for tagged in ("Senior Backend Engineer (m/w/d)", "Senior Backend Engineer (f/m/x)",
                       "Senior Backend Engineer (all genders)", "Senior Backend Engineer m/f/d"):
            with self.subTest(tagged=tagged):
                self.assertEqual(jh.norm_title(tagged), base)
        self.assertNotEqual(jh.norm_title("Lead Backend Engineer"), base)

    def test_norm_place(self):
        self.assertEqual(jh.norm_place(job(kind="board", location="Germany, Netherlands")), "remote")
        self.assertEqual(jh.norm_place(job(kind="ats", location="Berlin, Germany")), "berlin")
        self.assertEqual(jh.norm_place(job(kind="ats", location="10115 Berlin")), "berlin")
        self.assertEqual(jh.norm_place(job(kind="ats", location="Amsterdam (remote)")), "remote")
        self.assertEqual(jh.norm_place(job(kind="hh", location="Тбилиси")), "тбилиси")

    def test_apply_key(self):
        self.assertEqual(jh.apply_key("https://www.acme.com/careers/123/?utm_source=x&gh_jid=5"),
                         "acme.com/careers/123?gh_jid=5")
        self.assertEqual(jh.apply_key("https://remoteok.com/remote-jobs/1"), "")
        self.assertEqual(jh.apply_key("https://tbilisi.headhunter.ge/vacancy/1"), "")
        self.assertEqual(jh.apply_key(""), "")

    def test_run_merges_legal_forms_and_gender_tags_across_sources(self):
        sources = {"a": lambda c, g: [job(id="a:1", company="Acme GmbH",
                                          title="Senior Backend Engineer (m/w/d)", url="https://e.x/a1")],
                   "b": lambda c, g: [job(id="b:1", source="b", company="Acme", url="https://e.x/b1")]}
        with tempfile.TemporaryDirectory() as d:
            summary = jh.run(CFG, Path(d), TODAY, get=None, sources=sources)
        self.assertEqual(summary["new"], 1)

    def test_run_keeps_other_cities_levels_and_companyless_rows(self):
        reloc = "We use PHP. Relocation offered."
        sources = {"g": lambda c, g: [
            job(id="g:1", kind="ats", location="Berlin", url="https://e.x/g1", description=reloc),
            job(id="g:2", kind="ats", location="Paris", url="https://e.x/g2", description=reloc)],
            "x": lambda c, g: [
                job(id="x:2", title="Lead Backend Engineer", url="https://e.x/2"),
                job(id="x:3", url="https://e.x/3")],
            "w": lambda c, g: [
                job(id="w:1", company="", url="https://e.x/w1"),
                job(id="w:2", company="", url="https://e.x/w2")]}
        with tempfile.TemporaryDirectory() as d:
            summary = jh.run(CFG, Path(d), TODAY, get=None, sources=sources)
        self.assertEqual(summary["new"], 6)

    def test_run_merges_same_employer_link(self):
        sources = {"greenhouse": lambda c, g: [
            job(id="greenhouse:acme:1", kind="ats", url="https://acme.com/jobs/1?gh_src=li", location="Remote")],
            "lever": lambda c, g: [
            job(id="lever:acme:9", kind="ats", company="Acme Inc", title="Backend Engineer, Platform",
                url="https://acme.com/jobs/1", location="Remote")]}
        with tempfile.TemporaryDirectory() as d:
            summary = jh.run(CFG, Path(d), TODAY, get=None, sources=sources)
        self.assertEqual(summary["new"], 1)

    def test_run_drops_recently_applied_companies_without_marking_seen(self):
        sources = {"x": lambda c, g: [job(id="x:1", company="Acme GmbH", url="https://e.x/1"),
                                      job(id="x:2", company="Globex", url="https://e.x/2")]}
        with tempfile.TemporaryDirectory() as d:
            summary = jh.run(CFG, Path(d), TODAY, get=None, sources=sources, recent={"acme"})
            seen = json.loads((Path(d) / "seen.json").read_text())
        self.assertEqual(summary["new"], 1)
        self.assertEqual(summary["sources"]["x"]["rejected"], {"applied": 1})
        self.assertNotIn("x:1", seen)   # comes back once the 60 days are over

    def test_recent_companies_window_and_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            apps = Path(d)
            app_note(apps, f"{TODAY - dt.timedelta(days=10)}-acme-x", company="Acme Inc", status="sent")
            app_note(apps, f"{TODAY - dt.timedelta(days=61)}-old-x", company="Oldco", status="sent")
            app_note(apps, f"{TODAY - dt.timedelta(days=5)}-skip-x", company="Skipco", status="skipped")
            self.assertEqual(jh.recent_companies(apps, TODAY), {"acme"})


def answer(**kw):
    base = {
        "id": "himalayas:abc", "company": "Acme", "title": "Senior Backend Engineer",
        "url": "https://himalayas.app/companies/acme/jobs/abc", "source": "himalayas", "posted": "2026-10-30",
        "requirements": [{"text": "5+ years Node.js", "must": True, "met": "yes", "skill": "Node.js",
                          "evidence": "cv: EPAM bullet 2"}],
        "role": 3, "seniority": "fits", "location": "fits", "pay": "above-target",
        "adjustments": [], "hard_no": None, "thin": False, "why": "one line", "red_flags": [],
    }
    base.update(kw)
    return base


class TestScore(unittest.TestCase):
    def test_perfect_answer_is_100_and_ready(self):
        s = jh.score_answer(answer())
        self.assertEqual((s["score"], s["bucket"]), (100, "ready"))
        self.assertEqual(s["coverage"], "1/1 must · 1/1 all")
        self.assertEqual(s["cap_reason"], "")

    def test_no_requirements_rescales_other_factors(self):
        s = jh.score_answer(answer(requirements=[], pay="unknown"))
        self.assertEqual(s["score"], round(100 * (20 + 15 + 10 + 5) / 55))
        self.assertEqual(s["score"], 91)
        self.assertEqual(s["share"], -1.0)

    def test_one_missed_must_caps_69_and_is_stretch(self):
        reqs = [{"text": "Node", "must": True, "met": "yes", "skill": "Node", "evidence": ""},
                {"text": "Go", "must": True, "met": "no", "skill": "Go", "evidence": ""}]
        s = jh.score_answer(answer(requirements=reqs))
        self.assertEqual((s["score"], s["bucket"]), (69, "stretch"))
        self.assertTrue(s["cap_reason"].startswith("must-have not met: "))
        self.assertEqual(s["missing_must"], 1)

    def test_two_missed_musts_cap_49(self):
        reqs = [{"text": "Node", "must": True, "met": "no", "skill": "Node", "evidence": ""},
                {"text": "Go", "must": True, "met": "no", "skill": "Go", "evidence": ""}]
        self.assertEqual(jh.score_answer(answer(requirements=reqs))["score"], 49)

    def test_two_missed_musts_are_never_stretch(self):
        # A strong listing otherwise (8 of 10 musts, +15 adjustments) still misses two must-haves: not a stretch.
        reqs = [{"text": f"r{i}", "must": True, "met": "no" if i < 2 else "yes", "skill": f"s{i}", "evidence": ""}
                for i in range(10)]
        adj = [{"rule": "Fresh", "points": 5}, {"rule": "Direct company posting", "points": 5},
               {"rule": "Names Georgia or Tbilisi", "points": 5}]
        s = jh.score_answer(answer(requirements=reqs, adjustments=adj))
        self.assertEqual((s["score"], s["bucket"]), (49, "low"))

    def test_adjustments_clamped_and_never_lift_past_a_cap(self):
        adj = [{"rule": f"r{i}", "points": 10} for i in range(4)]
        self.assertEqual(jh.score_answer(answer(adjustments=adj))["score"], 100)
        missed = [{"text": "Node", "must": True, "met": "yes", "skill": "Node", "evidence": ""},
                  {"text": "Go", "must": True, "met": "no", "skill": "Go", "evidence": ""}]
        self.assertEqual(jh.score_answer(answer(requirements=missed, adjustments=adj))["score"], 69)

    def test_location_stretch_strong_listing_is_ask_first(self):
        s = jh.score_answer(answer(location="stretch"))
        self.assertEqual((s["bucket"], s["score"]), ("ask_first", 69))

    def test_location_stretch_weak_listing_is_not_ask_first(self):
        s = jh.score_answer(answer(role=0, pay="borderline", location="stretch"))
        self.assertEqual((s["score"], s["bucket"]), (65, "worth_a_look"))

    def test_hard_no_scores_zero_and_is_skipped(self):
        s = jh.score_answer(answer(hard_no="no sponsorship"))
        self.assertEqual((s["score"], s["bucket"]), (0, "skipped"))

    def test_thin_listing_caps_60(self):
        self.assertEqual(jh.score_answer(answer(thin=True))["score"], 60)

    def test_loose_role_and_lower_level_cap_69(self):
        for kw, reason in (({"role": 1}, "role loosely related"), ({"seniority": "below"}, "seniority below")):
            s = jh.score_answer(answer(**kw))
            self.assertEqual((s["score"], s["bucket"], s["cap_reason"]), (69, "worth_a_look", reason))

    def test_lines_name_each_factor_and_the_cap(self):
        lines = jh.score_answer(answer())["lines"]
        for line, name in zip(lines, ("Requirements ", "Role ", "Location ", "Seniority ", "Pay ")):
            self.assertTrue(line.startswith(name), line)
        reqs = [{"text": "Node", "must": True, "met": "yes", "skill": "Node", "evidence": ""},
                {"text": "Go", "must": True, "met": "no", "skill": "Go", "evidence": ""}]
        self.assertTrue(jh.score_answer(answer(requirements=reqs))["lines"][-1].startswith("Capped at 69:"))

    def test_validate_names_fields(self):
        problems = jh.validate_answer(answer(role=4, location="maybe",
                                             adjustments=[{"rule": "x", "points": 12}]))
        self.assertIn("role: must be an int 0-3", problems)
        self.assertIn("location: must be one of fits|stretch|cannot", problems)
        self.assertTrue(any(p.startswith("adjustments[0].points") for p in problems))
        no_why = answer()
        del no_why["why"]
        self.assertIn("why: missing", jh.validate_answer(no_why))
        self.assertEqual(jh.validate_answer({"id": "a", "dismissed": "2026-11-02"}), [])
        self.assertTrue(jh.validate_answer({"id": "a", "dismissed": "soon"}))
        self.assertEqual(jh.validate_answer(answer()), [])
        bad_met = [{"text": "Go", "must": True, "met": "maybe", "skill": "Go", "evidence": ""}]
        self.assertTrue(any(p.startswith("requirements[0].met")
                            for p in jh.validate_answer(answer(requirements=bad_met))))

    def test_property_invariants(self):
        rng = random.Random(7)
        for _ in range(2000):
            reqs = [{"text": f"r{i}", "must": rng.random() < 0.5, "met": rng.choice(list(jh.MET)),
                     "skill": "", "evidence": ""} for i in range(rng.randint(0, 6))]
            a = answer(requirements=reqs, role=rng.randint(0, 3), seniority=rng.choice(list(jh.SENIORITY)),
                       location=rng.choice(list(jh.LOCATION)), pay=rng.choice(list(jh.PAY)),
                       thin=rng.random() < 0.2,
                       adjustments=[{"rule": f"a{i}", "points": rng.randint(-10, 10)}
                                    for i in range(rng.randint(0, 3))])
            score = jh.score_answer(a)["score"]
            self.assertTrue(0 <= score <= 100, a)
            if any(r["must"] and r["met"] == "no" for r in reqs):
                self.assertLessEqual(score, 69, a)
            better = []
            for i, r in enumerate(reqs):
                if r["met"] == "partial":
                    better.append({**a, "requirements": reqs[:i] + [{**r, "met": "yes"}] + reqs[i + 1:]})
                elif r["met"] == "no":
                    better.append({**a, "requirements": reqs[:i] + [{**r, "met": "partial"}] + reqs[i + 1:]})
            if a["role"] < 3:
                better.append({**a, "role": a["role"] + 1})
            ladder = ["cannot", "stretch", "fits"]
            if a["location"] in ladder[:-1]:
                better.append({**a, "location": ladder[ladder.index(a["location"]) + 1]})
            for steps in (["far-below", "below", "fits"], ["far-above", "above", "fits"]):
                if a["seniority"] in steps[:-1]:
                    better.append({**a, "seniority": steps[steps.index(a["seniority"]) + 1]})
            pay_steps = ["below-floor", "borderline", "unknown", "between", "above-target"]
            if a["pay"] in pay_steps[:-1]:
                better.append({**a, "pay": pay_steps[pay_steps.index(a["pay"]) + 1]})
            if a["thin"]:
                better.append({**a, "thin": False})
            for b in better:
                self.assertGreaterEqual(jh.score_answer(b)["score"], score, b)


def write_scored(state: Path, day: str, lines: list) -> None:
    d = state / "scored"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{day}.jsonl").write_text(
        "\n".join(x if isinstance(x, str) else json.dumps(x) for x in lines) + "\n", encoding="utf-8")


class TestBacklog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.state = self.root / "state"
        self.apps = self.root / "apps"

    def tearDown(self):
        self.tmp.cleanup()

    def test_latest_answer_wins_first_seen_kept(self):
        write_scored(self.state, "2026-10-28", [answer(id="a", role=0)])
        write_scored(self.state, "2026-11-01", [answer(id="a", role=3)])
        records, problems = jh.load_scored(self.state)
        self.assertEqual(problems, [])
        self.assertEqual(list(records), ["a"])
        self.assertEqual(records["a"]["first"], dt.date(2026, 10, 28))
        self.assertEqual(records["a"]["answer"]["role"], 3)
        self.assertEqual(jh.load_scored(self.root / "missing"), ({}, []))

    def test_invalid_lines_reported_with_file_and_line(self):
        write_scored(self.state, "2026-11-01", [answer(id="a"), "not json", {"id": "b"}])
        records, problems = jh.load_scored(self.state)
        self.assertIn("scored/2026-11-01.jsonl:2: line: not valid JSON", problems)
        self.assertTrue(any(p.startswith("scored/2026-11-01.jsonl:3: company: missing") for p in problems))
        self.assertIn("a", records)

    def test_backlog_drops_dismissed_drafted_expired_and_recent_company(self):
        write_scored(self.state, "2026-10-20", [answer(id="keep", company="Acme Corp", url="https://e.x/keep"),
                                                answer(id="dis", url="https://e.x/dis"),
                                                answer(id="dr", url="https://e.x/dr")])
        write_scored(self.state, "2026-10-02", [answer(id="old", url="https://e.x/old")])
        write_scored(self.state, "2026-10-25", [answer(id="rc", company="Globex GmbH", url="https://e.x/rc"),
                                                answer(id="low", role=0, pay="below-floor", url="https://e.x/low")])
        write_scored(self.state, "2026-11-01", [{"id": "dis", "dismissed": "2026-11-01"}])
        app_note(self.apps, "2026-10-15-globex-x", company="Globex")
        app_note(self.apps, "2026-10-30-dr", company="Initech", job_id="dr")
        records, _ = jh.load_scored(self.state)
        rows, counts = jh.backlog(records, self.apps, TODAY)
        self.assertEqual([r["id"] for r in rows], ["keep"])
        self.assertEqual(counts, {"dismissed": 1, "drafted": 1, "expired": 1, "already applied": 1, "low": 1})

    def test_backlog_rank_order(self):
        must = {"text": "Node", "must": True, "met": "yes", "skill": "Node", "evidence": ""}
        missed = {"text": "Go", "must": True, "met": "no", "skill": "Go", "evidence": ""}
        write_scored(self.state, "2026-11-01", [
            answer(id="low", role=1, pay="borderline", url="https://e.x/low",
                   requirements=[{**must, "met": "partial"}]),
            answer(id="stretch", requirements=[must, missed], url="https://e.x/stretch"),
            answer(id="ask", location="stretch", url="https://e.x/ask"),
            answer(id="top", role=3, requirements=[must], url="https://e.x/top"),
            answer(id="second", role=2, requirements=[must], url="https://e.x/second")])
        records, _ = jh.load_scored(self.state)
        rows, _ = jh.backlog(records, self.apps, TODAY)
        self.assertEqual([r["id"] for r in rows], ["top", "second", "ask", "stretch", "low"])

    def test_render_backlog_sections_and_links(self):
        write_scored(self.state, "2026-11-01", [
            answer(id="keep", company="Acme", url="https://acme.com/jobs/1", why="good match"),
            answer(id="dr", url="https://e.x/dr")])
        app_note(self.apps, "2026-10-31-dr", company="Initech", job_id="dr")
        records, _ = jh.load_scored(self.state)
        rows, counts = jh.backlog(records, self.apps, TODAY)
        md = jh.render_backlog(rows, counts, TODAY)
        self.assertIn("# Job backlog", md)
        self.assertIn("## Ready to draft (≥ 70)", md)
        self.assertNotIn("## Ask first", md)
        self.assertIn("[Acme](https://acme.com/jobs/1)", md)
        self.assertIn("Dropped: 1 drafted", md)

    def test_score_cli_writes_backlog_and_fails_on_invalid_today(self):
        hunt, cfg = self.root / "hunt", self.root / "config.toml"
        jh.init(hunt, cfg, TODAY)
        write_scored(self.state, "2026-11-01", [answer(id="a"), "not json"])
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = jh.main(["--config", str(cfg), "score", "--state", str(self.state), "--date", "2026-11-01"])
        self.assertEqual(rc, 1)
        self.assertTrue((hunt / "backlog.md").exists())
        self.assertEqual(out.getvalue().splitlines()[0],
                         "bucket\tscore\tcoverage\tcap\tcompany\ttitle\tfirst_seen\tid")
        write_scored(self.state, "2026-11-01", [answer(id="a")])
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(jh.main(["--config", str(cfg), "score", "--state", str(self.state),
                                      "--date", "2026-11-01"]), 0)

    def test_score_id_prints_breakdown_even_when_drafted(self):
        hunt, cfg = self.root / "hunt", self.root / "config.toml"
        jh.init(hunt, cfg, TODAY)
        write_scored(self.state, "2026-11-01", [answer(id="a", location="stretch")])
        app_note(hunt / "applications", "2026-11-01-a", company="Acme", job_id="a")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = jh.main(["--config", str(cfg), "score", "--state", str(self.state), "--date", "2026-11-01",
                          "--id", "a"])
        lines = out.getvalue().splitlines()
        self.assertEqual(rc, 0)
        self.assertTrue(lines[0].startswith("score 69 · ask_first · "), lines[0])
        self.assertIn("Capped at 69: location near-miss: ask first", lines)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(jh.main(["--config", str(cfg), "score", "--state", str(self.state), "--id", "nope"]), 1)


class TestRun(unittest.TestCase):
    def test_run_dedupes_across_sources_and_runs_and_writes_outputs(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d)
            a = job(id="remoteok:1", source="remoteok")
            b = job(id="wwr:9", source="wwr", company="ACME ", title="Senior  Backend Engineer")
            bad = job(id="remoteok:2", title="Sales Lead")
            sources = {"remoteok": lambda c, g: [a, bad], "wwr": lambda c, g: [b],
                       "broken": lambda c, g: (_ for _ in ()).throw(OSError("boom"))}
            summary = jh.run(CFG, state, TODAY, get=None, sources=sources)
            self.assertEqual(summary["new"], 1)
            self.assertEqual(summary["sources"]["broken"]["error"], "OSError: boom")
            self.assertEqual(summary["sources"]["remoteok"]["rejected"], {"title": 1})
            out = (state / "new" / "2026-11-01.jsonl").read_text().splitlines()
            self.assertEqual([json.loads(x)["id"] for x in out], ["remoteok:1"])
            tsv = (state / "new" / "2026-11-01.tsv").read_text().splitlines()
            self.assertEqual(tsv[0].split("\t")[:3], ["id", "source", "company"])
            self.assertEqual(tsv[1].split("\t")[0], "remoteok:1")
            self.assertEqual(len(tsv), 2)
            again = jh.run(CFG, state, TODAY + dt.timedelta(days=1), get=None, sources=sources)
            self.assertEqual(again["new"], 0)
            runs = (state / "runs.jsonl").read_text().splitlines()
            self.assertEqual(len(runs), 2)

    def test_partial_fetch_keeps_rows_and_records_the_error(self):
        def partial(c, g):
            raise jh.PartialFetch([job(id="greenhouse:acme:1", kind="ats")], "dead: HTTPError: HTTP Error 404")
        with tempfile.TemporaryDirectory() as d:
            summary = jh.run(CFG, Path(d), TODAY, get=None, sources={"greenhouse": partial})
        stat = summary["sources"]["greenhouse"]
        self.assertEqual((stat["fetched"], stat["kept"], summary["new"]), (1, 1, 1))
        self.assertEqual(stat["error"], "partial: dead: HTTPError: HTTP Error 404")

    def test_seen_entries_expire(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d)
            sources = {"remoteok": lambda c, g: [job(posted="")]}
            jh.run(CFG, state, TODAY, get=None, sources=sources)
            later = jh.run(CFG, state, TODAY + dt.timedelta(days=jh.SEEN_TTL_DAYS + 1), get=None, sources=sources)
            self.assertEqual(later["new"], 1)

    def test_workable_merges_one_row_per_country_into_one_job(self):
        row = {"shortcode": "E09695A", "title": "SRE Observability Engineer", "telecommuting": True,
               "url": "https://apply.workable.com/j/E09695A", "published_on": "2026-10-16",
               "description": "<p>Prometheus &amp; Grafana</p>", "city": ""}
        other = {**row, "shortcode": "ZZ1", "title": "Accountant", "telecommuting": False, "country": "Kazakhstan"}
        get = FakeGet({"apply.workable.com/api/v1/widget/accounts/etg": {"name": "Emerging Travel Group", "jobs": [
            {**row, "country": "Vietnam"}, {**row, "country": "Georgia"}, {**row, "country": "Vietnam"}, other]}})
        jobs = jh.src_workable({**CFG, "ats": {"workable": ["etg"]}}, get)
        self.assertEqual([j["id"] for j in jobs], ["workable:etg:E09695A", "workable:etg:ZZ1"])
        sre = jobs[0]
        self.assertEqual(sre["kind"], "ats")
        self.assertEqual(sre["company"], "Emerging Travel Group")
        self.assertEqual(sre["location"], "Vietnam, Georgia (remote)")
        self.assertEqual(sre["posted"], "2026-10-16")
        self.assertEqual(sre["description"], "Prometheus & Grafana")
        self.assertEqual(jobs[1]["location"], "Kazakhstan")

    def test_enabled_sources_follow_config(self):
        cfg = json.loads(json.dumps(CFG))
        cfg["boards"]["remoteok"] = False
        cfg["boards"]["habr_queries"] = []
        cfg["ats"]["lever"] = []
        names = set(jh.enabled_sources(cfg))
        self.assertNotIn("remoteok", names)
        self.assertNotIn("habr", names)
        self.assertNotIn("lever", names)
        self.assertIn("greenhouse", names)


class TestRender(unittest.TestCase):
    def test_pending_renders_only_missing_or_stale_pdfs(self):
        with tempfile.TemporaryDirectory() as d:
            app = Path(d) / "2026-11-01-acme-backend"
            app.mkdir()
            (app / "cv.html").write_text("<p>cv</p>")
            (app / "cover-letter.html").write_text("<p>cl</p>")
            (app / "cover-letter.pdf").write_text("pdf")
            os.utime(app / "cover-letter.html", (1, 1))
            self.assertEqual(jh.pending_renders(Path(d)), [app / "cv.html"])

    def test_cover_letter_only_folder_renders_just_the_letter(self):
        with tempfile.TemporaryDirectory() as d:
            app = Path(d) / "2026-11-01-acme-backend"
            app.mkdir()
            (app / "cover-letter.html").write_text("<p>cl</p>")
            self.assertEqual(jh.pending_renders(Path(d)), [app / "cover-letter.html"])

    def test_render_ignores_version_archives(self):
        with tempfile.TemporaryDirectory() as d:
            apps = Path(d)
            app = apps / "2026-11-01-aster-backend"
            archived = app / "versions" / "2026-11-01"
            archived.mkdir(parents=True)
            (app / "cv.html").write_text("<p>Revised CV</p>", encoding="utf-8")
            (archived / "cv.html").write_text("<p>Sent CV</p>", encoding="utf-8")
            (archived / "cover-letter.html").write_text("<p>Sent letter</p>", encoding="utf-8")
            snapshot_pdf = archived / "cv.pdf"
            snapshot_pdf.write_bytes(b"%PDF-1.4 archived")
            os.utime(snapshot_pdf, (1, 1))

            def runner(cmd, timeout):
                pdf = Path(next(c for c in cmd if c.startswith("--print-to-pdf=")).split("=", 1)[1])
                pdf.write_bytes(b"%PDF-1.4 revised")

            self.assertEqual(jh.render(apps, runner=runner), ([app / "cv.pdf"], []))
            self.assertEqual(snapshot_pdf.read_bytes(), b"%PDF-1.4 archived")
            self.assertFalse((archived / "cover-letter.pdf").exists())

    def test_chrome_command(self):
        cmd = jh.chrome_cmd(Path("/a/cv.html"), Path("/a/cv.pdf"), Path("/tmp/prof"))
        self.assertIn("--headless=new", cmd)
        self.assertIn("--no-pdf-header-footer", cmd)
        self.assertIn("--print-to-pdf=/a/cv.pdf", cmd)
        self.assertIn("--user-data-dir=/tmp/prof", cmd, "own profile: never contend with the user's running Chrome")
        self.assertEqual(cmd[-1], "file:///a/cv.html")

    def test_render_survives_hang_and_failure(self):
        with tempfile.TemporaryDirectory() as d:
            apps = Path(d)
            for name in ("a", "b", "c"):
                (apps / name).mkdir()
                (apps / name / "cv.html").write_text("<p>x</p>")

            def runner(cmd, timeout):
                pdf = Path(next(c for c in cmd if c.startswith("--print-to-pdf=")).split("=", 1)[1])
                if "/a/" in str(pdf):      # writes the PDF, then hangs
                    pdf.write_bytes(b"%PDF-1.4 ok")
                    raise jh.subprocess.TimeoutExpired(cmd, timeout)
                if "/b/" in str(pdf):      # crashes without output
                    raise jh.subprocess.CalledProcessError(1, cmd)
                pdf.write_bytes(b"%PDF-1.4 ok")

            done, failed = jh.render(apps, runner=runner)
            self.assertEqual(sorted(p.parent.name for p in done), ["a", "c"])
            self.assertEqual([p.parent.name for p in failed], ["b"])


def app_note(apps: Path, name: str, **fm) -> Path:
    d = apps / name
    d.mkdir(parents=True)
    lines = ["---"] + [f"{k}: {v}" for k, v in fm.items()] + ["---", "# body", ""]
    (d / "job.md").write_text("\n".join(lines), encoding="utf-8")
    return d / "job.md"


DASH_TODAY = dt.date(2026, 11, 3)
GOAL = {"start": dt.date(2026, 11, 1), "deadline": dt.date(2026, 12, 31), "per_week": 15}


class TestDashboard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.apps = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_frontmatter_scalars_quotes_and_lists(self):
        p = app_note(self.apps, "a", company='"Acme, Inc"', score=80, tags="", applied="2026-11-01")
        p.write_text(p.read_text().replace("tags: \n", "tags:\n  - x\n"))
        fm = jh.read_frontmatter(p)
        self.assertEqual(fm["company"], "Acme, Inc")
        self.assertEqual(fm["score"], "80")
        self.assertEqual(fm["applied"], "2026-11-01")
        self.assertNotIn("  - x", fm.values())

    def test_load_stamps_missing_applied_from_mtime_only_for_sent_plus(self):
        sent = app_note(self.apps, "2026-11-01-a", company="A", status="sent")
        drafted = app_note(self.apps, "2026-11-01-b", company="B", status="drafted")
        unknown = app_note(self.apps, "2026-10-01-c", company="C", status="rejected", applied="unknown")
        ts = dt.datetime(2026, 11, 2, 12).timestamp()
        os.utime(sent, (ts, ts))
        rows, stamped = jh.load_apps(self.apps)
        self.assertEqual(stamped, [sent])
        self.assertIn("applied: 2026-11-02", sent.read_text())
        self.assertNotIn("applied", drafted.read_text())
        self.assertIn("applied: unknown", unknown.read_text())
        self.assertEqual({r["company"]: r.get("applied") for r in rows}["A"], "2026-11-02")
        self.assertEqual(rows[1]["dir"], "2026-11-01-a")

    def _fixture(self):
        app_note(self.apps, "2026-11-01-a", company="A", status="sent", applied="2026-11-01",
                 next_action_date="2026-11-03")
        app_note(self.apps, "2026-11-01-b", company="B", status="rejected", applied="2026-11-01")
        app_note(self.apps, "2026-11-02-c", company="C", status="interview", reached="interview",
                 applied="2026-11-03")
        app_note(self.apps, "2026-10-20-d", company="D", status="rejected", reached="interview",
                 applied="unknown")
        app_note(self.apps, "2026-09-14-e", company="E", status="ghosted", applied="2026-09-14")
        app_note(self.apps, "2026-11-02-f", company="F", status="skipped")
        app_note(self.apps, "2026-10-30-g", company="G", status="drafted")
        app_note(self.apps, "2026-11-03-h", company="H", status="drafted")
        return jh.load_apps(self.apps)[0]

    def test_metrics(self):
        m = jh.metrics(self._fixture(), DASH_TODAY, GOAL["deadline"])
        self.assertEqual(m["sent"], 5)
        self.assertEqual(m["skipped"], 1)
        self.assertEqual(m["in_review"], 2)
        self.assertEqual(m["screen_plus"], 2)
        self.assertEqual(m["interview_plus"], 2)
        self.assertEqual(m["active"], 2)
        self.assertEqual(m["days_left"], 58)
        self.assertEqual([r["company"] for r in m["followups"]], ["A"])
        self.assertEqual([r["company"] for r in m["stale_drafts"]], ["G"])
        self.assertEqual(m["ghost_candidates"], [])

    def test_ghost_candidate_after_21_days_silent(self):
        app_note(self.apps, "2026-10-01-z", company="Z", status="sent", applied="2026-10-10")
        m = jh.metrics(jh.load_apps(self.apps)[0], DASH_TODAY, GOAL["deadline"])
        self.assertEqual([r["company"] for r in m["ghost_candidates"]], ["Z"])

    def test_by_date_counts_from_hunt_start_with_cumulative_and_pace(self):
        days, daily, cumulative, pace = jh.by_date(self._fixture(), dt.date(2026, 11, 1), DASH_TODAY, 15)
        self.assertEqual(days, ["11-01", "11-02", "11-03"])
        self.assertEqual(daily, [2, 0, 1])
        self.assertEqual(cumulative, [2, 2, 3])
        self.assertEqual(pace, [2.1, 4.3, 6.4])

    def test_sankey_follows_reached_stage_then_outcome(self):
        flows = {(s, t): n for s, t, n in jh.sankey(self._fixture())}
        self.assertEqual(flows[("Applications", "Sent")], 5)
        self.assertEqual(flows[("Applications", "Skipped")], 1)
        self.assertEqual(flows[("Applications", "In review")], 2)
        self.assertEqual(flows[("Sent", "Screen")], 2)
        self.assertEqual(flows[("Screen", "Interview")], 2)
        self.assertEqual(flows[("Interview", "Rejected")], 1)
        self.assertEqual(flows[("Interview", "In process")], 1)
        self.assertEqual(flows[("Sent", "Rejected")], 1)
        self.assertEqual(flows[("Sent", "Ghosted")], 1)
        self.assertEqual(flows[("Sent", "Awaiting reply")], 1)

    def test_render_dashboard_has_charts_and_embeds(self):
        md = jh.render_dashboard(self._fixture(), DASH_TODAY, GOAL)
        self.assertIn("xychart-beta", md)
        self.assertIn("bar [2, 0, 1]", md)
        self.assertIn("sankey-beta", md)
        self.assertIn("Applications,Sent,5", md)
        self.assertIn("![[Pipeline.base#Kanban]]", md)
        self.assertIn("[A](applications/2026-11-01-a/job.md)", md)
        self.assertIn("Days to 2026-12-31", md)
        self.assertIn("pace (15/week)", md)

    def test_dashboard_reports_off_list_status_without_rewriting_it(self):
        bad = app_note(self.apps, "2026-11-02-x", company="X", status="applied", applied="2026-11-02")
        out = self.apps / "dashboard.md"
        jh.dashboard(self.apps, out, DASH_TODAY, GOAL)
        self.assertIn("[X](applications/2026-11-02-x/job.md): needs fixing: status `applied`", out.read_text())
        self.assertIn("status: applied", bad.read_text())


class TestConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cfg = self.root / "config.toml"

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, body: str) -> Path:
        self.cfg.write_text(body, encoding="utf-8")
        return self.cfg

    def test_load_resolves_paths_and_reads_goal(self):
        hunt = self.root / "hunt"
        self.write(f'hunt_dir = "{hunt}"\nprofile = ["../me.md", "profile/*.md"]\n'
                   "[goal]\nstart = 2026-11-01\ndeadline = 2026-12-31\nper_week = 15\n")
        c = jh.load_config(self.cfg)
        self.assertEqual(c["hunt_dir"], hunt)
        self.assertEqual(c["profile"], ["../me.md", "profile/*.md"])
        self.assertEqual(c["goal"], GOAL)

    def test_tilde_and_default_profile(self):
        self.write('hunt_dir = "~/hunt"\n[goal]\nstart = 2026-11-01\ndeadline = 2026-12-31\nper_week = 5\n')
        c = jh.load_config(self.cfg)
        self.assertEqual(c["hunt_dir"], Path.home() / "hunt")
        self.assertEqual(c["profile"], ["profile/*.md"])

    def test_linkedin_connections_optional_and_expanded(self):
        base = 'hunt_dir = "/x"\n'
        goal = "[goal]\nstart = 2026-11-01\ndeadline = 2026-12-31\nper_week = 5\n"
        self.assertIsNone(jh.load_config(self.write(base + goal))["linkedin_connections"])
        c = jh.load_config(self.write(base + 'linkedin_connections = "~/c.csv"\n' + goal))
        self.assertEqual(c["linkedin_connections"], Path.home() / "c.csv")
        with self.assertRaisesRegex(jh.ConfigError, "linkedin_connections"):
            jh.load_config(self.write(base + "linkedin_connections = 3\n" + goal))

    def test_invalid_config_names_the_problem(self):
        with self.assertRaisesRegex(jh.ConfigError, "not found.*jobs setup"):
            jh.load_config(self.root / "missing.toml")
        self.write('hunt_dir = "/x"\n')
        with self.assertRaisesRegex(jh.ConfigError, r"\[goal\]"):
            jh.load_config(self.cfg)
        self.write('hunt_dir = "/x"\n[goal]\nstart = "soon"\ndeadline = 2026-12-31\nper_week = 5\n')
        with self.assertRaisesRegex(jh.ConfigError, "goal.start"):
            jh.load_config(self.cfg)

    def test_where_lists_hunt_dir_then_outside_profile_dirs(self):
        hunt = self.root / "vault" / "hunt"
        (hunt / "profile").mkdir(parents=True)
        (self.root / "vault" / "roles").mkdir()
        c = {"hunt_dir": hunt, "profile": ["../me.md", "../roles/*.md", "profile/*.md"], "goal": GOAL}
        self.assertEqual(jh.where(c), [hunt, self.root / "vault", self.root / "vault" / "roles"])

    def test_init_copies_templates_without_overwriting_and_writes_config(self):
        tpl = self.root / "tpl"
        (tpl / "profile").mkdir(parents=True)
        (tpl / "criteria.md").write_text("template")
        (tpl / "profile" / "profile.md").write_text("template")
        hunt = self.root / "hunt"
        hunt.mkdir()
        (hunt / "criteria.md").write_text("mine")
        created = jh.init(hunt, self.cfg, dt.date(2026, 11, 1), templates=tpl)
        self.assertEqual((hunt / "criteria.md").read_text(), "mine")
        self.assertEqual((hunt / "profile" / "profile.md").read_text(), "template")
        for d in ("applications", "daily", "market"):
            self.assertTrue((hunt / d).is_dir())
        self.assertIn(hunt / "profile" / "profile.md", created)
        self.assertNotIn(hunt / "criteria.md", created)
        c = jh.load_config(self.cfg)
        self.assertEqual(c["hunt_dir"], hunt)
        self.assertEqual(c["goal"]["deadline"], dt.date(2027, 1, 30))
        self.cfg.write_text(self.cfg.read_text().replace("per_week = 10", "per_week = 3"))
        jh.init(hunt, self.cfg, dt.date(2026, 11, 1), templates=tpl)
        self.assertEqual(jh.load_config(self.cfg)["goal"]["per_week"], 3)

    def test_agent_defaults_and_validation(self):
        base = 'hunt_dir = "/x"\n[goal]\nstart = 2026-11-01\ndeadline = 2026-12-31\nper_week = 5\n'
        c = jh.load_config(self.write(base))
        self.assertEqual(c["agent"], {"cli": "claude", "model": "", "daily_effort": "medium", "weekly_effort": "high"})

        c = jh.load_config(self.write(base + '[agent]\ncli = "agy"\nmodel = "gemini-4-carbon"\n'
                                             'daily_effort = "low"\nweekly_effort = "xhigh"\n'))
        self.assertEqual(c["agent"], {"cli": "agy", "model": "gemini-4-carbon",
                                      "daily_effort": "low", "weekly_effort": "xhigh"})

        with self.assertRaisesRegex(jh.ConfigError, r"\[agent\]"):
            jh.load_config(self.write('agent = "agy"\n' + base))
        for bad, pattern in (
            ('[agent]\ncli = "codex"\n', "agent.cli"),
            ('[agent]\nmodel = 42\n', "agent.model"),
            ('[agent]\ndaily_effort = "turbo"\n', "agent.daily_effort"),
            ('[agent]\nweekly_effort = "none"\n', "agent.weekly_effort"),
        ):
            with self.assertRaisesRegex(jh.ConfigError, pattern):
                jh.load_config(self.write(base + bad))

    def test_agent_cli_prints_resolved_settings_and_honors_env_override(self):
        base = 'hunt_dir = "/x"\n[goal]\nstart = 2026-11-01\ndeadline = 2026-12-31\nper_week = 5\n'
        self.write(base)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("JOBHUNT_CLI", None)
            rc = jh.main(["--config", str(self.cfg), "agent"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue().splitlines(), ["claude", "opus", "medium", "high"])

        out = io.StringIO()
        with contextlib.redirect_stdout(out), unittest.mock.patch.dict(os.environ, {"JOBHUNT_CLI": "agy"}):
            rc = jh.main(["--config", str(self.cfg), "agent"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue().splitlines(), ["agy", "gemini-4-neon", "medium", "high"])

        # Configured claude model doesn't leak into an agy override.
        self.write(base + '[agent]\ncli = "claude"\nmodel = "sonnet"\n')
        out = io.StringIO()
        with contextlib.redirect_stdout(out), unittest.mock.patch.dict(os.environ, {"JOBHUNT_CLI": "agy"}):
            rc = jh.main(["--config", str(self.cfg), "agent"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue().splitlines(), ["agy", "gemini-4-neon", "medium", "high"])

        # Invalid JOBHUNT_CLI exits 2.
        err = io.StringIO()
        with contextlib.redirect_stderr(err), unittest.mock.patch.dict(os.environ, {"JOBHUNT_CLI": "bogus"}):
            rc = jh.main(["--config", str(self.cfg), "agent"])
        self.assertEqual(rc, 2)
        self.assertIn("JOBHUNT_CLI", err.getvalue())


CHECK_MASTER = """<!doctype html>
<html><head><style>p { margin: 12mm 18px; }</style></head><body>
<header><h1>Alex Example</h1><p>+995 555 12 34 56</p></header>
<section><p data-src="profile: identity">Senior engineer with 8 years.</p></section>
<section><ul><li data-src="profile: Acme [E]">Acme engineer, 2019–2024.</li></ul></section>
</body></html>"""


class TestCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.vault = self.root / "vault"
        self.hunt = self.root / "hunt"
        self.vault.mkdir()
        self.hunt.mkdir()
        (self.vault / "me.md").write_text(
            "Senior engineer, 8 years. Cut p95 from 900 ms to 250 ms. 4000 commits. "
            "PostgreSQL, Django, AWS. Acme, 2019–2024.", encoding="utf-8")
        (self.hunt / "cv-master.html").write_text(CHECK_MASTER, encoding="utf-8")
        self.app = self.hunt / "applications" / "2026-11-01-globex-backend"
        self.app.mkdir(parents=True)
        (self.app / "job.md").write_text("# Globex\n\nGlobex is hiring. 10+ years of Go.", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_numbers_compare_by_value(self):
        self.assertEqual([v for _, v in jh.numbers("4,000 and 4 000 and 4.000 and 4k")], [4000.0] * 4)
        self.assertEqual([v for _, v in jh.numbers("2.5m users, 30% faster, 10+ years, 3,5 часа")],
                         [2500000.0, 30.0, 10.0, 3.5])
        self.assertEqual([v for _, v in jh.numbers("p95 latency, S1, 900 ms")], [900.0])
        self.assertEqual([v for _, v in jh.numbers("three engineers, one team")], [3.0])
        self.assertEqual([v for _, v in jh.numbers("2019–2022")], [2019.0, 2022.0])

    def test_names_skip_sentence_start_and_stopwords(self):
        self.assertEqual(jh.names("Built APIs in Node.js and C# on AWS."), ["APIs", "Node.js", "C#", "AWS"])
        self.assertEqual(jh.names("Dear Hiring Team at Globex"), ["Globex"])
        self.assertEqual(jh.names("Certified Kubernetes Administrator", everywhere=True),
                         ["Certified", "Kubernetes", "Administrator"])

    def test_slash_compound_is_one_name_backed_by_its_parts(self):
        self.assertEqual(jh.names("Shipped CI/CD with TypeScript/JavaScript."), ["CI/CD", "TypeScript/JavaScript"])
        self.assertTrue(jh.backed_name("CI/CD", "CI and CD pipelines"))
        self.assertTrue(jh.backed_name("CI/CD", "we use CI/CD"))
        self.assertTrue(jh.backed_name("Sep/Oct", ""))
        self.assertFalse(jh.backed_name("TypeScript/JavaScript", "TypeScript"))

    def test_sentences(self):
        self.assertEqual(jh.sentences("One. Two!\nThree"), ["One.", "Two!", "Three"])

    def test_text_limit(self):
        self.assertEqual(len(jh.text("x" * (jh.DESC_MAX + 10), limit=None)), jh.DESC_MAX + 10)
        self.assertEqual(len(jh.text("x" * (jh.DESC_MAX + 10))), jh.DESC_MAX)

    def cv(self, body: str, header: str = "<header><p>+995 555 12 34 56</p></header>") -> Path:
        path = self.app / "cv.html"
        path.write_text(
            '<!doctype html><html><head><style>p { margin: 12mm 18px; }</style></head><body>'
            + header
            + '<section><p data-src="profile: identity">Senior engineer, 8 years.</p>'
            + body
            + '<!-- 99 variants --></section></body></html>', encoding="utf-8")
        return path

    def cover(self, body: str) -> Path:
        path = self.app / "cover-letter.html"
        path.write_text(
            '<!doctype html><html><head><style>p { margin: 12mm 18px; }</style></head><body>'
            '<header><p>+995 555 12 34 56</p></header><section><p>' + body + '</p></section>'
            '</body></html>', encoding="utf-8")
        return path

    def findings(self):
        backing, _ = jh.load_backing(self.hunt, ["../vault/me.md"])
        findings, _ = jh.check_app(self.app, backing)
        return findings

    def check_report(self) -> tuple[dict[str, int], str]:
        counts = jh.check([self.app], self.hunt, ["../vault/me.md"], TODAY)
        return counts, (self.app / "check.md").read_text(encoding="utf-8")

    def master_bullets(self, bullets: str) -> None:
        (self.hunt / "cv-master.html").write_text("<section><ul>" + bullets + "</ul></section>", encoding="utf-8")

    def test_invented_percent_flagged_and_reformatted_number_passes(self):
        self.cv('<ul><li data-src="profile: Acme [E]">Cut costs by 40% across 4,000 commits at Acme.</li></ul>')
        self.assertEqual([(k, t) for _, k, t, _ in self.findings()], [("number", "40%")])

    def test_listing_number_flagged_in_cover_letter_but_listing_name_passes(self):
        sentence = "I have 10+ years and would love to join Globex."
        self.cover(sentence)
        self.assertEqual([(k, t) for _, k, t, _ in self.findings()], [("number", "10+")])
        self.cv(f"<p>{sentence}</p>")
        kinds = {(k, t) for _, k, t, _ in self.findings()}
        self.assertIn(("number", "10+"), kinds)
        self.assertIn(("name", "Globex"), kinds)

    def test_unbacked_name_and_credential(self):
        self.cv('<ul><li data-src="profile: Acme [E]">Ran Kubernetes clusters.</li>'
                '<li data-src="profile: Acme [E]">AWS Certified Solutions Architect.</li></ul>')
        findings = self.findings()
        self.assertIn(("name", "Kubernetes"), {(k, t) for _, k, t, _ in findings})
        self.assertIn("credential", {k for _, k, _, _ in findings})

    def test_credential_checks_only_names_next_to_it(self):
        (self.vault / "me.md").write_text("AWS Certified Solutions Architect.", encoding="utf-8")
        self.cv('<ul><li data-src="profile: certs [E]">Оценивал сервисы для переезда организации на новую '
                'платформу; прошёл сертификацию AWS Solutions Architect.</li></ul>')
        self.assertEqual(self.findings(), [])

    def test_provenance_missing_flagged_free_text_source_passes(self):
        # A profile citation can refer directly to the profile.
        self.cv('<ul><li>No source bullet.</li><li data-src="profile: Acme, rewritten [E]">Built it at Acme.</li></ul>')
        self.assertEqual([(k, t) for _, k, t, _ in self.findings()], [("no data-src", "No source bullet.")])

    def test_header_css_and_comments_ignored(self):
        self.cv("")
        self.assertEqual(self.findings(), [])

    def test_check_writes_check_md_and_skips_stub_folders(self):
        self.cv("<p>Cut costs by 40% at Acme.</p>")
        stub = self.hunt / "applications" / "2026-11-01-stub"
        stub.mkdir()
        (stub / "job.md").write_text("# Stub", encoding="utf-8")
        self.assertEqual(jh.check([self.app, stub], self.hunt, ["../vault/me.md"], TODAY),
                         {"2026-11-01-globex-backend": 1})
        self.assertIn("| cv.html | number | 40% |", (self.app / "check.md").read_text(encoding="utf-8"))
        self.cv("")
        counts, report = self.check_report()
        self.assertEqual(counts, {self.app.name: 0})
        self.assertIn("No automated findings for numbers, names, credentials or missing CV source attributes. "
                      "Still read each claim against its source.", report)
        self.assertNotIn("## Review by hand", report)

    def test_escalated_verb_is_advisory(self):
        self.master_bullets('<li data-src="profile: Aster, API docs [E]">Documented REST APIs with OpenAPI.</li>')
        self.cv('<ul><li data-src="profile: Aster, API docs [E]">Designed and documented REST APIs with OpenAPI.</li></ul>')
        counts, report = self.check_report()
        self.assertEqual(counts, {self.app.name: 0})
        self.assertIn("## Review by hand", report)
        self.assertIn("| profile: Aster, API docs [E] | Possible verb escalation: designed |", report)

    def test_scope_checks_full_bullets_and_all_matching_sources(self):
        self.master_bullets('<li data-src="imports">Разбирала причины сбоев импорта.</li>'
                            '<li data-src="imports">Спроектировала схему импорта.</li>'
                            '<li data-src="other">Руководила работой.</li>')
        self.cv('<ul><li data-src="imports">Спроектировала схему импорта, проверила обработку ошибок '
                'при повторном запуске и руководила работой.</li></ul>')
        counts, report = self.check_report()
        self.assertEqual(counts, {self.app.name: 0})
        self.assertIn("| imports | Possible verb escalation: руководила |", report)

    def test_built_is_advisory_only_for_contribution_or_support(self):
        self.master_bullets('<li data-src="contribution">Supported import development.</li>'
                            '<li data-src="testing">Tested reports.</li>')
        self.cv('<ul><li data-src="contribution">Built imports.</li>'
                '<li data-src="testing">Built reports.</li></ul>')
        counts, report = self.check_report()
        self.assertEqual(counts, {self.app.name: 0})
        self.assertIn("| contribution | Possible verb escalation: built |", report)
        self.assertNotIn("| testing |", report)

    def test_unknown_citation_is_advisory_but_profile_citation_is_allowed(self):
        self.cv('<ul><li data-src="old-note">Tested imports.</li>'
                '<li data-src="profile: Aster">Tested reports.</li></ul>')
        counts, report = self.check_report()
        self.assertEqual(counts, {self.app.name: 0})
        self.assertIn("| old-note | Unknown citation | Tested imports. |", report)
        self.assertNotIn("| profile: Aster |", report)

    def test_missing_master_skips_review(self):
        (self.hunt / "cv-master.html").unlink()
        self.cv('<ul><li data-src="old-note">Designed imports.</li></ul>')
        counts, report = self.check_report()
        self.assertEqual(counts, {self.app.name: 0})
        self.assertNotIn("## Review by hand", report)

    def test_cover_letter_only_folder_is_checked(self):
        # headhunter and getmatch applications have no cv.html (SKILL.md → no-CV sources).
        self.cover("Cut costs by 40% at Acme.")
        self.assertEqual(jh.check([self.app], self.hunt, ["../vault/me.md"], TODAY), {"2026-11-01-globex-backend": 1})
        self.assertIn("| cover-letter.html | number | 40% |", (self.app / "check.md").read_text(encoding="utf-8"))

    def test_check_cli(self):
        cfg = self.root / "config.toml"
        cfg.write_text(f'hunt_dir = "{self.hunt}"\nprofile = ["../vault/me.md"]\n'
                       "[goal]\nstart = 2026-11-01\ndeadline = 2026-12-31\nper_week = 15\n", encoding="utf-8")
        self.cv("<p>Cut costs by 40% at Acme.</p>")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = jh.main(["--config", str(cfg), "check", "--date", "2026-11-01"])
        self.assertEqual(rc, 1)
        self.assertTrue(out.getvalue().splitlines()[-1].startswith("CHECK 1 to check in 1 folders"))
        self.cv("")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(jh.main(["--config", str(cfg), "check", "--date", "2026-11-01"]), 0)
        self.assertEqual(out.getvalue().splitlines()[-1], "CHECK 0 to check in 1 folders")

        result = subprocess.run(
            [sys.executable, "-B", str(jh.HERE / "jobhunt.py"), "--config", str(cfg), "check", "."],
            cwd=self.app, capture_output=True, text=True, check=True,
        )
        self.assertIn(f"{self.app.name}: clean", result.stdout)
        self.assertIn(f"# Fact check: {self.app.name}\n", (self.app / "check.md").read_text(encoding="utf-8"))


class TestSkillReferences(unittest.TestCase):
    def test_editorial_reference_exists(self):
        skill = (jh.HERE / "SKILL.md").read_text(encoding="utf-8")
        paths = re.findall(r"`<skill-dir>/(references/[^`]+)`", skill)
        self.assertIn("references/resume-editorial.md", paths)
        for path in paths:
            self.assertTrue((jh.HERE / path).is_file(), path)


class TestDemand(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.state = self.root / "state"

    def tearDown(self):
        self.tmp.cleanup()

    def test_norm_skill(self):
        for raw, want in [("Node.js", "nodejs"), ("node js", "nodejs"), ("C#", "c#"), ("C++", "c++"),
                          ("Ci-CD", "cicd")]:
            with self.subTest(raw=raw):
                self.assertEqual(jh.norm_skill(raw), want)

    def test_skill_counted_once_per_listing_with_best_met(self):
        reqs = [{"text": "Python backend", "must": True, "met": "no", "skill": "Python", "evidence": ""},
                {"text": "python scripting", "must": False, "met": "partial", "skill": "python", "evidence": ""}]
        write_scored(self.state, "2026-11-01", [answer(requirements=reqs)])
        records, _ = jh.load_scored(self.state)
        rows, listings = jh.skill_demand(records, TODAY, 90)
        self.assertEqual(listings, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["skill"].lower(), "python")
        self.assertEqual((rows[0]["listings"], rows[0]["must"], rows[0]["met"], rows[0]["partial"],
                          rows[0]["missing"]), (1, 1, 0, 1, 0))

    def test_window_hard_no_and_latest_answer(self):
        write_scored(self.state, "2026-07-24", [answer(id="old", requirements=[
            {"text": "PHP", "must": True, "met": "yes", "skill": "PHP", "evidence": ""}])])
        write_scored(self.state, "2026-10-20", [
            answer(id="hn", hard_no="no visa sponsor"),
            answer(id="twice", requirements=[
                {"text": "Python", "must": True, "met": "yes", "skill": "Python", "evidence": ""}])])
        write_scored(self.state, "2026-10-25", [answer(id="twice", requirements=[
            {"text": "Go services", "must": True, "met": "yes", "skill": "Go", "evidence": ""}])])
        records, _ = jh.load_scored(self.state)
        rows, listings = jh.skill_demand(records, TODAY, 90)
        self.assertEqual(listings, 1)
        self.assertEqual([r["skill"] for r in rows], ["Go"])

    def test_match_bullet(self):
        master = ["cra.md code-quality ratchet [E]; story S2", "igaming-cto.md auth [E]"]
        words = [jh.src_words(v) for v in master]
        self.assertEqual(jh.match_bullet("cra.md code-quality ratchet [E]; story S2", master, words), master[0])
        self.assertEqual(jh.match_bullet("cra.md code-quality ratchet [E]; S2", master, words), master[0])
        self.assertIsNone(jh.match_bullet("igaming-cto.md review-pipeline recovery [E]; story S7", master, words))

    def test_bullet_usage_counts(self):
        hunt, apps = self.root / "hunt", self.root / "hunt" / "applications"
        hunt.mkdir()
        master = hunt / "cv-master.html"
        master.write_text('<p data-src="profile: alpha one"></p><p data-src="profile: beta two"></p>'
                          '<p data-src="profile: gamma three"></p>', encoding="utf-8")
        (app_note(apps, "2026-10-01-a", status="sent").parent / "cv.html").write_text(
            '<li data-src="profile: alpha one"></li><li data-src="profile: beta two"></li>')
        (app_note(apps, "2026-10-02-b", status="drafted").parent / "cv.html").write_text(
            '<li data-src="profile: alpha one [E]"></li>')
        (app_note(apps, "2026-10-03-c", status="drafted").parent / "cv.html").write_text(
            '<li data-src="profile: alpha one"></li><li data-src="notes: something else entirely"></li>')
        usage = jh.bullet_usage(apps, master)
        bullets = {b["value"]: b for b in usage["bullets"]}
        self.assertEqual((usage["cvs"], usage["sent_cvs"]), (3, 1))
        self.assertEqual((bullets["profile: alpha one"]["used"], bullets["profile: alpha one"]["sent"]), (3, 1))
        self.assertEqual((bullets["profile: beta two"]["used"], bullets["profile: beta two"]["sent"]), (1, 1))
        self.assertEqual((bullets["profile: gamma three"]["used"], bullets["profile: gamma three"]["last"]),
                         (0, ""))
        self.assertEqual(usage["extra"], {"notes: something else entirely": 1})
        self.assertFalse(any(b["stale"] for b in usage["bullets"]))

    def test_stale_after_ten_unused(self):
        hunt, apps = self.root / "hunt", self.root / "hunt" / "applications"
        hunt.mkdir()
        master = hunt / "cv-master.html"
        master.write_text('<p data-src="bullet a"></p><p data-src="bullet b"></p>', encoding="utf-8")
        for i in range(1, 12):
            cv = app_note(apps, f"2026-10-{i:02d}-x{i}", status="drafted").parent / "cv.html"
            srcs = ["bullet a"] + (["bullet b"] if i == 1 else [])
            cv.write_text("".join(f'<li data-src="{s}"></li>' for s in srcs), encoding="utf-8")
        bullets = {b["value"]: b for b in jh.bullet_usage(apps, master)["bullets"]}
        self.assertTrue(bullets["bullet b"]["stale"])
        self.assertFalse(bullets["bullet a"]["stale"])

    def test_demand_cli_writes_file(self):
        hunt, cfg = self.root / "hunt", self.root / "config.toml"
        jh.init(hunt, cfg, TODAY)
        write_scored(self.state, "2026-10-30", [answer(id="a")])
        (app_note(hunt / "applications", "2026-10-29-acme", status="drafted").parent / "cv.html").write_text(
            '<li data-src="profile: identity"></li>')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = jh.main(["--config", str(cfg), "demand", "--state", str(self.state), "--date", "2026-11-01"])
        self.assertEqual(rc, 0)
        md = (hunt / "market" / "demand.md").read_text(encoding="utf-8")
        self.assertIn("## Asked for (last 90 days, 1 listings)", md)
        self.assertIn("## CV bullet usage (1 tailored CVs", md)

    def test_sort_by_gap_weight(self):
        req = lambda skill, met: {"text": skill, "must": True, "met": met, "skill": skill, "evidence": ""}  # noqa: E731
        write_scored(self.state, "2026-11-01", [
            answer(id="a1", requirements=[req("A", "yes")]),
            answer(id="a2", requirements=[req("A", "yes")]),
            answer(id="a3", requirements=[req("A", "yes")]),
            answer(id="b1", requirements=[req("B", "no")]),
            answer(id="b2", requirements=[req("B", "no")])])
        records, _ = jh.load_scored(self.state)
        rows, listings = jh.skill_demand(records, TODAY, 90)
        self.assertEqual(listings, 5)
        self.assertEqual([r["skill"] for r in rows], ["B", "A"])


class TestIntros(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_match_company_tiers(self):
        for a, b, want in [("GE HealthCare", "GE Healthcare", "exact"), ("Acme GmbH", "Acme", "exact"),
                           ("Go Daddy", "GoDaddy", "exact"), ("Siemens", "Siemens Software", "strong"),
                           ("Booking.com B.V.", "Booking", "strong"), ("Adyen N.V.", "Adyen", "strong"),
                           ("Epic Systems", "Epic Games", "weak"),
                           ("Loop", "Loopio", None), ("Acme", "Globex", None)]:
            with self.subTest(a=a, b=b):
                self.assertEqual(jh.match_company(a, b), want)

    def test_read_connections_skips_preamble_and_email(self):
        csv_path = self.root / "Connections.csv"
        csv_path.write_text(
            "Notes:\n"
            '"When exporting your connection data, you may notice that some of the email addresses are missing, so ..."\n'
            "\n"
            "First Name,Last Name,URL,Email Address,Company,Position,Connected On\n"
            "Jane,Doe,https://www.linkedin.com/in/jane,jane@x.io,Acme GmbH,Engineering Manager,01 Dec 2026\n"
            "Bob,Roe,https://www.linkedin.com/in/bob,,,Founder,02 Dec 2026\n", encoding="utf-8")
        people = jh.read_connections(csv_path)
        self.assertEqual(people, [{"name": "Jane Doe", "company": "Acme GmbH", "position": "Engineering Manager",
                                   "url": "https://www.linkedin.com/in/jane"}])
        self.assertFalse(any("jane@x.io" in v for p in people for v in p.values()))

    def test_read_connections_without_header_raises(self):
        csv_path = self.root / "bad.csv"
        csv_path.write_text("a,b\n1,2\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "First Name"):
            jh.read_connections(csv_path)

    def test_intro_targets_order_and_closed(self):
        apps = self.root / "applications"
        app_note(apps, "2026-11-20-acme", company="Acme", status="sent")
        app_note(apps, "2026-11-21-initech", company="Initech", status="rejected")
        rows = [{"company": "Globex", "bucket": "ready"}, {"company": "Acme GmbH", "bucket": "ready"}]
        app_note(apps, "2026-11-22-wikimedia", company="Wikimedia Foundation", status="sent")
        targets = jh.intro_targets(apps, {"ats": {"greenhouse": ["umbrella", "wikimedia"]}}, rows)
        self.assertEqual(targets, {"acme": ("Acme", "application: sent"), "globex": ("Globex", "backlog: ready"),
                                   "wikimediafoundation": ("Wikimedia Foundation", "application: sent"),
                                   "umbrella": ("umbrella", "watchlist: greenhouse")})

    def test_join_hides_weak_unless_asked(self):
        people = [{"name": "Jane Doe", "company": "Epic Games", "position": "", "url": "u1"},
                  {"name": "Ann Lee", "company": "Acme GmbH", "position": "CTO", "url": "u2"}]
        targets = {"epicsystems": ("Epic Systems", "backlog: ready"), "acme": ("Acme", "application: sent")}
        rows = jh.join_intros(people, targets)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["name"], r["tier"], r["company"], r["company_seen"]),
                         ("Ann Lee", "exact", "Acme", "Acme GmbH"))
        asked = jh.join_intros(people, targets, weak=True)
        self.assertEqual(len(asked), 2)
        self.assertEqual(asked[0]["company"], "Acme")

    def test_render_intros_lists_contacts_and_search_links(self):
        people = [{"name": "Ann Lee", "company": "Acme GmbH", "position": "CTO", "url": "u2"}]
        targets = {"epicsystems": ("Epic Systems", "backlog: ready"), "acme": ("Acme", "application: sent")}
        rows = jh.join_intros(people, targets)
        md = jh.render_intros(rows, targets, 2, TODAY)
        self.assertIn("## Acme · application: sent", md)
        self.assertIn('Ann Lee, CTO · works at "Acme GmbH" (exact)', md)
        self.assertIn("## No first-degree contact", md)
        self.assertIn("Epic Systems · backlog: ready", md)
        self.assertIn("keywords=Epic%20Systems&network=%5B%22S%22%5D", md)
        self.assertNotIn("watchlist", md.split("## No first-degree contact", 1)[1])

    def test_intros_cli(self):
        hunt, state = self.root / "hunt", self.root / "state"
        hunt.mkdir()
        state.mkdir()
        app_note(hunt / "applications", "2026-11-20-acme-x", company="Acme", status="sent")
        (hunt / "sources.toml").write_text('[ats]\ngreenhouse = ["globex"]\n', encoding="utf-8")
        csv_path = self.root / "Connections.csv"
        csv_path.write_text("First Name,Last Name,URL,Email Address,Company,Position,Connected On\n"
                            "Ann,Lee,u2,,Acme Inc,CTO,x\n"
                            "Jo,Ko,u3,,Globex,Recruiter,x\n", encoding="utf-8")
        cfg = self.root / "config.toml"
        cfg.write_text(f'hunt_dir = "{hunt}"\n'
                       "[goal]\nstart = 2026-11-01\ndeadline = 2026-12-31\nper_week = 15\n", encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = jh.main(["--config", str(cfg), "intros", "--csv", str(csv_path), "--state", str(state),
                          "--date", "2026-12-01"])
        self.assertEqual(rc, 0)
        self.assertTrue(out.getvalue().splitlines()[-1].startswith("INTROS 2 contacts at 2 companies"))
        self.assertIn("Ann Lee, CTO", (hunt / "market" / "intros.md").read_text(encoding="utf-8"))
        with contextlib.redirect_stderr(io.StringIO()):
            rc = jh.main(["--config", str(cfg), "intros", "--state", str(state), "--date", "2026-12-01"])
        self.assertEqual(rc, 1)
        missing = self.root / "gone" / "Connections.csv"
        cfg.write_text(f'hunt_dir = "{hunt}"\nlinkedin_connections = "{missing}"\n'
                       "[goal]\nstart = 2026-11-01\ndeadline = 2026-12-31\nper_week = 15\n", encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = jh.main(["--config", str(cfg), "intros", "--state", str(state), "--date", "2026-12-01"])
        self.assertEqual(rc, 1)
        self.assertEqual(len(err.getvalue().splitlines()), 1)
        self.assertTrue(err.getvalue().startswith(f"jobhunt: LinkedIn export not found: {missing}"))


class TestSecrets(unittest.TestCase):
    def test_secret_env_first(self):
        def boom(*a, **kw):
            raise AssertionError("the keychain must not be read when the env var is set")
        with unittest.mock.patch.dict(os.environ, {"JOBHUNT_ADZUNA_APP_ID": "envid"}), \
                unittest.mock.patch.object(jh.subprocess, "run", boom):
            self.assertEqual(jh.secret("adzuna_app_id"), "envid")

    def test_secret_keychain_and_missing(self):
        ok = unittest.mock.Mock(return_value=subprocess.CompletedProcess([], 0, stdout="kcid\n", stderr=""))
        code = unittest.mock.Mock(return_value=subprocess.CompletedProcess([], 44, stdout="", stderr="boom"))
        with unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("JOBHUNT_ADZUNA_APP_ID", None)
            with unittest.mock.patch.object(jh.subprocess, "run", ok):
                self.assertEqual(jh.secret("adzuna_app_id"), "kcid")
            with unittest.mock.patch.object(jh.subprocess, "run", code):
                self.assertIsNone(jh.secret("adzuna_app_id"))
            with unittest.mock.patch.object(jh.subprocess, "run", side_effect=FileNotFoundError):
                self.assertIsNone(jh.secret("adzuna_app_id"))

    def test_run_redacts_keys_from_errors(self):
        url = ("timed out: https://api.adzuna.com/v1/api/jobs/nl/search/1"
               "?app_id=ID123&app_key=KEY456&what=x")

        def broken(c, g):
            raise OSError(url)
        with tempfile.TemporaryDirectory() as d:
            state = Path(d)
            summary = jh.run(CFG, state, TODAY, get=None, sources={"adzuna": broken})
            err = summary["sources"]["adzuna"]["error"]
            self.assertIn("app_id=REDACTED", err)
            self.assertIn("app_key=REDACTED", err)
            runs = (state / "runs.jsonl").read_text()
            self.assertNotIn("ID123", runs)
            self.assertNotIn("KEY456", runs)


class TestAdzuna(unittest.TestCase):
    def cfg(self, **boards):
        return {**CFG, "boards": {**CFG["boards"], "adzuna_queries": ["php"], "adzuna_country": "nl", **boards}}

    def test_maps_results_and_pages(self):
        def row(i, **kw):
            r = {"id": f"a{i}", "title": f"Backend {i}", "company": {"display_name": "Acme"},
                 "location": {"display_name": "Amsterdam, Noord-Holland"}, "redirect_url": f"https://adzuna.nl/{i}",
                 "created": "2026-10-30T10:00:00Z", "description": "<p>We use PHP.</p>"}
            r.update(kw)
            return r
        first = row(1, title="Senior <strong>PHP</strong> Developer", salary_min=60000, salary_max=72000,
                    salary_is_predicted="1", contract_type="permanent", contract_time="full_time",
                    category={"label": "IT Jobs"})
        page1 = {"results": [first] + [row(i) for i in range(2, 51)]}
        page2 = {"results": [row(51), row(52)]}
        get = FakeGet({"/search/1?": page1, "/search/2?": page2})
        with unittest.mock.patch.dict(os.environ, {"JOBHUNT_ADZUNA_APP_ID": "fakeid",
                                                   "JOBHUNT_ADZUNA_APP_KEY": "fakekey"}):
            jobs = jh.src_adzuna(self.cfg(), get)
        self.assertEqual(len(jobs), 52)
        j = jobs[0]
        self.assertEqual(j["id"], "adzuna:a1")
        self.assertEqual(j["title"], "Senior PHP Developer")
        self.assertEqual(j["location"], "Amsterdam, Noord-Holland, Netherlands")
        self.assertTrue(j["salary"].endswith("(estimate)"))
        self.assertIsNone(j["salary_min_usd"], "an estimate must not be compared against the USD floor")
        self.assertIs(j["snippet"], True)
        self.assertIn("what=php", get.calls[0])
        self.assertIn("results_per_page=50", get.calls[0])
        self.assertIn("sort_by=date", get.calls[0])

    def test_stops_after_short_page_and_dedupes_ids(self):
        rows = [{"id": str(i), "title": "Backend Engineer", "redirect_url": f"https://adzuna.nl/{i}"}
                for i in (1, 2, 3)]
        get = FakeGet({"/search/1?": {"results": rows}})
        with unittest.mock.patch.dict(os.environ, {"JOBHUNT_ADZUNA_APP_ID": "fakeid",
                                                   "JOBHUNT_ADZUNA_APP_KEY": "fakekey"}):
            jobs = jh.src_adzuna(self.cfg(adzuna_queries=["php", "node"]), get)
        self.assertEqual([j["id"] for j in jobs], ["adzuna:1", "adzuna:2", "adzuna:3"])
        self.assertEqual(len(get.calls), 2, "a short first page ends each query")

    def test_weekdays_limit_calls(self):
        get = FakeGet({"/search/1?": {"results": []}})
        with unittest.mock.patch.dict(os.environ, {"JOBHUNT_ADZUNA_APP_ID": "fakeid",
                                                   "JOBHUNT_ADZUNA_APP_KEY": "fakekey"}):
            with unittest.mock.patch.object(jh, "weekday", return_value="tue"):
                self.assertEqual(jh.src_adzuna(self.cfg(adzuna_weekdays=["mon"]), get), [])
                self.assertEqual(get.calls, [], "no API call on a day that isn't listed")
            with unittest.mock.patch.object(jh, "weekday", return_value="mon"):
                jh.src_adzuna(self.cfg(adzuna_weekdays=["Mon"]), get)
        self.assertEqual(len(get.calls), 1)

    def test_missing_key_raises_without_requests(self):
        get = FakeGet({})
        with unittest.mock.patch.object(jh, "secret", return_value=None):
            with self.assertRaises(RuntimeError) as cm:
                jh.src_adzuna(self.cfg(), get)
        self.assertIn("SETUP.md", str(cm.exception))
        self.assertEqual(get.calls, [])


class TestYC(unittest.TestCase):
    def test_parse_yc_title(self):
        for title, want in [
            ("Acme (YC W24) Is Hiring a Senior Backend Engineer",
             {"company": "Acme", "batch": "YC W24", "role": "Senior Backend Engineer", "place": ""}),
            ("Foo Labs (YC S21) is hiring engineers in London",
             {"company": "Foo Labs", "batch": "YC S21", "role": "engineers", "place": "London"}),
            ("Bar (YC W24) Is Hiring Founding Engineers (Remote)",
             {"company": "Bar", "batch": "YC W24", "role": "Founding Engineers", "place": "Remote"}),
            ("Baz (YC S19) – Staff Engineer",
             {"company": "Baz", "batch": "YC S19", "role": "Staff Engineer", "place": ""}),
            ("We're hiring", {"company": "", "batch": "", "role": "We're hiring", "place": ""}),
        ]:
            with self.subTest(title=title):
                self.assertEqual(jh.parse_yc_title(title), want)

    def test_src_yc_maps_items_and_skips_dead(self):
        get = FakeGet({
            "jobstories.json": [1, 2, 3],
            "/item/1.json": {"id": 1, "type": "job", "title": "Acme (YC W24) Is Hiring a Backend Engineer",
                             "url": "https://acme.example/jobs/1", "time": 1793485525,
                             "text": "<p>We use Node. Remote in Europe.</p>"},
            "/item/2.json": {"id": 2, "type": "job", "dead": True, "title": "Dead (YC W24) Is Hiring"},
            "/item/3.json": None,
        })
        with unittest.mock.patch.object(jh, "YC_PAUSE_S", 0):
            jobs = jh.src_yc(CFG, get)
        self.assertEqual([j["id"] for j in jobs], ["yc:1"])
        j = jobs[0]
        self.assertEqual(j["company"], "Acme")
        self.assertEqual(j["title"], "Backend Engineer")
        self.assertEqual(j["tags"], ["YC W24"])
        self.assertEqual(j["description"], "We use Node. Remote in Europe.")

    def test_src_yc_fetches_page_only_when_robots_allow(self):
        job_url = "https://www.ycombinator.com/companies/acme/jobs/abc-backend-engineer"
        item = {"id": 7, "type": "job", "title": "Acme (YC W24) Is Hiring a Backend Engineer", "url": job_url,
                "time": 1793485525}
        page = b"<html><body><p>Acme builds things.</p></body></html>"
        deny = b"User-agent: *\nDisallow: /companies/\n"
        allow = b"User-agent: *\nAllow: /\n"
        for robots, want_desc in ((deny, ""), (allow, "Acme builds things.")):
            with self.subTest(robots=robots):
                get = FakeGet({"jobstories.json": [7], "/item/7.json": item, "robots.txt": robots,
                               "abc-backend-engineer": page})
                with unittest.mock.patch.object(jh, "YC_PAUSE_S", 0):
                    jobs = jh.src_yc(CFG, get)
                self.assertEqual(jobs[0]["description"], want_desc)
                self.assertEqual(sum("abc-backend-engineer" in u for u in get.calls), 1 if robots is allow else 0)

    def test_yc_location_rule(self):
        self.assertEqual(jh.reject_reason(job(kind="yc", location="San Francisco", description="We use PHP."),
                                          CFG, TODAY), "location")
        self.assertIsNone(jh.reject_reason(job(kind="yc", location="San Francisco",
                                               description="We use PHP. Relocation offered."), CFG, TODAY))

    def test_yc_title_only_post_reaches_triage_as_snippet(self):
        # Most YC posts link off-site with no text: only the title filter can judge them.
        get = FakeGet({"jobstories.json": [9], "/item/9.json": {
            "id": 9, "type": "job", "title": "Autostep (YC P26) Is Hiring – AI/Software Engineering Contractor",
            "url": "https://jobs.dover.com/autostep/1", "time": 1793485525}})
        with unittest.mock.patch.object(jh, "YC_PAUSE_S", 0):
            j = jh.src_yc(CFG, get)[0]
        self.assertTrue(j["snippet"])
        self.assertIsNone(jh.reject_reason(j, CFG, TODAY))
        self.assertEqual(jh.reject_reason({**j, "title": "Product Designer"}, CFG, TODAY), "title")


class TestLiveness(unittest.TestCase):
    def test_greenhouse_200_open_404_closed(self):
        jid, url = "greenhouse:acme:123", "https://boards.greenhouse.io/acme/jobs/123"
        api = "boards-api.greenhouse.io/v1/boards/acme/jobs/123"
        self.assertEqual(jh.liveness(jid, url, FakeGet({api: b"{}"})), ("open", "greenhouse API lists it"))
        gone = urllib.error.HTTPError(url, 404, "x", {}, None)
        self.assertEqual(jh.liveness(jid, url, FakeGet({api: gone})), ("closed", "HTTP 404"))

    def test_lever_uses_per_job_api(self):
        get = FakeGet({"api.lever.co/v0/postings/gamma/abc-1": b"{}"})
        self.assertEqual(jh.liveness("lever:gamma:abc-1", "https://jobs.lever.co/gamma/abc-1", get),
                         ("open", "lever API lists it"))
        self.assertEqual(get.calls, ["https://api.lever.co/v0/postings/gamma/abc-1"])

    def test_ashby_and_workable_board_membership(self):
        get = FakeGet({"api.ashbyhq.com/posting-api/job-board/beta": {"jobs": [{"id": "j1"}]},
                       "apply.workable.com/api/v1/widget/accounts/etg": {"jobs": [{"shortcode": "AB12"}]}})
        self.assertEqual(jh.liveness("ashby:beta:j1", "", get), ("open", "on the ashby board"))
        self.assertEqual(jh.liveness("ashby:beta:j2", "", get), ("closed", "gone from the ashby board"))
        self.assertEqual(jh.liveness("workable:etg:AB12", "", get), ("open", "on the workable board"))
        self.assertEqual(jh.liveness("workable:etg:ZZ99", "", get), ("closed", "gone from the workable board"))
        empty = FakeGet({"api.ashbyhq.com": {}})
        self.assertEqual(jh.liveness("ashby:beta:j1", "", empty), ("unknown", "the ashby board lists no jobs"))

    def test_page_closure_text_and_guards(self):
        url = "https://himalayas.app/x"
        for body, want in [("<p>This job is no longer available.</p>", "closed"),
                           ("<p>This position has been filled</p>", "closed"),
                           ("<p>We are no longer open to relocation.</p>", "unknown"),
                           ("<p>No longer accepting applications from agencies.</p>", "unknown"),
                           ("<p>Build closed-loop control. The role is closed-loop.</p>", "unknown"),
                           ("<p>Apply now</p>", "unknown")]:
            with self.subTest(body=body):
                got = jh.liveness("himalayas:x", url, FakeGet({url: body.encode()}))
                self.assertEqual(got[0], want)
                if "no longer available" in body:
                    self.assertIn("no longer available", got[1])

    def test_hh_page_state_beats_its_string_bundle(self):
        url = "https://tbilisi.headhunter.ge/vacancy/1"
        bundle = '<div>{&#34;applicant.discardReason.VACANCY_CLOSED&#34;:&#34;Отказ: вакансия закрыта&#34;}</div>'
        for flag, want in [("false", ("open", "page state: not archived")), ("true", ("closed", "page state: archived"))]:
            with self.subTest(flag=flag):
                body = bundle + f'<template>{{&#34;status&#34;:{{&#34;archived&#34;:{flag},&#34;disabled&#34;:false}}}}</template>'
                self.assertEqual(jh.liveness("headhunter:1", url, FakeGet({url: body.encode()})), want)

    def test_errors_are_unknown_except_404_410(self):
        url = "https://himalayas.app/x"
        gone = urllib.error.HTTPError(url, 410, "x", {}, None)
        self.assertEqual(jh.liveness("himalayas:x", url, FakeGet({url: gone})), ("closed", "HTTP 410"))
        denied = urllib.error.HTTPError(url, 403, "x", {}, None)
        self.assertEqual(jh.liveness("himalayas:x", url, FakeGet({url: denied})), ("unknown", "HTTP 403"))
        got = jh.liveness("himalayas:x", url, FakeGet({url: TimeoutError("slow")}))
        self.assertEqual(got[0], "unknown")
        self.assertIn("slow", got[1])

    def test_live_cli_dismisses_closed_scored_listing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state, hunt, cfg = root / "state", root / "hunt", root / "config.toml"
            hunt.mkdir()
            write_scored(state, "2026-12-01", [answer(id="greenhouse:acme:1",
                                                      url="https://boards.greenhouse.io/acme/jobs/1")])
            cfg.write_text(f'hunt_dir = "{hunt}"\n'
                           "[goal]\nstart = 2026-11-01\ndeadline = 2026-12-31\nper_week = 15\n", encoding="utf-8")
            gone = urllib.error.HTTPError("u", 404, "x", {}, None)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), \
                    unittest.mock.patch.object(jh, "http_get", FakeGet({"boards-api.greenhouse.io": gone})):
                rc = jh.main(["--config", str(cfg), "live", "greenhouse:acme:1", "nonsense",
                              "--state", str(state), "--dismiss", "--date", "2026-12-02"])
            lines = out.getvalue().splitlines()
            self.assertEqual(rc, 0)
            self.assertIn("closed\tHTTP 404\tgreenhouse:acme:1", lines)
            self.assertIn("unknown\tnot a scored id or URL\tnonsense", lines)
            self.assertEqual(lines[-1], "LIVE 0 open · 1 closed · 1 unknown · 1 dismissed")
            self.assertEqual(json.loads((state / "scored" / "2026-12-02.jsonl").read_text(encoding="utf-8")),
                             {"id": "greenhouse:acme:1", "dismissed": "2026-12-02",
                              "reason": "closed: HTTP 404"})
            self.assertEqual(jh.load_scored(state)[0]["greenhouse:acme:1"]["dismissed"], dt.date(2026, 12, 2))


IND_PAGE = """<table><thead><tr><th scope="col">Organisation</th>
<th scope="col">KVK (Chamber of Commerce) number</th></tr></thead><tbody>
<tr><th scope="row">Adyen N.V.</th><td>34259528</td></tr>
<tr><th scope="row">Adyen Netherlands B.V.</th><td>34156015</td></tr>
<tr><th scope="row">Booking.com B.V.</th><td>31047344</td></tr>
<tr><th scope="row">Booking Experts B.V.</th><td>11111111</td></tr>
<tr><th scope="row">A&amp;S System Integrators B.V.</th><td>22222222</td></tr>
</tbody></table><p>The overview was last updated on 1 December 2026.</p>"""


class TestSponsor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name) / "state"

    def tearDown(self):
        self.tmp.cleanup()

    def test_parse_register_rows_and_date(self):
        rows, updated = jh.parse_ind_register(IND_PAGE)
        self.assertEqual(len(rows), 5)
        self.assertIn(("A&S System Integrators B.V.", "22222222"), rows)
        self.assertEqual(updated, "1 December 2026")

    def test_verdicts(self):
        register, _ = jh.parse_ind_register(IND_PAGE)
        verdict, matches = jh.sponsor_verdict("Adyen", register)
        self.assertEqual(verdict, "listed")
        self.assertIn("Adyen N.V. (KvK 34259528)", matches)
        # "Adyen Netherlands B.V." adds a distinctive word the query lacks: weak, so not a listed match.
        self.assertEqual(jh.sponsor_verdict("Adyen Netherlands", register),
                         ("listed", ["Adyen Netherlands B.V. (KvK 34156015)"]))
        self.assertEqual(jh.sponsor_verdict("Booking.com", register), ("listed", ["Booking.com B.V. (KvK 31047344)"]))
        self.assertEqual(jh.sponsor_verdict("Booking Rooms", register),
                         ("check", ["Booking.com B.V. (KvK 31047344)", "Booking Experts B.V. (KvK 11111111)"]))
        self.assertEqual(jh.sponsor_verdict("Polarsteps", register), ("not found", []))

    def test_cache_used_until_31_days_then_refetched(self):
        get = FakeGet({"ind.nl": IND_PAGE.encode()})
        rows, updated = jh.load_ind_register(self.state, dt.date(2026, 12, 1), get)
        self.assertEqual((len(rows), updated), (5, "1 December 2026"))
        self.assertTrue((self.state / "sponsor" / "nl-ind.tsv").exists())
        self.assertEqual(len(get.calls), 1)
        jh.load_ind_register(self.state, dt.date(2026, 12, 20), get)
        self.assertEqual(len(get.calls), 1)
        jh.load_ind_register(self.state, dt.date(2027, 1, 5), get)
        self.assertEqual(len(get.calls), 2)
        with self.assertRaisesRegex(ValueError, "layout changed"):
            jh.load_ind_register(Path(self.tmp.name) / "empty", dt.date(2027, 2, 1),
                                 FakeGet({"ind.nl": b"<html>moved</html>"}))

    def test_sponsor_cli(self):
        hunt = Path(self.tmp.name) / "hunt"
        hunt.mkdir()
        cfg = Path(self.tmp.name) / "config.toml"
        cfg.write_text(f'hunt_dir = "{hunt}"\n'
                       "[goal]\nstart = 2026-11-01\ndeadline = 2026-12-31\nper_week = 15\n", encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                unittest.mock.patch.object(jh, "http_get", lambda url: IND_PAGE.encode()):
            rc = jh.main(["--config", str(cfg), "sponsor", "Adyen", "Polarsteps",
                          "--state", str(self.state), "--date", "2026-12-11"])
        lines = out.getvalue().splitlines()
        self.assertEqual(rc, 0)
        self.assertTrue(any(line.startswith("Adyen\tlisted\t") for line in lines), lines)
        self.assertIn("Polarsteps\tnot found\tunconfirmed: it may hire under another legal name", lines)
        self.assertEqual(lines[-1], "SPONSOR IND register updated 1 December 2026, 5 sponsors")


class TestPage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cfg = self.root / "config.toml"
        self.cfg.write_text(f'hunt_dir = "{self.root / "hunt"}"\n'
                            "[goal]\nstart = 2026-11-01\ndeadline = 2026-12-31\nper_week = 5\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_fetch_page_strips_html_and_honors_limit(self):
        html_doc = b"<html><head><style>body{}</style><script>alert(1)</script></head><body><h1>Role</h1><p>Use Python &amp; Go.</p></body></html>"
        get = FakeGet({"example.com/job": html_doc})
        self.assertEqual(jh.fetch_page("https://example.com/job", get, limit=100), "Role\nUse Python & Go.")
        self.assertEqual(jh.fetch_page("https://example.com/job", get, limit=8), "Role\nUse")

    def test_fetch_page_rejects_non_http_urls(self):
        get = FakeGet({})
        for bad in ("file:///etc/passwd", "ftp://example.com/a", "not-a-url", "https:///no-host"):
            with self.assertRaisesRegex(ValueError, "http"):
                jh.fetch_page(bad, get)
        self.assertEqual(get.calls, [])

    def test_page_cli_prints_text_and_handles_errors(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                unittest.mock.patch.object(jh, "http_get", lambda url: b"<p>Senior Backend</p>"):
            rc = jh.main(["--config", str(self.cfg), "page", "https://example.com/jobs/1"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue().strip(), "Senior Backend")

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = jh.main(["--config", str(self.cfg), "page", "file:///etc/passwd"])
        self.assertEqual(rc, 1)
        self.assertIn("http", err.getvalue())

        def boom(url):
            raise urllib.error.URLError(f"boom {url}")

        err = io.StringIO()
        with contextlib.redirect_stderr(err), unittest.mock.patch.object(jh, "http_get", boom):
            rc = jh.main(["--config", str(self.cfg), "page", "https://example.com/j?app_key=secret123"])
        self.assertEqual(rc, 1)
        self.assertNotIn("secret123", err.getvalue())
        self.assertIn("REDACTED", err.getvalue())


if __name__ == "__main__":
    unittest.main()
