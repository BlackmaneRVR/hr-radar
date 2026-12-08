"""Optional second opinion from Google Gemini's free tier.

Free: create a key at https://aistudio.google.com (no card, no billing) and
save it as the GEMINI_API_KEY secret. Without a key this module does nothing
and scores stay rule-based.
"""
from __future__ import annotations

import json
import os
import time

import requests

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

PROMPT = """You screen jobs for one candidate. Be strict and specific.

CANDIDATE
{summary}

JOB
Title: {title}
Company: {company}
Location: {location}
Description (truncated):
{description}

Reply with JSON only:
{{"score": <0-100 fit for THIS candidate, penalise recruiting/TA-heavy scope and junior level>,
  "eligible_from_india": "yes" | "no" | "unclear",
  "reason": "<max 18 words: the one thing that makes or breaks this role for her>"}}"""


def review(db: dict, profile: dict, log=print):
    cfg = profile.get("llm", {})
    key = os.environ.get("GEMINI_API_KEY")
    if not (cfg.get("enabled") and key):
        return
    todo = sorted((j for j in db.values()
                   if "llm" not in j and not j.get("stale") and j["rule_score"] >= cfg.get("min_rule_score", 55)),
                  key=lambda j: -j["rule_score"])[: cfg.get("max_jobs_per_run", 15)]
    done = 0
    for j in todo:
        try:
            j["llm"] = ask(key, cfg["model"], cfg["candidate_summary"], j)
            from .pipeline import blend
            j["score"] = blend(j["rule_score"], j["llm"])
            done += 1
        except Exception as e:
            log(f"gemini: stopped after {done} ({type(e).__name__}: {str(e)[:120]})")
            break
        time.sleep(7)                      # free tier is ~10 requests/minute
    if done:
        log(f"gemini reviewed {done} roles")


def ask(key, model, summary, j):
    body = {
        "contents": [{"parts": [{"text": PROMPT.format(
            summary=summary, title=j["title"], company=j["company"], location=j["location"],
            description=j.get("description", "")[:3500])}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
    }
    r = requests.post(API.format(model=model), params={"key": key}, json=body, timeout=60)
    r.raise_for_status()
    text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
    out = json.loads(text)
    out["score"] = max(0, min(100, int(out.get("score", 0))))
    return {k: out.get(k) for k in ("score", "eligible_from_india", "reason")}
