"""python -m jobradar <command>

  run        harvest + score + rebuild dashboard + send a digest if one is due
  serve      local dashboard on the Mac (http://localhost:8765)
  prefill ID open and prefill an application form (stops before Submit)
  digest     send the email digest now (--dry-run writes data/last_digest.html)
  add URL    detect a company's ATS from its careers page and add it
  doctor     check every source and print what answers
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv=None):
    ap = argparse.ArgumentParser(prog="jobradar")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--offline", type=Path, help="read fixture JSON files instead of the network")
    r.add_argument("--no-llm", action="store_true")
    r.add_argument("--no-email", action="store_true")
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--no-browser", action="store_true")
    p = sub.add_parser("prefill")
    p.add_argument("job_id")
    d = sub.add_parser("digest")
    d.add_argument("--dry-run", action="store_true")
    a = sub.add_parser("add")
    a.add_argument("url")
    a.add_argument("--name")
    a.add_argument("--stage", default="", choices=["", "early", "growth", "enterprise"])
    sub.add_parser("doctor")
    args = ap.parse_args(argv)

    if args.cmd == "run":
        from . import notify, pipeline, render
        db, new = pipeline.run(offline_dir=args.offline, use_llm=not args.no_llm)
        render.build()
        from .pipeline import load_yaml
        if not args.no_email and load_yaml("profile.yaml")["email"].get("enabled"):
            try:
                notify.instant(new)
                notify.digest()
            except RuntimeError as e:
                print("email skipped:", e)
    elif args.cmd == "serve":
        from . import serve
        serve.main(args.port, not args.no_browser)
    elif args.cmd == "prefill":
        from . import prefill
        prefill.main(args.job_id)
    elif args.cmd == "digest":
        from . import notify
        notify.digest(force=True, dry_run=args.dry_run)
    elif args.cmd == "add":
        add_company(args)
    elif args.cmd == "doctor":
        doctor()


def add_company(args):
    import re
    from . import sources
    from .pipeline import CONFIG
    hit = sources.discover(args.url)
    if not hit:
        sys.exit("No supported ATS found on that page. Add it by hand in config/companies.yaml.")
    ats, slug = hit
    name = args.name or re.sub(r"[-_]+", " ", slug.split("|")[0]).title()
    rows = sources.ATS[ats]({"name": name, "slug": slug})
    line = f"  - {{ name: {name}, ats: {ats}, slug: \"{slug}\", stage: {args.stage or 'growth'} }}\n"
    path = CONFIG / "companies.yaml"
    if slug in path.read_text():
        sys.exit(f"{name} ({ats}:{slug}) is already listed.")
    with path.open("a") as f:
        f.write(line)
    print(f"Added {name}: {ats}/{slug}, {len(rows)} open roles right now.")


def doctor():
    from . import sources
    from .pipeline import load_yaml
    rows = [(c["name"], lambda c=c: sources.ATS[c["ats"]](c)) for c in load_yaml("companies.yaml")["companies"]]
    rows += [(f"portal: {p['name']}", lambda p=p: sources.PORTALS[p["type"]](p)) for p in load_yaml("portals.yaml")["portals"]]
    bad = 0
    for name, fn in rows:
        try:
            n = len(fn())
            print(f"  ok    {n:5d}  {name}")
        except Exception as e:
            bad += 1
            print(f"  FAIL         {name}: {type(e).__name__}: {str(e)[:100]}")
    print(f"\n{len(rows) - bad}/{len(rows)} sources answering.")


if __name__ == "__main__":
    main()
