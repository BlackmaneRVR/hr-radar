"""Filtering and scoring. Every rule lives in config/profile.yaml;
this file only applies them."""
from __future__ import annotations

import math
import re

from . import checks
from collections import Counter
from functools import lru_cache

# Hard ceilings: a role she may not be eligible for never outranks one she is
LANE_CAP = {"global": 100, "relocation": 90, "remote-unclear": 72, "emea-check": 62,
            "relocation-unconfirmed": 52, "india-office": 52}

LANE_LABEL = {
    "global": "Remote · open to India",
    "remote-unclear": "Remote · region unstated",
    "emea-check": "Remote · EMEA (check residency)",
    "relocation": "Relocation offered",
    "relocation-unconfirmed": "In target country · relocation not stated",
    "india-office": "India office / hybrid",
}


def rx(p):
    return re.compile(p, re.I)


class Matcher:
    def __init__(self, profile: dict, resume_text: str = ""):
        self.p = profile
        r = profile["roles"]
        self.include = {tier: [rx(x) for x in pats] for tier, pats in r["include"].items()}
        self.exclude = [rx(x) for x in r["exclude"]]
        self.ladder = [(rx(s["pattern"]), s["points"], s.get("startup_points", s["points"])) for s in r["seniority"]]
        self.junior = rx(r["junior_markers"])
        L = profile["location"]
        word = lambda w: rx(w if "\\" in w else r"\b" + re.escape(w) + r"\b")
        self.ok = [word(w) for w in L["ok_regions"]]
        self.check = [word(w) for w in L["check_regions"]]
        self.blocked = [word(w) for w in L["blocked_regions"]]
        self.blocked_phrases = [rx(x) for x in L["blocked_phrases"]]
        self.reloc_countries = [word(w) for w in L["relocation_countries"]]
        self.reloc_phrases = [rx(x) for x in L["relocation_phrases"]]
        self.india = rx(r"\b(india|bengaluru|bangalore|mumbai|pune|hyderabad|delhi|gurgaon|gurugram|noida|chennai)\b")
        self.shift = {k: rx(v) for k, v in profile["shift"]["patterns"].items()}
        self.w = profile["weights"]
        self.resume_tokens = tokens(resume_text)

    # ── role ──────────────────────────────────────────────────
    def role(self, title: str, department: str = ""):
        t = title.lower()
        if any(x.search(t) for x in self.exclude):
            return None
        for tier, frac in (("core", 1.0), ("adjacent", 0.78), ("broad", 0.45)):
            if any(x.search(t) for x in self.include.get(tier, [])):
                if tier == "broad" and re.search(r"\b(hr|people|human resources)\b", department or "", re.I):
                    frac = 0.6
                return tier, round(self.w["role"] * frac)
        return None

    def title_ok(self, title: str) -> bool:
        """Cheap pre-filter used before fetching job details."""
        return self.role(title) is not None and not self.junior.search(title)

    def seniority(self, title: str, stage: str = ""):
        if self.junior.search(title):
            return None
        for pat, pts, startup_pts in self.ladder:
            if pat.search(title):
                pts = startup_pts if stage == "early" else pts
                return round(self.w["seniority"] * pts / 20), pat.pattern
        return round(self.w["seniority"] * 0.35), "unlevelled"

    # ── location ──────────────────────────────────────────────
    def location(self, j: dict):
        loc = (j.get("location") or "").lower()
        desc = (j.get("description") or "")[:6000].lower()
        title = j.get("title", "").lower()
        hay = f"{loc} {title}"
        w = self.w["location"]

        if any(x.search(desc) for x in self.blocked_phrases):
            return None
        hybrid = "hybrid" in hay or "hybrid" in (j.get("workplace") or "")
        remote = (j.get("remote") is True or "remote" in hay or "anywhere" in hay
                  or bool(re.search(r"fully remote|100% remote|remote-first|work from anywhere", desc)))
        if hybrid:
            remote = False if j.get("remote") is not True else remote

        if remote:
            if any(x.search(loc) for x in self.ok):
                return "global", w
            if any(x.search(loc) for x in self.blocked):
                return None
            if any(x.search(loc) for x in self.check):
                return "emea-check", round(w * 0.4)
            if re.search(r"work from anywhere|any country|anywhere in the world|globally distributed|hire (globally|anywhere)", desc):
                return "global", round(w * 0.95)
            if any(x.search(desc[:1500]) for x in self.blocked) and not any(x.search(desc[:1500]) for x in self.ok):
                return None
            stripped = re.sub(r"[^a-z]", "", loc.replace("remote", ""))
            if not stripped:
                return "remote-unclear", round(w * 0.6)
            # Remote but pinned to a country we didn't list: e.g. "Remote, Spain"
            if any(x.search(loc) for x in self.reloc_countries):
                return "emea-check", round(w * 0.4)
            return None

        if any(x.search(loc) for x in self.reloc_countries):
            if j.get("visa") or any(x.search(desc) for x in self.reloc_phrases):
                return "relocation", round(w * 0.7)
            return "relocation-unconfirmed", round(w * 0.25)
        if self.india.search(loc):
            return "india-office", round(w * 0.3)
        return None

    # ── shift ─────────────────────────────────────────────────
    def shift_of(self, j: dict):
        text = f"{j.get('description','')[:8000]} {j.get('timezones','')} {j.get('location','')}"
        found = [k for k, r in self.shift.items() if r.search(text)]
        w = self.w["shift"]
        pref = self.p["shift"]["preferred"]
        if any(k in pref for k in found):
            return found, w
        if "us" in found:
            return found, round(w * 0.2)
        return found, round(w * 0.6)

    # ── whole job ─────────────────────────────────────────────
    def evaluate(self, j: dict, stage: str = ""):
        role = self.role(j["title"], j.get("department", ""))
        if not role:
            return None
        band, band_note = checks.company_band(j.get("description", ""), stage)
        sen = self.seniority(j["title"], band)
        if not sen:
            return None
        loc = self.location(j)
        if not loc:
            return None
        shifts, shift_pts = self.shift_of(j)
        level, share, stretch = checks.fit(j["title"], band, self.p["fit"])
        fit_pts = round(self.w.get("company_fit", 0) * share)
        tier, role_pts = role
        role_pts = round(role_pts * (0.5 + 0.5 * sen[0] / self.w["seniority"]))  # an HR title at the wrong level is a weak match
        lane, loc_pts = loc
        reasons = [
            {"core": "Bullseye HR title", "adjacent": "Adjacent HR function", "broad": "General HR title"}[tier],
            "Unlevelled title" if sen[1] == "unlevelled" else "Senior level",
            LANE_LABEL[lane],
        ]
        if shifts:
            reasons.append(" / ".join(s.upper() for s in shifts) + " hours")
        if band != "unknown":
            reasons.append({"early": "Early-stage", "growth": "Growth-stage", "enterprise": "Enterprise"}[band])
        if stretch:
            reasons.append("Stretch")
        return dict(role_tier=tier, lane=lane, shifts=shifts, band=band, band_note=band_note, level=level,
                    stretch=stretch, stage=band if band != "unknown" else "",
                    parts=dict(role=role_pts, seniority=sen[0], location=loc_pts, company_fit=fit_pts, shift=shift_pts),
                    reasons=reasons)


# ── resume similarity (TF-IDF, no paid model) ────────────────

STOP = set("""a an and are as at be by for from has have in is it its of on or our that the their this to was
we will with you your they them who what when where which while within without about across after all also
any can do does into more most new not one only other over per role team work working years year able
including such than then these those through using very well would""".split())


def tokens(text: str) -> Counter:
    words = [w for w in re.findall(r"[a-z][a-z&+.-]{1,}", (text or "").lower()) if w not in STOP]
    bigrams = [f"{a} {b}" for a, b in zip(words, words[1:])]
    return Counter(words + bigrams)


def resume_scores(jobs: list[dict], resume: Counter, weight: int) -> None:
    """Adds parts['resume'] to each evaluated job, in place."""
    if not jobs:
        return
    if not resume:
        for j in jobs:
            j["parts"]["resume"] = round(weight * 0.5)
        return
    docs = [tokens(j["title"] + " " + j["title"] + " " + j.get("description", "")) for j in jobs]
    n = len(docs) + 1
    df = Counter()
    for d in docs + [resume]:
        df.update(d.keys())
    idf = {t: math.log((n + 1) / (c + 1)) + 1 for t, c in df.items()}

    def vec(c):
        v = {t: (1 + math.log(f)) * idf[t] for t, f in c.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1
        return {t: x / norm for t, x in v.items()}

    rv = vec(resume)
    sims = []
    for d in docs:
        dv = vec(d)
        sims.append(sum(x * rv.get(t, 0) for t, x in dv.items()))
    ranked = sorted(sims)
    for j, s in zip(jobs, sims):
        pct = ranked.index(s) / max(1, len(ranked) - 1) if len(ranked) > 1 else 0.5
        absolute = min(1.0, s / 0.30)
        j["parts"]["resume"] = round(weight * (0.5 * pct + 0.5 * absolute))
        j["resume_sim"] = round(s, 3)
