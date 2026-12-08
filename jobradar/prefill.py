"""Opens an application form in a real browser on her Mac, fills the
standard fields and attaches the resume, then STOPS. She reads it,
answers anything custom, and presses Submit herself.

Works best on Greenhouse, Lever, Ashby and Workable forms. Anything it
can't place is left blank and outlined in orange.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from .pipeline import ROOT, load_json, load_yaml

PROFILE_DIR = Path.home() / ".jobradar" / "browser"   # keeps cookies, so logins persist

# field key -> (css candidates, label regex)
FIELDS = {
    "first_name": (["#first_name", "input[name='first_name']", "input[name='job_application[first_name]']"], r"^\s*first\s*name|given name|preferred first"),
    "last_name":  (["#last_name", "input[name='last_name']", "input[name='job_application[last_name]']"], r"^\s*last\s*name|surname|family name"),
    "name":       (["input[name='name']", "#_systemfield_name"], r"^\s*(full\s*)?name\s*\*?$|^your name"),
    "email":      (["#email", "input[name='email']", "input[type='email']", "#_systemfield_email"], r"e-?mail"),
    "phone":      (["#phone", "input[name='phone']", "input[type='tel']"], r"phone|mobile"),
    "linkedin":   (["input[name='urls[LinkedIn]']", "input[name*='linkedin' i]", "input[id*='linkedin' i]"], r"linked\s*in"),
    "location":   (["input[name='location']", "#candidate-location", "#job_application_location"], r"^\s*(current )?(location|city)"),
    "company":    (["input[name='org']", "input[name*='current_company' i]"], r"current (company|employer)|^company"),
    "title":      (["input[name*='current_title' i]"], r"current (job )?title"),
    "notice":     ([], r"notice period"),
}


def values(profile):
    import yaml
    priv = ROOT / "private" / "candidate.yaml"
    if not priv.exists():
        sys.exit("Copy private/candidate.example.yaml to private/candidate.yaml and fill it in first.")
    c, a = yaml.safe_load(priv.read_text()), profile["form_answers"]
    return dict(first_name=c["first_name"], last_name=c["last_name"], name=c["name"], email=c["email"],
                phone=c["phone"], linkedin=c["linkedin"], location=c["location"], company=c["current_company"],
                title=c["current_title"], notice=a.get("notice_period", ""))


def application_url(url):
    if "jobs.lever.co" in url and not url.rstrip("/").endswith("/apply"):
        return url.rstrip("/") + "/apply"
    if "jobs.ashbyhq.com" in url and "/application" not in url:
        return url.rstrip("/") + "/application"
    return url


def fill(page_or_frame, vals):
    filled = []
    for key, (css, label) in FIELDS.items():
        v = vals.get(key)
        if not v:
            continue
        target = None
        for sel in css:
            loc = page_or_frame.locator(sel)
            if loc.count() and loc.first.is_visible():
                target = loc.first
                break
        if target is None:
            loc = page_or_frame.get_by_label(re.compile(label, re.I))
            if loc.count():
                target = loc.first
        if target is None:
            continue
        try:
            if not target.input_value():
                target.fill(v)
                filled.append(key)
        except Exception:
            pass
    return filled


def attach_resume(page_or_frame, pdf):
    inputs = page_or_frame.locator("input[type='file']")
    for i in range(inputs.count()):
        el = inputs.nth(i)
        ident = (el.get_attribute("id") or "") + (el.get_attribute("name") or "") + (el.get_attribute("aria-label") or "")
        if i == 0 or re.search(r"resume|cv", ident, re.I):
            try:
                el.set_input_files(str(pdf))
                return True
            except Exception:
                continue
    return False


def outline_required(page_or_frame):
    page_or_frame.evaluate("""() => {
      for (const el of document.querySelectorAll('input,textarea,select')) {
        const req = el.required || el.getAttribute('aria-required') === 'true';
        const empty = el.type === 'checkbox' || el.type === 'radio' ? false : !el.value;
        if (req && empty) el.style.outline = '3px solid #e08a1e';
      }}""")


def main(job_id):
    from playwright.sync_api import sync_playwright

    profile = load_yaml("profile.yaml")
    job = load_json("jobs.json", {}).get(job_id)
    if not job:
        sys.exit(f"unknown job id {job_id}")
    pdf = ROOT / profile["candidate"]["resume_pdf"]
    vals = values(profile)
    url = application_url(job["url"])
    print(f"Prefilling: {job['title']} at {job['company']}\n  {url}")

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(str(PROFILE_DIR), headless=False, viewport=None,
                                                   args=["--start-maximized"])
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_timeout(2500)
        targets = [page] + [f for f in page.frames if "greenhouse" in (f.url or "")]  # embedded Greenhouse forms
        filled, attached = [], False
        for t in targets:
            filled += fill(t, vals)
            attached = attach_resume(t, pdf) or attached
            outline_required(t)
        print(f"  filled: {', '.join(filled) or 'nothing recognised'}; resume {'attached' if attached else 'NOT attached'}")
        print("  Orange outlines = required fields still empty. Review everything, then press Submit yourself.")
        print("  Close the browser window when you're done.")
        try:
            page.wait_for_event("close", timeout=0)
        except Exception:
            pass
        ctx.close()
