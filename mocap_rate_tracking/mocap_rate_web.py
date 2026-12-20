"""Web version of mocap_rate_tracking: live mocap frame rate and lost frames in a browser.

Run it on the computer that receives the Motive VRPN stream (the tool computer). It reads one rigid
body, and serves a web page with:
- Live: the frame rate and the height z over the last 30 s, maps of where frames were lost,
  and the buttons Clear (start a new survey) and Save (keep the frames since the last clear);
- Saved: the saved surveys, with their charts; rename, delete, download the CSV.

Who can open it: only computers in the allowed networks (default: the mocap network
192.168.1.0/24, and this computer itself), and only after login with the password.
Set the password once with --set-password; it is stored as a salted hash in
~/.config/mocap_calibration_tools/web_password (not in this repository).

Example, from the root of this repository:
  python3 mocap_rate_tracking/mocap_rate_web.py --set-password
  python3 mocap_rate_tracking/mocap_rate_web.py --body box --server 192.168.1.10
Then open http://localhost:8780 on this computer, or http://<its mocap IP>:8780 on another
computer of the mocap network.
"""
import argparse
import getpass
import hashlib
import hmac
import http.server
import ipaddress
import json
import os
import secrets
import sys
import threading
import time
import urllib.parse
from pathlib import Path

import core
import saves

ROOT = Path(__file__).resolve().parent.parent
WEB = Path(__file__).resolve().parent / "web"
PASSWORD_FILE = Path.home() / ".config" / "mocap_calibration_tools" / "web_password"
SESSION_HOURS = 12
MAX_MAP_POINTS = 30000   # older frames are thinned to this many points when a page loads


# ---------------------------------------------------------------- password and sessions
def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000).hex()
    return f"{salt}${digest}"


def check_password(password, stored):
    salt, _ = stored.split("$", 1)
    return hmac.compare_digest(hash_password(password, salt), stored)


def set_password():
    first = getpass.getpass("New password for the mocap_rate_tracking web page: ")
    if not first:
        sys.exit("The password is empty. Nothing changed.")
    if getpass.getpass("Same password again: ") != first:
        sys.exit("The two passwords are different. Nothing changed.")
    PASSWORD_FILE.parent.mkdir(parents=True, exist_ok=True)
    PASSWORD_FILE.write_text(hash_password(first) + "\n")
    os.chmod(PASSWORD_FILE, 0o600)
    print(f"Saved the password hash to {PASSWORD_FILE}")


# ---------------------------------------------------------------- shared state
class Tracker:
    """The live survey, shared by every browser. All access goes through self.lock."""

    def __init__(self, args):
        self.args, self.lock = args, threading.Lock()
        self.survey = core.Survey(args.fps)
        self.stream = None
        self.saved_cache = {}

    def start(self):
        binary = ROOT / "build" / "vrpn_stream"
        if not binary.is_file():
            sys.exit(f"{binary} is missing: run build.sh first")
        self.stream = core.Stream(binary, f"{self.args.body}@{self.args.server}", self.on_row)
        threading.Thread(target=self._sample, daemon=True).start()

    def on_row(self, row):
        with self.lock:
            self.survey.add(row)

    def _sample(self):
        while True:
            time.sleep(0.1)
            with self.lock:
                self.survey.sample_rate(time.monotonic())

    def snapshot(self):
        with self.lock:
            s, now = self.survey, time.monotonic()
            log = thin(s.log, now - core.HISTORY)
            return {"epoch": s.epoch, "now": now, "fps": s.fps, "body": self.args.body,
                    "server": self.args.server, "history": core.HISTORY, "stats": s.stats(now),
                    "rate": [list(p) for p in s.rate], "log": rnd(log), "gaps": rnd(s.gaps),
                    "cursor": [len(s.log), len(s.gaps), s.rate[-1][0] if s.rate else 0.0]}

    def changes(self, epoch, cursor):
        """New frames, gaps and rate points after cursor, or a reset if the survey was cleared."""
        with self.lock:
            s, now = self.survey, time.monotonic()
            if epoch != s.epoch:
                return {"reset": True}, cursor
            li, gi, rt = cursor
            msg = {"now": now, "stats": s.stats(now), "log": rnd(s.log[li:]), "gaps": rnd(s.gaps[gi:]),
                   "rate": [list(p) for p in s.rate if p[0] > rt]}
            return msg, [len(s.log), len(s.gaps), s.rate[-1][0] if s.rate else rt]

    def clear(self):
        with self.lock:
            self.survey.clear()

    def save(self, name):
        with self.lock:
            s = self.survey
            rows, frames, lost = list(s.rows), s.frames, s.lost
        folder = saves.new_save(self.saves_dir(), rows, frames, lost, name)
        return {"name": folder.name, "frames": frames}

    def saves_dir(self):
        return Path(self.args.out) / "saves"

    def saved_detail(self, name):
        folder = saves.folder_of(self.saves_dir(), name)
        key = (folder.name, (folder / "data.csv").stat().st_mtime)
        if key not in self.saved_cache:
            rows = saves.load_rows(folder)
            s = core.replay(rows, self.args.fps)
            t0 = rows[0][0] if rows else 0.0
            self.saved_cache = {key: {"info": saves.info(folder), "t0": t0, "fps": s.fps,
                                      "rate": [list(p) for p in s.rate],
                                      "log": rnd(thin(s.log, float("inf"))), "gaps": rnd(s.gaps),
                                      "stats": s.stats(rows[-1][0] if rows else 0.0)}}
        return self.saved_cache[key]


def thin(log, keep_after):
    """All frames received after keep_after; older ones thinned to about MAX_MAP_POINTS."""
    old = [p for p in log if p[0] < keep_after]
    new = log[len(old):]
    step = max(1, -(-len(old) // MAX_MAP_POINTS))
    return old[::step] + new


def rnd(items):
    return [[round(v, 4) for v in p] for p in items]


# ---------------------------------------------------------------- web server
class Handler(http.server.BaseHTTPRequestHandler):
    tracker = None
    allowed = []
    password = ""
    sessions = {}   # token -> expiry time

    def log_message(self, *a):
        pass

    # --- helpers
    def client_allowed(self):
        ip = ipaddress.ip_address(self.client_address[0])
        return ip.is_loopback or any(ip in net for net in self.allowed)

    def logged_in(self):
        cookie = self.headers.get("Cookie", "")
        for part in cookie.split(";"):
            k, _, v = part.strip().partition("=")
            if k == "mrt_session" and self.sessions.get(v, 0) > time.time():
                return True
        return False

    def send(self, code, body, ctype="application/json", headers=()):
        data = body if isinstance(body, bytes) else (json.dumps(body) if ctype == "application/json" else body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text") or ctype.endswith("json") else ""))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def file(self, path, ctype):
        self.send(200, path.read_bytes(), ctype)

    def body_json(self):
        n = int(self.headers.get("Content-Length", 0) or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n < 100_000 else {}

    # --- routes
    def do_GET(self):
        if not self.client_allowed():
            return self.send(403, "Forbidden: this page is only for the mocap network.", "text/plain")
        path = urllib.parse.urlparse(self.path).path
        if path == "/login":
            return self.file(WEB / "login.html", "text/html")
        if path in ("/style.css",):
            return self.file(WEB / "style.css", "text/css")
        if not self.logged_in():
            if path.startswith("/api/"):
                return self.send(401, {"error": "login needed"})
            return self.send(303, b"", "text/plain", [("Location", "/login")])
        if path == "/":
            return self.file(WEB / "index.html", "text/html")
        if path in ("/app.js", "/charts.js"):
            return self.file(WEB / path[1:], "text/javascript")
        if path == "/api/snapshot":
            return self.send(200, self.tracker.snapshot())
        if path == "/api/events":
            return self.events()
        if path == "/api/saves":
            return self.send(200, saves.list_saves(self.tracker.saves_dir()))
        if path.startswith("/api/saves/"):
            parts = path.split("/")
            name = urllib.parse.unquote(parts[3])
            try:
                if len(parts) == 4:
                    return self.send(200, self.tracker.saved_detail(name))
                if len(parts) == 5 and parts[4] == "data.csv":
                    folder = saves.folder_of(self.tracker.saves_dir(), name)
                    return self.send(200, (folder / "data.csv").read_bytes(), "text/csv",
                                     [("Content-Disposition", f'attachment; filename="{folder.name}.csv"')])
            except (ValueError, FileNotFoundError):
                return self.send(404, {"error": "no such save"})
        return self.send(404, {"error": "not found"})

    def do_POST(self):
        if not self.client_allowed():
            return self.send(403, {"error": "only for the mocap network"})
        # A custom header that a form on another site cannot send: blocks cross-site requests.
        if self.headers.get("X-Requested-By") != "mocap_rate_web":
            return self.send(400, {"error": "missing header"})
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/login":
            pw = str(self.body_json().get("password", ""))
            if not check_password(pw, self.password):
                time.sleep(1)   # slows down guessing
                return self.send(401, {"error": "Wrong password."})
            token = secrets.token_urlsafe(32)
            now = time.time()
            for t in [t for t, exp in self.sessions.items() if exp < now]:
                del self.sessions[t]
            self.sessions[token] = now + SESSION_HOURS * 3600
            cookie = f"mrt_session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_HOURS * 3600}"
            return self.send(200, {"ok": True}, headers=[("Set-Cookie", cookie)])
        if not self.logged_in():
            return self.send(401, {"error": "login needed"})
        try:
            if path == "/api/logout":
                for part in self.headers.get("Cookie", "").split(";"):
                    k, _, v = part.strip().partition("=")
                    if k == "mrt_session":
                        self.sessions.pop(v, None)
                return self.send(200, {"ok": True}, headers=[("Set-Cookie", "mrt_session=; Path=/; Max-Age=0")])
            if path == "/api/clear":
                self.tracker.clear()
                return self.send(200, {"ok": True})
            if path == "/api/save":
                name = (self.body_json().get("name") or "").strip() or None
                return self.send(200, self.tracker.save(name))
            if path.startswith("/api/saves/"):
                parts = path.split("/")
                name = urllib.parse.unquote(parts[3])
                if len(parts) == 5 and parts[4] == "rename":
                    new = saves.rename(self.tracker.saves_dir(), name, self.body_json().get("name", "").strip())
                    return self.send(200, {"name": new.name})
                if len(parts) == 5 and parts[4] == "delete":
                    saves.delete(self.tracker.saves_dir(), name)
                    return self.send(200, {"ok": True})
        except ValueError as e:
            return self.send(400, {"error": str(e)})
        except FileExistsError as e:
            return self.send(409, {"error": f"{e} already exists."})
        except FileNotFoundError:
            return self.send(404, {"error": "No such save."})
        return self.send(404, {"error": "not found"})

    def events(self):
        """Server-sent events: 10 messages per second with the new data."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        epoch = int(q.get("epoch", ["0"])[0])
        cursor = [int(q.get("li", ["0"])[0]), int(q.get("gi", ["0"])[0]), float(q.get("rt", ["0"])[0])]
        try:
            while self.logged_in():
                msg, cursor = self.tracker.changes(epoch, cursor)
                self.wfile.write(f"data: {json.dumps(msg)}\n\n".encode())
                self.wfile.flush()
                if msg.get("reset"):
                    return
                time.sleep(0.1)
        except (BrokenPipeError, ConnectionResetError):
            pass


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--body", default="box", help="rigid body name in Motive (default: box)")
    p.add_argument("--server", default="192.168.1.10", help="Motive PC IP address (default: 192.168.1.10)")
    p.add_argument("--fps", type=float, default=120.0, help="Motive frame rate (default: 120)")
    p.add_argument("--port", type=int, default=8780, help="web port (default: 8780)")
    p.add_argument("--allow", default="192.168.1.0/24",
                   help="networks that may open the page, comma separated (default: 192.168.1.0/24); "
                        "this computer itself is always allowed")
    p.add_argument("--out", default=str(ROOT / "recordings"), help="folder for the saves (saves/ inside it)")
    p.add_argument("--set-password", action="store_true", help="set the login password, then exit")
    args = p.parse_args()

    if args.set_password:
        return set_password()
    if not PASSWORD_FILE.is_file():
        sys.exit(f"No password yet. Set one first:\n  {sys.executable} {sys.argv[0]} --set-password")
    Handler.password = PASSWORD_FILE.read_text().strip()
    Handler.allowed = [ipaddress.ip_network(n.strip()) for n in args.allow.split(",") if n.strip()]
    Handler.tracker = Tracker(args)
    Handler.tracker.start()
    server = http.server.ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    server.daemon_threads = True
    print(f"Reading {args.body}@{args.server}. Open http://localhost:{args.port} "
          f"(allowed networks: {args.allow}, and this computer). Ctrl+C stops.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        Handler.tracker.stream.stop()
        print("stopped")


if __name__ == "__main__":
    main()
