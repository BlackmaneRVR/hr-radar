"""Harvest → dedupe → filter → score → merge with history."""
from __future__ import annotations

import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from . import checks, llm, sources
from .match import LANE_CAP, Matcher, resume_scores

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CONFIG = ROOT / "config"

EARLY = re.compile(r"\b(seed|series a|pre-series|early[- ]stage|founding (team|member)|first (hr|people) hire|"
                   r"first dedicated (hr|people))\b", re.I)


def now():
    return datetime.now(timezone.utc)


def load_yaml(name):
    return yaml.safe_load((CONFIG / name).read_text())


def load_json(name, default):
    p = DATA / name
    return json.loads(p.read_text()) if p.exists() else default


def save_json(name, obj):
    DATA.mkdir(exist_ok=True)
    (DATA / name).write_text(json.dumps(obj, indent=1, ensure_ascii=False, sort_keys=True))


def load_profile():
    profile = load_yaml("profile.yaml")
    rt = ROOT / profile["candidate"]["resume_text"]
    return profile, (rt.read_text() if rt.exists() else os.environ.get("RESUME_TEXT", ""))


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


# ── collect ──────────────────────────────────────────────────

MAX_DISCOVERED = 400


def discovered_boards():
    """Company boards found through aggregator apply-links, polled like hand-listed ones."""
    return load_json("discovered.json", {})


MAX_FOLLOW = 60   # aggregator pages opened per run to find the employer's real apply link


def follow_links(raw, matcher, log=print):
    """Aggregators mostly link to their own job pages. For HR-relevant titles, open that page
    once and look for the employer's ATS link: it gives her a direct Apply button and
    reveals a company board worth polling. Results are cached, so each page is read once."""
    cache = load_json("link_cache.json", {})
    opened = 0
    for j in raw:
        u = j.get("url") or ""
        if j.get("ats") or sources.detect(u) or not matcher.title_ok(j.get("title", "")):
            continue
        if u not in cache:
            if opened >= MAX_FOLLOW:
                continue
            opened += 1
            try:
                hit = sources.find_ats_link(u)
            except Exception:
                hit = None
            cache[u] = hit or ""
        if cache[u]:
            j["ats_url"] = cache[u]
            j["listing_url"], j["url"] = u, cache[u]     # Apply goes straight to the employer
    save_json("link_cache.json", dict(list(cache.items())[-5000:]))
    if opened:
        log(f"followed {opened} aggregator pages to the employer's own apply link")


def learn_boards(raw, known, health, log=print):
    """Every aggregator job whose apply link sits on a supported ATS reveals a remote-hiring
    company board. Remember it; drop ones that fail twice in a row."""
    found = discovered_boards()
    t = now().isoformat()
    added = 0
    for j in raw:
        if j.get("ats"):
            continue
        hit = sources.detect(j.get("url") or "")
        if not hit:
            continue
        ats, slug = hit
        key = f"{ats}:{slug}".lower()
        if key in known:
            continue
        if key not in found:
            if len(found) >= MAX_DISCOVERED:
                continue
            found[key] = dict(name=j["company"] or slug, ats=ats, slug=slug, first_seen=t, via=j.get("via", ""), fails=0)
            added += 1
        found[key]["last_seen_on_aggregator"] = t
    for key, b in list(found.items()):
        h = health.get(f"{b['name']} ({b['ats']}:{b['slug']})")
        if h is None:
            continue
        b["fails"] = 0 if h["ok"] else b.get("fails", 0) + 1
        if b["fails"] >= 2:
            del found[key]
    save_json("discovered.json", found)
    if added:
        log(f"discovered {added} new company boards via aggregator links ({len(found)} total)")


def collect(matcher: Matcher, offline_dir: Path | None = None, log=print):
    listed = load_yaml("companies.yaml")["companies"]
    known = {f"{c['ats']}:{c['slug']}".lower() for c in listed}
    companies = listed + [dict(b, stage="") for b in discovered_boards().values()
                          if f"{b['ats']}:{b['slug']}".lower() not in known]
    portals = load_yaml("portals.yaml")["portals"]
    jobs, health = [], {}

    if offline_dir:                               # test mode: read fixtures instead of the network
        for f in sorted(offline_dir.glob("*.json")):
            rows = json.loads(f.read_text())
            jobs += rows
            health[f.stem] = dict(ok=True, count=len(rows), checked=now().isoformat())
        return jobs, health, {c["name"]: c.get("stage", "") for c in companies}

    def run_company(c):
        fn = sources.ATS[c["ats"]]
        if c["ats"] == "smartrecruiters":
            return fn(c, title_ok=matcher.title_ok)
        return fn(c)

    tasks = {}
    with ThreadPoolExecutor(max_workers=16) as ex:
        for c in companies:
            tasks[ex.submit(run_company, c)] = f"{c['name']} ({c['ats']}:{c['slug']})"
        for p in portals:
            tasks[ex.submit(sources.PORTALS[p["type"]], p)] = f"portal: {p['name']}"
        for fut in as_completed(tasks):
            key = tasks[fut]
            try:
                rows = fut.result()
                jobs += rows
                health[key] = dict(ok=True, count=len(rows), checked=now().isoformat())
            except Exception as e:  # one bad board never sinks the run
                health[key] = dict(ok=False, error=f"{type(e).__name__}: {str(e)[:160]}", checked=now().isoformat())
    follow_links(jobs, matcher, log)
    learn_boards(jobs, known, health, log)
    bad = [k for k, v in health.items() if not v["ok"]]
    log(f"collected {len(jobs)} postings from {len(health) - len(bad)}/{len(health)} sources"
        + (f"; {len(bad)} failing (see data/board_health.json)" if bad else ""))
    return jobs, health, {c["name"]: c.get("stage", "") for c in companies}


# ── score ────────────────────────────────────────────────────

def dedupe(jobs):
    """Same company + title from several sources: keep the ATS-direct copy."""
    rank = lambda j: 0 if j.get("ats") else 1
    best = {}
    for j in jobs:
        k = (norm(j["company"]), norm(j["title"]))
        if k not in best or rank(j) < rank(best[k]) or (rank(j) == rank(best[k]) and len(j["description"]) > len(best[k]["description"])):
            best[k] = j
    return list(best.values())


def evaluate(raw, matcher: Matcher, stages: dict, profile: dict, max_age_days=45):
    cutoff = now() - timedelta(days=max_age_days)
    kept = []
    for j in dedupe(raw):
        if j.get("posted"):
            try:
                if datetime.fromisoformat(j["posted"]) < cutoff:
                    continue
            except ValueError:
                pass
        ev = matcher.evaluate(j, stages.get(j["company"], ""))
        if not ev:
            continue
        p = checks.pay_of(j, profile.get("checks", {}))
        if p and p["hide"]:                      # whole stated range under the hide line (₹50 LPA)
            continue
        j.update(ev)
        if p:
            j["pay"] = dict(text=p["text"], meets=p["meets"])
        kept.append(j)
    resume_scores(kept, matcher.resume_tokens, profile["weights"]["resume"])
    for j in kept:
        j["rule_score"] = min(LANE_CAP[j["lane"]], sum(j["parts"].values()))
        j["score"] = j["rule_score"]
    return kept


# ── merge with history ───────────────────────────────────────

KEEP_FROM_HISTORY = ("first_seen", "llm")


def merge(fresh, health, profile, log=print):
    db = load_json("jobs.json", {})
    hist = load_json("title_history.json", {})          # (company|title) -> ids ever seen: catches re-posts
    t = now().isoformat()
    seen = set()
    for j in fresh:
        k = f"{norm(j['company'])}|{norm(j['title'])}"
        ids = hist.setdefault(k, [])
        reposted = any(i != j["id"] for i in ids)
        if j["id"] not in ids:
            ids.append(j["id"])
        j["checks"], j["verdict"] = checks.preapply(j, profile.get("checks", {}), {j["id"]: reposted})
        old = db.get(j["id"], {})
        for k in KEEP_FROM_HISTORY:
            if k in old:
                j[k] = old[k]
        j.setdefault("first_seen", t)
        j["last_seen"] = t
        j.pop("stale", None)
        if j.get("llm"):
            j["score"] = blend(j["rule_score"], j["llm"])
        db[j["id"]] = j
        seen.add(j["id"])

    save_json("title_history.json", hist)
    # Jobs that vanished: closed as soon as their board answers without them for 3h+; dropped after keep_days
    healthy_sources = {k for k, v in health.items() if v.get("ok")}
    keep = timedelta(days=profile["dashboard"]["keep_days"])
    for jid in list(db):
        if jid in seen:
            continue
        j = db[jid]
        age = now() - datetime.fromisoformat(j["last_seen"])
        if age > keep:
            del db[jid]
        elif age > timedelta(hours=3) and any(j["company"] in s or j.get("via", "") in s for s in healthy_sources):
            j["stale"] = True
    new = [j for j in fresh if j["first_seen"] == t]
    log(f"{len(fresh)} matching roles live, {len(new)} new this run, {len(db)} tracked")
    return db, new


def blend(rule, verdict):
    s = round(0.55 * rule + 0.45 * min(rule + 15, verdict.get("score", rule)))
    if verdict.get("eligible_from_india") == "no":
        s = min(s, 35)
    return s


def run(offline_dir=None, use_llm=True, log=print):
    profile, resume = load_profile()
    m = Matcher(profile, resume)
    raw, health, stages = collect(m, offline_dir, log)
    fresh = evaluate(raw, m, stages, profile)
    db, new = merge(fresh, health, profile, log)
    if use_llm:
        llm.review(db, profile, log)
    save_json("jobs.json", db)
    save_json("board_health.json", health)
    return db, new
