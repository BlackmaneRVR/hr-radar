"""Offline end-to-end test: realistic API payloads for each source, mocked network.
Run:  python -m pytest -q tests   (or  python tests/test_radar.py)"""
import json, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from jobradar import sources, pipeline
from jobradar.match import Matcher

NOW = datetime.now(timezone.utc)
ago = lambda h: (NOW - timedelta(hours=h)).isoformat()
LONG = "Partner with founders and leaders on organisation design, workforce planning, total rewards, salary bands, performance management, talent reviews, succession planning, leadership development and coaching, employee relations. "

PAYLOADS = {
 "boards-api.greenhouse.io/v1/boards/acme": {"jobs": [
   {"id": 1, "title": "Director, People Business Partner", "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/1",
    "location": {"name": "Remote - Global"}, "first_published": ago(3), "departments": [{"name": "People"}],
    "content": "&lt;p&gt;" + LONG + " You will work European hours (CET).&lt;/p&gt;"},
   {"id": 2, "title": "Senior Recruiter", "absolute_url": "https://x/2", "location": {"name": "Remote"}, "updated_at": ago(5), "content": "recruit"},
   {"id": 3, "title": "Head of Talent Acquisition", "absolute_url": "https://x/3", "location": {"name": "Remote"}, "updated_at": ago(5), "content": "TA"},
   {"id": 4, "title": "HR Business Partner", "absolute_url": "https://x/4", "location": {"name": "Remote - US"}, "updated_at": ago(2), "content": LONG},
   {"id": 5, "title": "Senior Software Engineer, HR Tech", "absolute_url": "https://x/5", "location": {"name": "Remote"}, "updated_at": ago(2), "content": "code"},
   {"id": 6, "title": "People Partner", "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/6", "location": {"name": "Remote - India"}, "updated_at": ago(30), "content": LONG + " IST hours."},
   {"id": 7, "title": "Senior HR Business Partner", "absolute_url": "https://x/7", "location": {"name": "Remote"}, "updated_at": ago(2),
    "content": LONG + " Candidates must be authorized to work in the US."},
 ]},
 "api.lever.co/v0/postings/globex": [
   {"id": "a", "text": "Senior HRBP", "applyUrl": "https://jobs.lever.co/globex/a/apply", "workplaceType": "remote",
    "categories": {"location": "Remote - APAC", "team": "People"}, "descriptionPlain": LONG, "createdAt": int((NOW - timedelta(hours=8)).timestamp() * 1000)},
   {"id": "b", "text": "People Operations Manager", "hostedUrl": "https://jobs.lever.co/globex/b", "workplaceType": "on-site",
    "categories": {"location": "Berlin, Germany"}, "descriptionPlain": "Run people ops. We offer relocation support and visa sponsorship.", "createdAt": int((NOW - timedelta(days=3)).timestamp() * 1000)},
   {"id": "c", "text": "HR Business Partner", "hostedUrl": "https://jobs.lever.co/globex/c", "workplaceType": "on-site",
    "categories": {"location": "Tokyo, Japan"}, "descriptionPlain": LONG, "createdAt": int((NOW - timedelta(days=4)).timestamp() * 1000)},
 ],
 "api.ashbyhq.com/posting-api/job-board/initech": {"jobs": [
   {"id": "h1", "title": "Head of People", "location": "Remote", "isRemote": True, "isListed": True, "publishedAt": ago(1),
    "jobUrl": "https://jobs.ashbyhq.com/initech/h1", "descriptionPlain": "Series A, 40 people. Be our first People hire. Work from anywhere, overlap with CET. " + LONG,
    "compensation": {"compensationTierSummary": "$140K – $170K"}},
   {"id": "h2", "title": "VP, People", "location": "Remote (EMEA)", "isRemote": True, "publishedAt": ago(20),
    "jobUrl": "https://jobs.ashbyhq.com/initech/h2", "descriptionPlain": LONG},
 ]},
 "remotive.com": {"jobs": [
   {"id": 11, "url": "https://remotive.com/11", "title": "Director of HR", "company_name": "Umbrella", "candidate_required_location": "Worldwide",
    "publication_date": ago(6), "description": LONG + " Must overlap PST hours."},
   {"id": 12, "url": "https://remotive.com/12", "title": "HR Coordinator", "company_name": "Umbrella", "candidate_required_location": "Worldwide", "publication_date": ago(6), "description": "admin"},
   {"id": 13, "url": "https://remotive.com/13", "title": "Director, People Business Partner", "company_name": "Acme", "candidate_required_location": "Worldwide", "publication_date": ago(3), "description": "short copy"},
 ]},
 "workingnomads.com": [
   {"url": "https://www.workingnomads.com/jobs/x", "title": "Senior Manager, Total Rewards", "company_name": "Hooli", "location": "Anywhere",
    "pub_date": ago(10), "description": LONG, "category_name": "Human Resources"}],
 "arbeitnow.com": {"data": [
   {"slug": "hrbp-munich", "company_name": "Stark GmbH", "title": "Senior HR Business Partner (m/w/d)", "location": "Munich", "remote": False,
    "visa_sponsorship": True, "url": "https://www.arbeitnow.com/jobs/hrbp-munich", "description": LONG, "created_at": int((NOW - timedelta(days=2)).timestamp())}],
  "links": {"next": None}},
 "himalayas.app": {"jobs": [
   {"title": "Chief People Officer", "companyName": "Wayne Labs", "locationRestrictions": [], "applicationLink": "https://wayne.example/apply",
    "guid": "w1", "pubDate": int((NOW - timedelta(hours=30)).timestamp()), "description": "Seed-stage. " + LONG}]},
 "weworkremotely.com": b"""<?xml version="1.0"?><rss><channel>
   <item><title>Pied Piper: Senior People Partner</title><region>Anywhere in the World</region>
   <link>https://weworkremotely.com/pp</link><guid>pp</guid><pubDate>%s</pubDate>
   <description>&lt;p&gt;%s Asia hours friendly.&lt;/p&gt;</description></item></channel></rss>""",
}

class Resp:
    def __init__(self, obj): self.obj = obj
    def json(self): return self.obj
    @property
    def content(self): return self.obj if isinstance(self.obj, bytes) else json.dumps(self.obj).encode()

def fake_get(url, **kw):
    for k, v in PAYLOADS.items():
        if k in url:
            if isinstance(v, bytes):
                v = v % (NOW.strftime("%a, %d %b %Y %H:%M:%S +0000").encode(), LONG.encode())
            return Resp(v)
    raise sources.BoardError("404 " + url)

def collect():
    jobs = []
    with mock.patch.object(sources, "_get", fake_get):
        jobs += sources.greenhouse({"name": "Acme", "slug": "acme"})
        jobs += sources.lever({"name": "Globex", "slug": "globex"})
        jobs += sources.ashby({"name": "Initech", "slug": "initech"})
        jobs += sources.remotive({"name": "Remotive", "url": "https://remotive.com/api"})
        jobs += sources.workingnomads({"name": "Working Nomads", "url": "https://www.workingnomads.com/api/exposed_jobs/"})
        jobs += sources.arbeitnow({"name": "Arbeitnow", "url": "https://www.arbeitnow.com/api"})
        jobs += sources.himalayas({"name": "Himalayas", "url": "https://himalayas.app/jobs/api"})
        jobs += sources.rss({"name": "WWR", "url": "https://weworkremotely.com/remote-jobs.rss"})
    return jobs

def scored():
    profile, resume = pipeline.load_profile()
    m = Matcher(profile, resume)
    return {(j["title"] if j["company"]!="Globex" or j["title"]!="HR Business Partner" else "HRBP Tokyo"): j for j in pipeline.evaluate(collect(), m, {"Initech": "early"}, profile)}

def test_parsers():
    jobs = collect()
    assert len(jobs) == 19 and all(j["title"] and j["url"] for j in jobs)

def test_filters_and_lanes():
    s = scored()
    for gone in ["Senior Recruiter", "Head of Talent Acquisition", "HR Business Partner", "Senior Software Engineer, HR Tech",
                 "HR Coordinator", "Senior HR Business Partner"]:
        assert gone not in s, gone                      # recruiting, US-only, engineering, junior, US-authorisation
    assert s["Director, People Business Partner"]["lane"] == "global"
    assert s["Director, People Business Partner"]["source"] == "greenhouse"     # deduped against Remotive copy
    assert s["Senior HRBP"]["lane"] == "global"
    assert s["HRBP Tokyo"]["lane"] == "relocation-unconfirmed"
    assert s["People Operations Manager"]["lane"] == "relocation"
    assert s["VP, People"]["lane"] == "emea-check"
    assert s["Senior HR Business Partner (m/w/d)"]["lane"] == "relocation"
    assert s["Head of People"]["stage"] == "early" and s["Chief People Officer"]["stage"] == "early"
    assert "us" in s["Director of HR"]["shifts"]

def test_ranking():
    s = scored()
    top = sorted(s.values(), key=lambda j: -j["score"])
    assert top[0]["lane"] == "global" and top[0]["score"] >= 75
    assert s["Director, People Business Partner"]["score"] > s["Director of HR"]["score"]   # EMEA beats US hours
    assert s["Head of People"]["score"] > s["VP, People"]["score"]                           # open-to-India beats EMEA-check

# ── company fit + pre-apply checks ───────────────────────────
from jobradar import checks

def test_company_band_and_fit():
    fitcfg = pipeline.load_profile()[0]["fit"]
    assert checks.company_band("We are a team of 85 people, Series A.")[0] == "early"
    assert checks.company_band("Over 12,000 employees worldwide")[0] == "enterprise"
    assert checks.company_band("NYSE-listed")[0] == "enterprise"
    assert checks.company_band("We just raised our Series B")[0] == "growth"
    assert checks.company_band("nothing here")[0] == "unknown"
    assert checks.company_band("", "early")[0] == "early"
    lvl, share, note = checks.fit("Director, People Business Partner", "enterprise", fitcfg)
    assert lvl == "director" and note                    # stretch at enterprise
    assert checks.fit("Head of People", "early", fitcfg)[2] is None
    assert checks.fit("HR Manager", "growth", fitcfg)[2]      # under her level

def test_pay_hide_line():
    cfg = pipeline.load_profile()[0]["checks"]
    assert checks.pay_of({"description": "CTC ₹35 - 45 LPA"}, cfg)["hide"] is True        # whole range under ₹50L
    assert checks.pay_of({"description": "CTC ₹45 - 60 LPA"}, cfg)["hide"] is False       # top clears ₹50L: shown, orange
    assert checks.pay_of({"description": "CTC ₹45 - 60 LPA"}, cfg)["meets"] is False
    assert checks.pay_of({"description": "$70K - $95K"}, cfg)["meets"] is True             # top meets $75K: green
    assert checks.pay_of({"description": "$40K - $48K"}, cfg)["hide"] is True

def test_pay_parse():
    assert checks.pay("Salary: $140K – $170K")["usd_low"] == 140000
    assert checks.pay("€95.000 - €120.000 per year")["usd_low"] == round(95000 * 1.08)
    assert checks.pay("CTC ₹45 - 60 LPA")["inr_lpa_low"] == 45
    assert checks.pay("We offer a $500 learning stipend") is None

def test_preapply():
    cfg = dict(pay_floor_usd_year=60000, pay_hide_below_usd_year=30000, ghost_after_days=30, recruiting_heavy_mentions=6)
    j = dict(id="x", lane="global", location="Remote", posted=NOW.isoformat(), band="early", band_note="", stretch=None,
             description="You will report directly to the CEO. Employed via Deel. Salary $90K - $120K. " + LONG)
    c, verdict = checks.preapply(j, cfg)
    states = {x["key"]: x["state"] for x in c}
    assert states == {"eligible": "pass", "level": "pass", "model": "pass", "pay": "pass", "scope": "pass", "reports": "pass", "fresh": "pass"} and verdict == "go"
    assert checks.preapply(dict(j, stretch="Below her level"), cfg)[1] == "check"
    assert checks.preapply(dict(j, lane="relocation-unconfirmed"), cfg)[1] == "check"
    j2 = dict(j, lane="emea-check", posted=(NOW - timedelta(days=50)).isoformat(),
              description="Independent contractor. $40K. " + "Own full-cycle recruiting, sourcing and the hiring plan. " * 3)
    c2, v2 = checks.preapply(j2, cfg)
    s2 = {x["key"]: x["state"] for x in c2}
    assert s2["model"] == "warn" and s2["pay"] == "warn" and s2["scope"] == "warn" and s2["fresh"] == "warn" and v2 == "check"
    # pay never fails a role; it only colours it
    assert all(c["state"] != "fail" for c in c2)


if __name__ == "__main__":
    test_parsers(); test_filters_and_lanes(); test_ranking(); test_company_band_and_fit(); test_pay_parse(); test_pay_hide_line(); test_preapply()
    for j in sorted(scored().values(), key=lambda j: -j["score"]):
        print(f'{j["score"]:3d}  {j["title"][:42]:42s} {j["company"][:12]:12s} {j["lane"]:24s} {j["parts"]}')
    print("all tests passed")

