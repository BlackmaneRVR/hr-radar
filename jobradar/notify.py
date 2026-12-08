"""Email digests through Gmail SMTP (free).

Secrets / env vars:
  SMTP_USER       the Gmail address that sends (can be hers)
  SMTP_PASSWORD   a Gmail *App Password* (Google Account → Security →
                  2-Step Verification → App passwords). Not her real password.
  SMTP_HOST/PORT  optional, default smtp.gmail.com:465
"""
from __future__ import annotations

import html
import os
import smtplib
from datetime import datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from .match import LANE_LABEL
from .pipeline import DATA, load_json, load_yaml, save_json

LANE_SHORT = {
    "global": "Remote · India OK", "remote-unclear": "Remote · region unstated",
    "emea-check": "Remote EMEA · check", "relocation": "Relocation",
    "relocation-unconfirmed": "Abroad · no relocation stated", "india-office": "India office",
}


def local_now(cfg):
    return datetime.now(timezone.utc) + timedelta(minutes=cfg.get("timezone_offset_minutes", 330))


def due_slot(cfg, state):
    """Returns the slot label (e.g. '2026-12-08@13') if a digest is due, else None."""
    t = local_now(cfg)
    passed = [h for h in cfg["send_at_hours"] if t.hour >= h]
    if not passed:
        return None
    slot = f"{t:%Y-%m-%d}@{max(passed)}"
    return None if state.get("last_digest_slot") == slot else slot


def visible(db, status):
    return [j for j in db.values() if not j.get("stale") and status.get(j["id"], {}).get("status") not in ("applied", "skipped")]


def digest(force=False, dry_run=False, log=print):
    profile = load_yaml("profile.yaml")
    cfg = profile["email"]
    state = load_json("state.json", {})
    slot = due_slot(cfg, state) if not force else "manual"
    if not slot:
        return False
    db, status = load_json("jobs.json", {}), load_json("status.json", {})
    since = state.get("last_digest_at", "1970-01-01T00:00:00+00:00")
    pool = sorted(visible(db, status), key=lambda j: -j["score"])
    fresh = [j for j in pool if j["first_seen"] > since and j["score"] >= cfg["min_score"]][: cfg["max_jobs"]]
    waiting = [j for j in pool if j["first_seen"] <= since and j["score"] >= 70][:5]
    sweep = load_yaml("portals.yaml").get("sweep", [])

    subject = (f"{len(fresh)} new role{'s' * (len(fresh) != 1)} for you" if fresh else "No new matches this round") \
        + (f" · top score {fresh[0]['score']}" if fresh else "")
    body = render_email(fresh, waiting, sweep, local_now(cfg))
    if dry_run:
        (DATA / "last_digest.html").write_text(body)
        log(f"[dry run] {subject} → data/last_digest.html")
    else:
        send(cfg["to"], subject, body)
        log(f"emailed: {subject}")
    state.update(last_digest_slot=slot, last_digest_at=datetime.now(timezone.utc).isoformat())
    save_json("state.json", state)
    return True


def instant(new_jobs, log=print):
    cfg = load_yaml("profile.yaml")["email"]
    bar = cfg.get("instant_min_score")
    hot = [j for j in new_jobs if bar and j["score"] >= bar]
    if hot:
        send(cfg["to"], f"Standout: {hot[0]['title']} at {hot[0]['company']} ({hot[0]['score']})",
             render_email(hot, [], [], datetime.now()))
        log(f"instant alert for {len(hot)} role(s)")


def send(to, subject, html_body):
    user, pw = os.environ.get("SMTP_USER"), os.environ.get("SMTP_PASSWORD")
    if not (user and pw):
        raise RuntimeError("SMTP_USER / SMTP_PASSWORD not set: add them as repo secrets (see README)")
    msg = MIMEMultipart("alternative")
    msg["Subject"], msg["From"], msg["To"] = subject, f"The Radar <{user}>", to
    msg.attach(MIMEText(html_body, "html", "utf-8"))
    host, port = os.environ.get("SMTP_HOST", "smtp.gmail.com"), int(os.environ.get("SMTP_PORT", "465"))
    with smtplib.SMTP_SSL(host, port, timeout=30) as s:
        s.login(user, pw)
        s.sendmail(user, [a.strip() for a in to.split(",")], msg.as_string())


# ── template ─────────────────────────────────────────────────

def _row(j):
    e = html.escape
    tone = "#1f6f4a" if j["score"] >= 75 else ("#9a6b12" if j["score"] >= 55 else "#7a7a7a")
    shift = " · " + "/".join(s.upper() for s in j.get("shifts", [])) + " hours" if j.get("shifts") else ""
    why = j.get("llm", {}).get("reason") or " · ".join(r for r in j.get("reasons", []) if r not in LANE_LABEL.values() and not r.endswith(" hours"))
    return f"""
<tr><td style="padding:14px 0;border-bottom:1px solid #e8e2d6;vertical-align:top;width:52px">
  <div style="font:600 20px Georgia,serif;color:{tone}">{j['score']}</div></td>
<td style="padding:14px 0 14px 10px;border-bottom:1px solid #e8e2d6">
  <a href="{e(j['url'] or '')}" style="font:600 16px Georgia,serif;color:#1d1b18;text-decoration:none">{e(j['title'])}</a>
  <div style="font:14px -apple-system,Segoe UI,sans-serif;color:#4a463f;margin-top:3px">{e(j['company'])} · {e(j['location'] or 'Remote')}</div>
  <div style="font:12px -apple-system,Segoe UI,sans-serif;color:#8a8478;margin-top:4px">{e(LANE_SHORT.get(j['lane'], ''))}{e(shift)} — {e(why)}</div>
  <a href="{e(j['url'] or '')}" style="display:inline-block;margin-top:8px;padding:6px 14px;background:#1d1b18;color:#fbf8f2;border-radius:3px;font:600 12px -apple-system,sans-serif;text-decoration:none">Apply on {e((j.get('ats') or '').title() or j.get('via') or 'site')}</a>
</td></tr>"""


def render_email(fresh, waiting, sweep, when):
    sec = lambda t: f'<h2 style="font:600 13px -apple-system,sans-serif;letter-spacing:.12em;text-transform:uppercase;color:#8a8478;margin:28px 0 4px">{t}</h2>'
    parts = [f"""<div style="background:#fbf8f2;padding:28px 20px"><div style="max-width:620px;margin:auto">
<div style="font:600 26px Georgia,serif;color:#1d1b18">The Radar</div>
<div style="font:13px -apple-system,sans-serif;color:#8a8478">{when:%A %d %B · %H:%M} IST</div>"""]
    if fresh:
        parts.append(sec("New since the last letter") + "<table style='width:100%;border-collapse:collapse'>"
                     + "".join(_row(j) for j in fresh) + "</table>")
    else:
        parts.append('<p style="font:15px Georgia,serif;color:#4a463f;margin-top:24px">Nothing new cleared the bar since the last letter.</p>')
    if waiting:
        parts.append(sec("Still open, not yet applied") + "<table style='width:100%;border-collapse:collapse'>"
                     + "".join(_row(j) for j in waiting) + "</table>")
    if sweep:
        links = " · ".join(f'<a href="{html.escape(s["url"])}" style="color:#4a463f">{html.escape(s["name"])}</a>'
                           for s in sweep if s.get("group") in ("HR-specific", "VC portfolio boards"))
        parts.append(sec("Two-minute manual sweep") + f'<p style="font:13px/1.7 -apple-system,sans-serif">{links}</p>')
    parts.append("</div></div>")
    return "".join(parts)
