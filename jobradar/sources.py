"""Collectors. Each returns a list of normalised job dicts:

    id, source, company, title, location, remote, url, description, posted, department

Every ATS here publishes its job board as public JSON/XML, so this is
polling, not scraping: no login, no browser, no terms broken.
"""
from __future__ import annotations

import html
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import requests

UA = {"User-Agent": "jobradar/1.0 (personal job search; contact via repo owner)"}
TIMEOUT = 25


class BoardError(Exception):
    """Raised when a board can't be read (bad slug, moved ATS, outage)."""


def _get(url, **kw):
    r = requests.get(url, headers=UA, timeout=TIMEOUT, **kw)
    if r.status_code == 404:
        raise BoardError(f"404 at {url}")
    r.raise_for_status()
    return r


def strip_html(s: str | None) -> str:
    if not s:
        return ""
    s = html.unescape(s)                      # greenhouse double-escapes
    s = re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\xa0]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n", s).strip()


def iso(v) -> str | None:
    """Best-effort timestamp -> ISO 8601 UTC."""
    if v in (None, ""):
        return None
    try:
        if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
            v = float(v)
            if v > 1e12:
                v /= 1000
            return datetime.fromtimestamp(v, tz=timezone.utc).isoformat()
        for fmt in ("%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z"):
            try:
                return datetime.strptime(v, fmt).astimezone(timezone.utc).isoformat()
            except ValueError:
                pass
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc).isoformat()
    except Exception:
        return None


def job(source, company, ext_id, title, location, url, description="", posted=None,
        remote=None, department="", **extra):
    d = dict(
        id=f"{source}:{company}:{ext_id}".lower().replace(" ", "-"),
        source=source, company=company, title=(title or "").strip(),
        location=(location or "").strip(), remote=remote, url=url,
        description=description or "", posted=iso(posted), department=department or "",
    )
    d.update(extra)
    return d


# ── ATS boards ────────────────────────────────────────────────

def greenhouse(c):
    data = _get(f"https://boards-api.greenhouse.io/v1/boards/{c['slug']}/jobs",
                params={"content": "true"}).json()
    out = []
    for j in data.get("jobs", []):
        loc = (j.get("location") or {}).get("name", "")
        offices = ", ".join(o.get("name", "") for o in j.get("offices") or [])
        out.append(job("greenhouse", c["name"], j["id"], j.get("title"),
                       loc or offices, j.get("absolute_url"),
                       strip_html(j.get("content")),
                       j.get("first_published") or j.get("updated_at"),
                       department=", ".join(d.get("name", "") for d in j.get("departments") or []),
                       ats="greenhouse"))
    return out


def lever(c):
    url = f"https://api.lever.co/v0/postings/{c['slug']}"
    try:
        data = _get(url, params={"mode": "json"}).json()
    except BoardError:                        # EU-hosted Lever tenants
        data = _get(url.replace("api.lever.co", "api.eu.lever.co"), params={"mode": "json"}).json()
    out = []
    for j in data:
        cat = j.get("categories") or {}
        locs = cat.get("allLocations") or [cat.get("location", "")]
        lists = "\n".join(f"{l.get('text','')}\n{strip_html(l.get('content'))}" for l in j.get("lists") or [])
        desc = "\n".join([j.get("descriptionPlain") or "", lists, j.get("additionalPlain") or ""])
        wt = (j.get("workplaceType") or "").lower()
        out.append(job("lever", c["name"], j["id"], j.get("text"), ", ".join(filter(None, locs)),
                       j.get("applyUrl") or j.get("hostedUrl"), desc, j.get("createdAt"),
                       remote=True if wt == "remote" else (False if wt in ("on-site", "onsite") else None),
                       department=cat.get("team", ""), ats="lever"))
    return out


def ashby(c):
    data = _get(f"https://api.ashbyhq.com/posting-api/job-board/{c['slug']}",
                params={"includeCompensation": "true"}).json()
    out = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location") or ""] + [s.get("location", "") for s in j.get("secondaryLocations") or []]
        wt = (j.get("workplaceType") or "").lower()
        out.append(job("ashby", c["name"], j.get("id"), j.get("title"), ", ".join(filter(None, locs)),
                       j.get("applyUrl") or j.get("jobUrl"),
                       j.get("descriptionPlain") or strip_html(j.get("descriptionHtml")),
                       j.get("publishedAt"),
                       remote=True if j.get("isRemote") or wt == "remote" else None,
                       department=j.get("department") or j.get("team") or "", ats="ashby",
                       compensation=((j.get("compensation") or {}).get("compensationTierSummary"))))
    return out


def workable(c):
    data = _get(f"https://apply.workable.com/api/v1/widget/accounts/{c['slug']}",
                params={"details": "true"}).json()
    out = []
    for j in data.get("jobs", []):
        locs = j.get("locations") or [{"city": j.get("city"), "country": j.get("country")}]
        loc = "; ".join(", ".join(filter(None, [l.get("city"), l.get("region"), l.get("country")])) for l in locs)
        out.append(job("workable", c["name"], j.get("shortcode"), j.get("title"), loc,
                       j.get("application_url") or j.get("url"), strip_html(j.get("description")),
                       j.get("published_on") or j.get("created_at"),
                       remote=bool(j.get("telecommuting")) or None,
                       department=j.get("department", ""), ats="workable"))
    return out


def smartrecruiters(c, title_ok=lambda t: True):
    out, offset = [], 0
    while True:
        data = _get(f"https://api.smartrecruiters.com/v1/companies/{c['slug']}/postings",
                    params={"limit": 100, "offset": offset}).json()
        rows = data.get("content", [])
        for j in rows:
            loc = j.get("location") or {}
            desc = ""
            if title_ok(j.get("name", "")):  # details cost a request each, so only for likely matches
                try:
                    d = _get(j["ref"]).json()
                    secs = (d.get("jobAd") or {}).get("sections") or {}
                    desc = "\n".join(strip_html((secs.get(k) or {}).get("text")) for k in
                                     ("companyDescription", "jobDescription", "qualifications", "additionalInformation"))
                except Exception:
                    pass
            out.append(job("smartrecruiters", c["name"], j["id"], j.get("name"),
                           loc.get("fullLocation") or ", ".join(filter(None, [loc.get("city"), loc.get("country")])),
                           f"https://jobs.smartrecruiters.com/{c['slug']}/{j['id']}", desc,
                           j.get("releasedDate"), remote=bool(loc.get("remote")) or None,
                           department=(j.get("department") or {}).get("label", ""), ats="smartrecruiters"))
        offset += len(rows)
        if not rows or offset >= data.get("totalFound", 0) or offset > 1000:
            return out


def recruitee(c):
    data = _get(f"https://{c['slug']}.recruitee.com/api/offers/").json()
    return [job("recruitee", c["name"], j.get("id"), j.get("title"),
                j.get("location") or ", ".join(filter(None, [j.get("city"), j.get("country")])),
                j.get("careers_apply_url") or j.get("careers_url"),
                strip_html((j.get("description") or "") + (j.get("requirements") or "")),
                j.get("published_at"), remote=bool(j.get("remote")) or None,
                department=j.get("department") or "", ats="recruitee")
            for j in data.get("offers", [])]


def personio(c):
    out = []
    for host in (f"https://{c['slug']}.jobs.personio.de/xml", f"https://{c['slug']}.jobs.personio.com/xml"):
        try:
            root = ET.fromstring(_get(host).content)
            break
        except Exception:
            root = None
    if root is None:
        raise BoardError(f"personio board not found for {c['slug']}")
    base = host.rsplit("/xml", 1)[0]
    for p in root.iter("position"):
        g = lambda tag: (p.findtext(tag) or "").strip()
        desc = "\n".join(strip_html(d.findtext("value")) for d in p.iter("jobDescription"))
        out.append(job("personio", c["name"], g("id"), g("name"), g("office"),
                       f"{base}/job/{g('id')}", desc, g("createdAt"),
                       department=g("department"), ats="personio"))
    return out


def workday(c, terms=("human resources", "people", "HR business partner")):
    tenant, wd, site = c["slug"].split("|")
    root = f"https://{tenant}.{wd}.myworkdayjobs.com"
    api = f"{root}/wday/cxs/{tenant}/{site}/jobs"
    seen, out = set(), []
    for term in terms:
        r = requests.post(api, json={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": term},
                          headers={**UA, "Content-Type": "application/json"}, timeout=TIMEOUT)
        if r.status_code == 404:
            raise BoardError(f"404 at {api}")
        r.raise_for_status()
        for j in r.json().get("jobPostings", []):
            path = j.get("externalPath", "")
            if path in seen:
                continue
            seen.add(path)
            out.append(job("workday", c["name"], path.rsplit("_", 1)[-1] or path, j.get("title"),
                           j.get("locationsText", ""), f"{root}/{site}{path}", "",
                           None, ats="workday", posted_label=j.get("postedOn")))
    return out


ATS = dict(greenhouse=greenhouse, lever=lever, ashby=ashby, workable=workable,
           smartrecruiters=smartrecruiters, recruitee=recruitee, personio=personio, workday=workday)


# ── Portals / aggregators ────────────────────────────────────

def remotive(p):
    return [job("remotive", j.get("company_name", ""), j.get("id"), j.get("title"),
                j.get("candidate_required_location", ""), j.get("url"), strip_html(j.get("description")),
                j.get("publication_date"), remote=True, via=p["name"])
            for j in _get(p["url"]).json().get("jobs", [])]


def remoteok(p):
    rows = _get(p["url"]).json()
    return [job("remoteok", j.get("company", ""), j.get("id"), j.get("position"), j.get("location", ""),
                j.get("apply_url") or j.get("url"), strip_html(j.get("description")), j.get("date"),
                remote=True, via=p["name"])
            for j in rows if isinstance(j, dict) and j.get("position")]


def jobicy(p):
    return [job("jobicy", j.get("companyName", ""), j.get("id"), html.unescape(j.get("jobTitle", "")),
                j.get("jobGeo", ""), j.get("url"), strip_html(j.get("jobDescription")), j.get("pubDate"),
                remote=True, via=p["name"])
            for j in _get(p["url"]).json().get("jobs", [])]


def himalayas(p):
    out = []
    for j in _get(p["url"]).json().get("jobs", []):
        locs = j.get("locationRestrictions") or []
        out.append(job("himalayas", j.get("companyName", ""), j.get("guid") or j.get("applicationLink"),
                       j.get("title"), ", ".join(locs) if locs else "Worldwide",
                       j.get("applicationLink"), strip_html(j.get("description") or j.get("excerpt")),
                       j.get("pubDate"), remote=True, via=p["name"],
                       timezones=", ".join(str(t) for t in j.get("timezoneRestrictions") or [])))
    return out


def workingnomads(p):
    return [job("workingnomads", j.get("company_name", ""), j.get("url"), j.get("title"),
                j.get("location", ""), j.get("url"), strip_html(j.get("description")),
                j.get("pub_date"), remote=True, via=p["name"],
                department=j.get("category_name", ""))
            for j in _get(p["url"]).json()]


def arbeitnow(p, pages=3):
    out, url = [], p["url"]
    for _ in range(pages):
        data = _get(url).json()
        for j in data.get("data", []):
            out.append(job("arbeitnow", j.get("company_name", ""), j.get("slug"), j.get("title"),
                           j.get("location", ""), j.get("url"), strip_html(j.get("description")),
                           j.get("created_at"), remote=bool(j.get("remote")) or None, via=p["name"],
                           visa=bool(j.get("visa_sponsorship"))))
        url = (data.get("links") or {}).get("next")
        if not url:
            break
        time.sleep(1)
    return out


def rss(p):
    root = ET.fromstring(_get(p["url"]).content)
    out = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        company = ""
        if ": " in title:                      # WWR style "Company: Role"
            company, title = title.split(": ", 1)
        region = it.findtext("region") or ""
        out.append(job("rss", company or p["name"], it.findtext("guid") or it.findtext("link"), title,
                       region, it.findtext("link"), strip_html(it.findtext("description")),
                       it.findtext("pubDate"), remote=True, via=p["name"]))
    return out


def json_feed(p):
    data = _get(p["url"]).json()
    rows = data.get(p.get("list_key", "jobs"), []) if isinstance(data, dict) else data
    f = p.get("fields", {})
    g = lambda j, k: j.get(f.get(k, k), "")
    return [job("json", g(j, "company") or p["name"], g(j, "url"), g(j, "title"), g(j, "location"),
                g(j, "url"), strip_html(g(j, "description")), g(j, "posted"), via=p["name"])
            for j in rows]


PORTALS = dict(remotive=remotive, remoteok=remoteok, jobicy=jobicy, himalayas=himalayas,
               workingnomads=workingnomads, arbeitnow=arbeitnow, rss=rss, json=json_feed)


# ── Detect ATS from a careers URL ────────────────────────────

PATTERNS = [
    ("greenhouse", r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?([\w-]+)"),
    ("greenhouse", r"boards-api\.greenhouse\.io/v1/boards/([\w-]+)"),
    ("lever", r"jobs\.(?:eu\.)?lever\.co/([\w.-]+)"),
    ("ashby", r"jobs\.ashbyhq\.com/([\w.%-]+)"),
    ("workable", r"apply\.workable\.com/([\w-]+)"),
    ("smartrecruiters", r"(?:jobs|careers)\.smartrecruiters\.com/([\w-]+)"),
    ("recruitee", r"([\w-]+)\.recruitee\.com"),
    ("personio", r"([\w-]+)\.jobs\.personio\.(?:de|com)"),
    ("workday", r"([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([\w-]+)"),
]


def detect(text: str):
    """Find (ats, slug) in a URL or in a careers page's HTML."""
    for ats, pat in PATTERNS:
        m = re.search(pat, text)
        if m:
            slug = "|".join(m.groups()) if ats == "workday" else m.group(1)
            if slug.lower() not in ("embed", "v1", "api", "jobs", "www"):
                return ats, slug
    return None


ATS_LINK = re.compile(r'https?://(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/[\w-]+/jobs/\d+'
                      r'|https?://jobs\.(?:eu\.)?lever\.co/[\w.-]+/[0-9a-f-]{36}'
                      r'|https?://jobs\.ashbyhq\.com/[\w.%-]+/[0-9a-f-]{36}'
                      r'|https?://apply\.workable\.com/[\w-]+/j/\w+'
                      r'|https?://jobs\.smartrecruiters\.com/[\w-]+/\d+'
                      r'|https?://[\w-]+\.recruitee\.com/o/[\w-]+'
                      r'|https?://[\w-]+\.jobs\.personio\.(?:de|com)/job/\d+'
                      r'|https?://[\w-]+\.wd\d+\.myworkdayjobs\.com/[^\s"\'<>]+')


def find_ats_link(url: str):
    """Open an aggregator's job page and return the first employer-ATS link on it, if any."""
    r = requests.get(url, headers=UA, timeout=15, allow_redirects=True)
    if detect(r.url):                       # some "apply" links redirect straight to the ATS
        return r.url
    m = ATS_LINK.search(html.unescape(r.text))
    return m.group(0) if m else None


def discover(url: str):
    hit = detect(url)
    if hit:
        return hit
    page = _get(url).text                      # careers page that embeds an ATS
    return detect(page)
