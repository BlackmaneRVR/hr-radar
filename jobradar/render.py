"""Builds site/index.html: one self-contained file, data embedded."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from .pipeline import ROOT, load_json, load_yaml

TEMPLATE = ROOT / "jobradar" / "templates" / "dashboard.html"
SLIM = ("id", "title", "company", "location", "url", "score", "rule_score", "lane", "shifts", "reasons",
        "first_seen", "last_seen", "posted", "stage", "ats", "via", "source", "llm", "compensation", "parts",
        "checks", "verdict", "pay", "band", "band_note", "level", "stretch", "listing_url")


def build(out=None):
    profile = load_yaml("profile.yaml")
    db, status = load_json("jobs.json", {}), load_json("status.json", {})
    health = load_json("board_health.json", {})
    jobs = []
    for j in db.values():
        if j.get("stale"):
            continue
        row = {k: j.get(k) for k in SLIM if j.get(k) is not None}
        row["snippet"] = (j.get("description") or "")[:1800]
        jobs.append(row)
    data = dict(
        jobs=jobs, status=status,
        sweep=load_yaml("portals.yaml").get("sweep", []),
        repo=profile["dashboard"].get("repo", ""),
        new_window_hours=profile["dashboard"]["new_window_hours"],
        generated_at=datetime.now(timezone.utc).isoformat(),
        health=dict(total=len(health), ok=sum(1 for v in health.values() if v.get("ok")),
                    failing=sorted(k for k, v in health.items() if not v.get("ok"))),
    )
    # Plain substitution, not Jinja: the page's JavaScript is full of ${{...}} that a template engine would misread
    title = profile["dashboard"]["title"].replace("<", "&lt;")
    html = (TEMPLATE.read_text().replace("{{ title }}", title)
            .replace("{{ data_json }}", json.dumps(data, ensure_ascii=False).replace("</", "<\\/")))
    out = out or ROOT / "docs" / "index.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(html)
    return out
