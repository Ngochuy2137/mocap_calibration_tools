"""Web version of mocap_rate_tracking: live mocap frame rate and lost frames in a browser.

Run it on the computer that receives the Motive VRPN stream. It reads one rigid
body (--body at the start; the page can switch to another body), and serves a web page with:
- Live: the frame rate and the height z over the last 30 s, maps of where frames were lost,
  and the buttons Clear (start a new session) and Save (keep the frames since the last clear);
- Saved: the saved sessions, with their charts; rename, delete, download the CSV.

Who can open it: this computer and the computers in the allowed networks (default: the
private networks 10.0.0.0/8, 172.16.0.0/12 and 192.168.0.0/16). There is no login. Every computer that can open the page can
change data (Save, Clear, Rename, Delete). With --view-only-others, only this computer can
change data and the other computers can only view.

Example, from the root of this repository:
  python3 mocap_rate_tracking/mocap_rate_web.py --body box --server <Motive PC IP>
Then open http://localhost:8780 on this computer, or http://<its mocap IP>:8780 on another
computer of the mocap network.
"""
import argparse
import http.server
import ipaddress
import json
import re
import signal
import sys
import threading
import time
import urllib.parse
from pathlib import Path

import core
import saves

ROOT = Path(__file__).resolve().parent.parent
WEB = Path(__file__).resolve().parent / "web"
MAX_MAP_POINTS = 30000   # older frames are thinned to this many points when a page loads
RATE_KEEP = 3600.0       # s of rate history kept, so the page can scroll back in time
# A rigid body name as Motive shows it. No '@': it would break the VRPN address <body>@<server>.
BODY_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\- ]{0,63}")


# ---------------------------------------------------------------- shared state
class Tracker:
    """The live session, shared by every browser. All access goes through self.lock."""

    def __init__(self, args):
        self.args, self.lock = args, threading.Lock()
        self.session = core.Session(args.fps, history=RATE_KEEP, zone=self.zone(), zone_only=self.zone_only())
        self.stream = None
        self.stream_id = 0        # frames from an older stream (before a body switch) are dropped
        self.saved_cache = {}

    def start(self):
        binary = ROOT / "build" / "vrpn_stream"
        if not binary.is_file():
            sys.exit(f"{binary} is missing: run build.sh first")
        self.binary = binary
        self._open_stream()
        threading.Thread(target=self._sample, daemon=True).start()

    def _open_stream(self):
        self.stream_id += 1
        sid = self.stream_id
        self.stream = core.Stream(self.binary, f"{self.args.body}@{self.args.server}",
                                  lambda row: self.on_row(row, sid))

    def on_row(self, row, sid):
        with self.lock:
            if sid == self.stream_id:
                self.session.add(row)

    def set_body(self, name):
        """Read another rigid body. The current session is cleared, so save it first."""
        name = (name or "").strip()
        if not BODY_NAME.fullmatch(name):
            raise ValueError("Body name: 1 to 64 letters, digits, spaces, '.', '_' or '-' "
                             "(first: letter or digit), as the rigid body is named in Motive.")
        with self.lock:
            if name == self.args.body:
                return {"body": name}
            old = self.stream
            self.args.body = name
            self._open_stream()      # new stream_id: frames still coming from the old one are dropped
            self.session.set_started(False)   # a new body starts paused
            self.session.clear()
        old.stop()
        print(f"Now reading {name}@{self.args.server}", flush=True)
        return {"body": name}

    def _sample(self):
        while True:
            time.sleep(0.1)
            with self.lock:
                self.session.sample_rate(time.monotonic())

    def snapshot(self):
        with self.lock:
            s, now = self.session, time.monotonic()
            log = thin(s.log, now - core.HISTORY)
            return {"epoch": s.epoch, "now": now, "fps": s.fps, "body": self.args.body,
                    "server": self.args.server, "history": core.HISTORY, "keep": RATE_KEEP,
                    "stats": s.stats(now), "rate": rnd(s.rate), "log": rnd(log), "gaps": rnd(s.gaps),
                    "cursor": [len(s.log), len(s.gaps), s.rate[-1][0] if s.rate else 0.0]}

    def changes(self, epoch, cursor):
        """New frames, gaps and rate points after cursor, or a reset if the session was cleared."""
        with self.lock:
            s, now = self.session, time.monotonic()
            if epoch != s.epoch:
                return {"reset": True}, cursor
            li, gi, rt = cursor
            msg = {"now": now, "stats": s.stats(now), "log": rnd(s.log[li:]), "gaps": rnd(s.gaps[gi:]),
                   "rate": [list(p) for p in s.rate if p[0] > rt]}
            return msg, [len(s.log), len(s.gaps), s.rate[-1][0] if s.rate else rt]

    def clear(self):
        with self.lock:
            self.session.clear()

    def set_started(self, started):
        """Start or pause scoring (see core.py). Every browser sees it in stats.started and
        stats.scoring (paused, waiting or scoring)."""
        with self.lock:
            self.session.set_started(started)
            return {"started": self.session.started}

    def save(self, name):
        with self.lock:
            s = self.session
            rows, frames, lost, body = list(s.rows), s.zframes, s.zlost, self.args.body
            zone, zone_only = s.zone, s.zone_only
        folder = saves.new_save(self.saves_dir(), rows, frames, lost, name, body=body,
                                zone=zone, zone_only=zone_only)
        return {"name": folder.name, "frames": frames}

    def saves_dir(self):
        return Path(self.args.out) / "saves"

    # Axis ranges of the three maps, set by the user on the page and kept in <out>/map_ranges.json:
    # {"xy": [hmin, hmax, vmin, vmax], ...}, metres; null = automatic.
    MAP_KEYS = ("xy", "yz", "xz")

    def ranges_file(self):
        return Path(self.args.out) / "map_ranges.json"

    def map_ranges(self):
        try:
            data = json.loads(self.ranges_file().read_text())
        except (OSError, ValueError):
            return {}
        return {k: v for k, v in data.items() if k in self.MAP_KEYS} if isinstance(data, dict) else {}

    def set_map_range(self, key, values):
        if key not in self.MAP_KEYS:
            raise ValueError("unknown map")
        if not isinstance(values, list) or len(values) != 4:
            raise ValueError("give four values: horizontal min, max, vertical min, max")
        vals = [None if v is None else float(v) for v in values]
        for a, b in ((vals[0], vals[1]), (vals[2], vals[3])):
            if a is not None and b is not None and a >= b:
                raise ValueError("each min must be smaller than its max")
        with self.lock:
            data = self.map_ranges()
            if all(v is None for v in vals):
                data.pop(key, None)
            else:
                data[key] = vals
            f = self.ranges_file()
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=1))
            tmp.replace(f)
        return data

    # Scoring zone (README 3, core.in_zone): the session numbers count only frames inside it.
    # Kept in <out>/score_zone.json: {"quad": [[x, y] x 4], "z": [min, max], "zone_only": bool}
    # (metres). zone_only false: the zone is kept but every started frame is scored.
    def zone_file(self):
        return Path(self.args.out) / "score_zone.json"

    def _zone_data(self):
        try:
            data = json.loads(self.zone_file().read_text())
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def zone(self):
        data = {k: v for k, v in self._zone_data().items() if k in ("quad", "z")}
        return data if data.get("quad") or data.get("z") else None

    def zone_only(self):
        return bool(self._zone_data().get("zone_only", True))

    def zone_info(self):
        with self.lock:
            locked = self.session.ever_started
        return {"zone": self.zone(), "zone_only": self.zone_only(), "locked": locked}

    @staticmethod
    def check_zone(zone):
        """The zone cleaned, or None for the whole space; ValueError if it is not valid."""
        if not zone:
            return None
        if not isinstance(zone, dict):
            raise ValueError("give the zone as {quad: [[x, y] x 4], z: [min, max]}")
        out = {}
        quad = zone.get("quad")
        if quad is not None:
            if not isinstance(quad, list) or len(quad) != 4 or not all(isinstance(p, list) and len(p) == 2 for p in quad):
                raise ValueError("the zone needs 4 corners, each [x, y]")
            quad = [[float(a), float(b)] for a, b in quad]
            area = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(quad, quad[1:] + quad[:1])) / 2
            if abs(area) < 1e-4:
                raise ValueError("the 4 corners make no area")

            def cross(p, q, r, s):   # do segments pq and rs cross?
                d = lambda a, b, c: (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
                return d(p, q, r) * d(p, q, s) < 0 and d(r, s, p) * d(r, s, q) < 0
            if cross(quad[0], quad[1], quad[2], quad[3]) or cross(quad[1], quad[2], quad[3], quad[0]):
                raise ValueError("two sides of the zone cross: put the corners in order around it")
            out["quad"] = quad
        z = zone.get("z")
        if z is not None:
            if not isinstance(z, list) or len(z) != 2:
                raise ValueError("z: give [min, max]")
            lo, hi = [None if a is None else float(a) for a in z]
            if lo is not None and hi is not None and lo >= hi:
                raise ValueError("z: min must be smaller than max")
            if lo is not None or hi is not None:
                out["z"] = [lo, hi]
        return out or None

    def set_zone(self, zone, zone_only=None):
        """Change the zone (and zone_only) of the session and keep it in the file. Only before the
        first Start of the session: a session uses one zone (ValueError)."""
        clean = self.check_zone(zone)
        zone_only = self.zone_only() if zone_only is None else bool(zone_only)
        with self.lock:
            self.session.set_zone(clean, zone_only)
            f = self.zone_file()
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps({**(clean or {}), "zone_only": zone_only}, indent=1))
            tmp.replace(f)
        return self.zone_info()

    def saved_detail(self, name):
        folder = saves.folder_of(self.saves_dir(), name)
        # A save is scored with its own zone; saves without one on the whole space.
        zone, zone_only, zone_saved = saves.load_zone(folder)
        key = (folder.name, (folder / "data.csv").stat().st_mtime)
        if key not in self.saved_cache:
            rows = saves.load_rows(folder)
            s = core.replay(rows, self.args.fps, zone=zone, zone_only=zone_only)
            t0 = rows[0][0] if rows else 0.0
            self.saved_cache = {key: {"info": saves.info(folder), "t0": t0, "fps": s.fps,
                                      "zone": zone, "zone_only": zone_only, "zone_saved": zone_saved,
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
    view_only_others = False

    def log_message(self, *a):
        pass

    # --- helpers
    def client_allowed(self):
        ip = ipaddress.ip_address(self.client_address[0])
        return ip.is_loopback or any(ip in net for net in self.allowed)

    def can_change(self):
        """True if the browser may change data: any allowed computer, or with
        --view-only-others only the browser on this computer."""
        client = self.client_address[0]
        if ipaddress.ip_address(client).is_loopback or client == self.connection.getsockname()[0]:
            return True
        return not self.view_only_others and self.client_allowed()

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
        if path == "/style.css":
            return self.file(WEB / "style.css", "text/css")
        if path == "/":
            return self.file(WEB / "index.html", "text/html")
        if path in ("/app.js", "/charts.js"):
            return self.file(WEB / path[1:], "text/javascript")
        if path == "/api/role":
            return self.send(200, {"can_change": self.can_change()})
        if path == "/api/snapshot":
            return self.send(200, self.tracker.snapshot())
        if path == "/api/map_ranges":
            return self.send(200, self.tracker.map_ranges())
        if path == "/api/zone":
            return self.send(200, self.tracker.zone_info())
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
        if not self.can_change():
            return self.send(403, {"error": "View only: only the computer that runs the tool can change data."})
        path = urllib.parse.urlparse(self.path).path
        try:
            if path == "/api/clear":
                self.tracker.clear()
                return self.send(200, {"ok": True})
            if path == "/api/start":
                return self.send(200, self.tracker.set_started(self.body_json().get("started")))
            if path == "/api/zone":
                b = self.body_json()
                return self.send(200, self.tracker.set_zone(b.get("zone"), b.get("zone_only")))
            if path == "/api/map_ranges":
                b = self.body_json()
                return self.send(200, self.tracker.set_map_range(b.get("map"), b.get("range")))
            if path == "/api/body":
                return self.send(200, self.tracker.set_body(self.body_json().get("body")))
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
            while True:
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
    p.add_argument("--body", default="box", help="rigid body name in Motive at the start (default: box); the page can switch it")
    p.add_argument("--server", required=True, help="Motive PC IP address, for example 192.168.1.10")
    p.add_argument("--fps", type=float, default=120.0, help="Motive frame rate (default: 120)")
    p.add_argument("--port", type=int, default=8780, help="web port (default: 8780)")
    p.add_argument("--allow", default="10.0.0.0/8,172.16.0.0/12,192.168.0.0/16",
                   help="networks that may open the page, comma separated (default: the private networks 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16); "
                        "this computer itself is always allowed")
    p.add_argument("--view-only-others", action="store_true",
                   help="only this computer can change data (Save, Clear, Rename, Delete); "
                        "other computers can only view (default: every allowed computer can change data)")
    p.add_argument("--out", default=str(ROOT / "recordings"), help="folder for the saves (saves/ inside it)")
    args = p.parse_args()

    # Take the port first: if it is busy, stop before vrpn_stream starts.
    try:
        server = http.server.ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    except OSError as e:
        sys.exit(f"Port {args.port} is in use ({e.strerror}). Another copy of this page may run: "
                 f"stop it, or find it with: ss -ltnp | grep :{args.port}")
    server.daemon_threads = True

    def on_term(signum, frame):   # stop cleanly on kill (SIGTERM) as on Ctrl+C
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, on_term)
    Handler.allowed = [ipaddress.ip_network(n.strip()) for n in args.allow.split(",") if n.strip()]
    Handler.view_only_others = args.view_only_others
    Handler.tracker = Tracker(args)
    Handler.tracker.start()
    print(f"Reading {args.body}@{args.server}. Open http://localhost:{args.port} "
          f"(allowed networks: {args.allow}; "
          f"{'only this computer can change data' if args.view_only_others else 'every allowed computer can change data'}). Ctrl+C stops.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        Handler.tracker.stream.stop()
        print("stopped")


if __name__ == "__main__":
    main()
