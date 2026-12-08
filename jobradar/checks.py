"""Company size, level-vs-company fit, and the pass/fail check before applying.

Everything here reads the job ad itself. Where an ad says nothing, the check
says "unknown" rather than guessing.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

BANDS = ("early", "growth", "enterprise", "unknown")

# ── company size ─────────────────────────────────────────────

HEADCOUNT = re.compile(r"(?:team of|over|more than|nearly|almost|~|approximately)?\s*(\d{1,3}(?:[,.]\d{3})*|\d+)\s*(k)?\+?\s*"
                       r"(?:employees|people|team ?members|teammates|staff|colleagues|humans|full[- ]time)", re.I)
EARLY = re.compile(r"\b(pre-seed|seed[- ]stage|seed round|series a|early[- ]stage|founding (team|member|people)|"
                   r"first (hr|people) (hire|leader)|first dedicated (hr|people))\b", re.I)
GROWTH = re.compile(r"\b(series [bcd]|scale-?up|hyper-?growth|unicorn)\b", re.I)
ENTERPRISE = re.compile(r"\b(publicly traded|nyse|nasdaq|fortune (100|500)|s&p 500|listed on|global leader with|"
                        r"series [efg]|offices in \d{2,} countries)\b", re.I)


def headcount(text: str):
    best = None
    for m in HEADCOUNT.finditer(text[:8000]):
        try:
            n = int(re.sub(r"[,.]", "", m.group(1))) * (1000 if m.group(2) else 1)
        except ValueError:
            continue
        if 5 <= n <= 500_000:
            best = max(best or 0, n)
    return best


def company_band(desc: str, listed_stage: str = ""):
    """Returns (band, evidence)."""
    if listed_stage in ("early", "growth", "enterprise"):
        return listed_stage, "from company list"
    n = headcount(desc or "")
    if n:
        band = "early" if n < 300 else "growth" if n <= 2000 else "enterprise"
        return band, f"~{n:,} people per the ad"
    for rx, band in ((ENTERPRISE, "enterprise"), (EARLY, "early"), (GROWTH, "growth")):
        m = rx.search(desc or "")
        if m:
            return band, f"ad mentions '{m.group(0)}'"
    return "unknown", "size not stated"


def level_class(title: str):
    t = title.lower()
    if re.search(r"\bchief\b|\bchro\b|\bvp\b|vice president|\bsvp\b|head of|\bhead\b", t):
        return "exec"
    if "director" in t:
        return "director"
    if re.search(r"senior|sr\.?\s|principal|\blead\b", t):
        return "senior"
    return "mid"


def fit(title: str, band: str, cfg: dict):
    lvl = level_class(title)
    share = cfg[lvl][BANDS.index(band)]
    note = None
    if share <= 0.6:
        notes = cfg.get("stretch_note", {})
        note = notes.get(f"{lvl}_{band}") or notes.get(lvl) or "Level and company size don't line up well"
    return lvl, share, note


# ── pre-apply check ──────────────────────────────────────────

CONTRACT = re.compile(r"\b(independent contractor|contractor basis|contract basis|1099|freelance|b2b contract|"
                      r"engaged (as|via) (a )?contractor)\b", re.I)
EOR = re.compile(r"\b(employer of record|\beor\b|via (deel|remote\.com|oyster|papaya|multiplier|velocity global)|"
                 r"through (deel|remote\.com|oyster|papaya|multiplier))\b", re.I)
INDIA_ENTITY = re.compile(r"\b(india (entity|office|team|hub|centre|center)|(bengaluru|bangalore|hyderabad|pune|"
                          r"gurugram|gurgaon|mumbai|chennai|delhi) (office|hub|team))\b", re.I)
# Words that describe doing recruiting, not the ad's own "our interview process" boilerplate
RECRUIT = re.compile(r"\b(recruit(?:ing|ment|ers?)\b|talent acquisition|sourcing|hiring plans?|headcount plan|"
                     r"full[- ]cycle|requisitions?|req load|pipeline of candidates|employer brand(?:ing)?)", re.I)
REPORTS = re.compile(r"report(?:s|ing)?\s+(?:directly\s+)?(?:in(?:to)?\s+)?to\s+(?:the\s+|our\s+)?"
                     r"((?:co-?)?founders?|ceo|coo|cfo|cpo|chro|chief [a-z ]{3,25}?officer|"
                     r"(?:vp|svp|head|director)[ ,of]+[a-z& ]{2,30})", re.I)
BOILER = re.compile(r"privacy|accommodat|equal (employment )?opportunit|our (recruit|talent)|recruit(ment|ing) (process|team|scam|fraud)|"
                    r"scam|fraud|agenc(y|ies)|unsolicited|applicants? (with|who)|disabilit|e-?verify|background check|"
                    r"if you('re| are) (interested|excited)|we (encourage|welcome) (you|applications)", re.I)
PAY = re.compile(r"(?P<cur>\$|usd|us\$|€|eur|£|gbp|₹|inr|rs\.?)\s?(?P<a>\d[\d,.]*)\s?(?P<ka>k|lpa|lakhs?)?"
                 r"(?:\s?(?:-|–|to)\s?(?:\$|€|£|₹)?\s?(?P<b>\d[\d,.]*)\s?(?P<kb>k|lpa|lakhs?)?)?", re.I)
FX_USD = {"$": 1, "usd": 1, "us$": 1, "€": 1.08, "eur": 1.08, "£": 1.27, "gbp": 1.27}


def _num(s, k):
    s = s.strip(".,")
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", s):        # European thousands: 120.000
        s = s.replace(".", "")
    v = float(s.replace(",", ""))
    k = (k or "").lower()
    return v * 1000 if k == "k" else v


def pay(text: str):
    """First salary-looking range. Returns dict(cur, low, high, usd_low, inr_lpa_low) or None."""
    for m in PAY.finditer(text or ""):
        cur = m.group("cur").lower().rstrip(".")
        try:
            lo = _num(m.group("a"), m.group("ka"))
            hi = _num(m.group("b"), m.group("kb") or m.group("ka")) if m.group("b") else lo
        except ValueError:
            continue
        if cur in ("₹", "inr", "rs"):
            unit = (m.group("ka") or m.group("kb") or "").lower()
            lpa = lo if unit.startswith(("lpa", "lakh")) else lo / 100_000
            if 3 <= lpa <= 500:
                lpa_hi = lpa * (hi / lo) if lo else lpa
                return dict(cur="INR", low=lo, high=hi, inr_lpa_low=round(lpa, 1), inr_lpa_high=round(lpa_hi, 1), text=m.group(0).strip())
            continue
        usd = lo * FX_USD.get(cur, 1)
        if 20_000 <= usd <= 1_000_000:                  # annual salaries only, not "$50 stipend"
            return dict(cur=cur.upper().replace("$", "USD"), low=lo, high=hi, usd_low=round(usd),
                        usd_high=round(hi * FX_USD.get(cur, 1)), text=m.group(0).strip())
    return None


def pay_of(j: dict, cfg: dict | None = None):
    """Stated pay, judged by the TOP of its range: meets (bool) and below_hide_line (bool)."""
    p = pay(j.get("compensation") or "") or pay(j.get("description") or "")
    if not p:
        return None
    cfg = cfg or _CFG
    if "usd_low" in p:
        top, floor, hide = p["usd_high"], cfg.get("pay_floor_usd_year"), cfg.get("pay_hide_below_usd_year")
    else:
        top, floor, hide = p["inr_lpa_high"], cfg.get("pay_floor_inr_lpa"), cfg.get("pay_hide_below_inr_lpa")
    p["meets"] = (top >= floor) if floor else None
    p["hide"] = bool(hide and top < hide)
    return p


_CFG: dict = {}


def preapply(j: dict, cfg: dict, history_titles: dict | None = None):
    global _CFG
    _CFG = cfg
    """List of checks: dict(key, label, state[pass|warn|fail|unknown], note). Plus a verdict."""
    desc = j.get("description") or ""
    out = []

    # 1. Eligibility from India
    lane = j.get("lane")
    if lane == "global":
        out.append(dict(key="eligible", label="Open to India", state="pass", note=j.get("location") or "Remote"))
    elif lane == "relocation":
        out.append(dict(key="eligible", label="Relocation offered", state="pass", note=j.get("location", "")))
    elif lane in ("emea-check", "remote-unclear"):
        out.append(dict(key="eligible", label="Eligibility unclear", state="warn",
                        note="Region doesn't name India: confirm before investing time"))
    elif lane == "relocation-unconfirmed":
        out.append(dict(key="eligible", label="Relocation not stated", state="warn",
                        note="On-site abroad: ask about visa and relocation before applying"))
    elif lane == "india-office":
        out.append(dict(key="eligible", label="India office, not remote", state="warn", note=j.get("location", "")))
    else:
        out.append(dict(key="eligible", label="Eligibility doubtful", state="fail", note=j.get("location", "")))

    # Level vs company size
    if j.get("stretch"):
        out.append(dict(key="level", label="Level / size mismatch", state="warn", note=j["stretch"]))
    else:
        band = j.get("band", "unknown")
        out.append(dict(key="level", label="Level fits company" if band != "unknown" else "Company size unknown",
                        state="pass" if band != "unknown" else "unknown", note=j.get("band_note", "")))

    # 2. Employment model
    if CONTRACT.search(desc):
        out.append(dict(key="model", label="Contractor role", state="warn", note="No benefits or statutory protections; price it accordingly"))
    elif EOR.search(desc):
        out.append(dict(key="model", label="Employed via EOR", state="pass", note="Payroll through an employer-of-record: normal for India"))
    elif INDIA_ENTITY.search(desc):
        out.append(dict(key="model", label="India presence", state="pass", note=INDIA_ENTITY.search(desc).group(0)))
    else:
        out.append(dict(key="model", label="Employment model", state="unknown", note="Ask: India payroll, EOR or contract?"))

    # 3. Pay: informs, never decides. Orange below her expectation, green at or above it.
    p = pay_of(j)
    if not p:
        out.append(dict(key="pay", label="Pay not stated", state="unknown", note="Ask early; remote roles are often localised"))
    elif p["meets"] is None:
        out.append(dict(key="pay", label=f"Pay {p['text']}", state="unknown", note="Expectation not set in profile.yaml"))
    else:
        out.append(dict(key="pay", label=f"Pay {p['text']}", state="pass" if p["meets"] else "warn",
                        note="Meets her expectation" if p["meets"] else "Below her expectation as posted; posted pay is often understated"))

    # 4. Scope: recruiting-heavy? (ignoring the ad's own hiring-process / privacy / EEO boilerplate)
    body = " ".join(x for x in re.split(r"(?<=[.!?\n])\s+", desc) if not BOILER.search(x))
    n = len(RECRUIT.findall(body))
    if n >= cfg.get("recruiting_heavy_mentions", 6):
        out.append(dict(key="scope", label="Recruiting-heavy", state="warn", note=f"{n} hiring/recruiting mentions in the ad"))
    else:
        out.append(dict(key="scope", label="Scope is HR, not TA", state="pass" if desc else "unknown",
                        note=f"{n} recruiting mentions" if desc else "No description"))

    # 5. Reporting line
    m = REPORTS.search(desc)
    if m:
        to = re.sub(r"\s+", " ", m.group(1)).strip(" ,.").title()
        senior = re.search(r"founder|ceo|coo|chief", to, re.I) and not re.search(r"chief people|chro|human", to, re.I)
        out.append(dict(key="reports", label=f"Reports to {to}", state="pass" if senior else "unknown",
                        note="Seat at the leadership table" if senior else "Check the level of the person above"))
    else:
        out.append(dict(key="reports", label="Reporting line", state="unknown", note="Not stated in the ad"))

    # 6. Freshness / ghost risk
    posted = j.get("posted") or j.get("first_seen")
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(posted)).days if posted else None
    reposted = bool(history_titles and history_titles.get(j["id"]))
    if reposted:
        out.append(dict(key="fresh", label="Re-posted", state="warn", note="Same role listed before: hard to fill, or a ghost listing"))
    elif age is not None and age > cfg.get("ghost_after_days", 30):
        out.append(dict(key="fresh", label=f"{age} days old", state="warn", note="Older listings are often filled or paused: verify it's live"))
    else:
        out.append(dict(key="fresh", label="Fresh" if age is not None else "Age unknown", state="pass" if age is not None else "unknown",
                        note=f"Posted {age} days ago" if age is not None else ""))

    states = [c["state"] for c in out]
    verdict = "skip" if "fail" in states else ("check" if "warn" in states else "go")
    return out, verdict
