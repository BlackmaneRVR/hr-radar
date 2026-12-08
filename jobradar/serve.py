"""Local dashboard for the Mac: http://localhost:8765

Pulls the latest results from GitHub, serves the dashboard, records
Applied / Saved / Skipped back into data/status.json (and pushes it so the
cloud digests stop showing those roles), and launches form prefill.
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import render
from .pipeline import ROOT, load_json, save_json

LOCK = threading.Lock()


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def in_repo():
    return git("rev-parse", "--is-inside-work-tree").returncode == 0


def sync_down():
    if in_repo():
        r = git("pull", "--rebase", "--autostash", "-q")
        if r.returncode:
            print("git pull failed (working offline):", r.stderr.strip()[:200])


def sync_up(msg):
    if not in_repo():
        return
    with LOCK:
        git("add", "data/status.json")
        if git("diff", "--cached", "--quiet").returncode:
            git("commit", "-q", "-m", msg)
            git("pull", "--rebase", "--autostash", "-q")
            r = git("push", "-q")
            if r.returncode:
                print("push failed, will retry next time:", r.stderr.strip()[:200])


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/ping":
            return self._json({"ok": True})
        if self.path == "/api/status":
            return self._json(load_json("status.json", {}))
        if self.path in ("/", "/index.html"):
            sync_down()
            out = render.build()
            body = out.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        self.send_error(404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/api/status":
            with LOCK:
                s = load_json("status.json", {})
                if req.get("status"):
                    s[req["id"]] = {"status": req["status"], "at": req.get("at") or datetime.now(timezone.utc).isoformat()}
                else:
                    s.pop(req["id"], None)
                save_json("status.json", s)
            threading.Thread(target=sync_up, args=(f"status: {req.get('status')} {req['id']}",), daemon=True).start()
            return self._json({"ok": True})
        if self.path == "/api/prefill":
            try:
                import playwright  # noqa: F401
            except ImportError:
                return self._json({"ok": False, "error": "Prefill needs Playwright: run ./setup_mac.sh once"})
            subprocess.Popen([sys.executable, "-m", "jobradar", "prefill", req["id"]], cwd=ROOT)
            return self._json({"ok": True})
        self.send_error(404)


def main(port=8765, open_browser=True):
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://localhost:{port}"
    print(f"The Radar is running at {url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
