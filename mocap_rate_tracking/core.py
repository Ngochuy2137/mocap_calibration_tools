"""Shared logic of mocap_rate_tracking: read frames from vrpn_stream, and count lost frames.

A frame is one row: stamp, receive, x, y, z, qx, qy, qz, qw
  stamp    time Motive took the frame (s, Motive PC clock)
  receive  time this computer got it (s, monotonic clock of this computer)
A frame is lost when two stamps are more than 1.5 frame periods apart. The time between
those two frames is a gap. For a gap of at most MAX_FILL s, one estimated row is added per
lost frame: its stamp, receive time and pose lie on a straight line between the frames
around the gap (rows get a 10th value, interpolated: 0 = frame from Motive, 1 = estimated,
and an 11th, the Start / Pause flag below).
The maps draw estimated points red and hollow. A longer gap gets no estimated rows: the
maps draw it as a dashed red line. Estimated rows never count as frames received.

A frame is late when it is not lost (its stamp is at most 1.5 periods after the one before)
but it reached this computer more than 1.5 periods after the frame before it. Its delay is
that receive gap minus the stamp gap. Late frames come from the network (for example Wi-Fi),
not from the cameras.

Start / Pause: a frame is scored (counted in the numbers) only while started and inside the
scoring zone. Frames that are not scored are still kept, drawn gray and saved, with a flag
(FLAG_OFF, FLAG_ON, FLAG_RESTART = first frame after a Start). The paused time never counts
as lost frames.

Scoring zone: {"quad": [[x, y] x 4], "z": [min, max]} (metres; z optional, null = no limit).
The quad is a four-sided area on the floor (top view x-y). The numbers of the session (frames,
lost frames, gaps, late frames) count only frames inside the zone; a gap counts when the frame before it
or the frame after it is inside. With zone_only off, the zone is kept but not used (every
started frame is scored). The maps still show every frame.
"""
import collections
import ctypes
import signal
import subprocess
import threading
import time

GOOD, BAD = 0, 2           # colour of a point: green (frame from Motive) or red (estimated)
MAX_FILL = 0.5             # s: gaps up to this long are filled with estimated rows
RATE_WINDOW = 0.2          # s: a point of the rate line is the frames received in this window,
                           # drawn at the middle of the window (so a drop shows where frames were lost)
STATUS_WINDOW = 0.5        # s: the status and the Rate number use the frames of the last 0.5 s
HISTORY = 30.0             # s of rate history kept for the live chart
FLAG_OFF, FLAG_ON, FLAG_RESTART = 0, 1, 2   # per frame: paused, started, first frame after a Start


def in_zone(zone, x, y, z):
    """True if the point is inside the scoring zone (no zone: everywhere)."""
    if not zone:
        return True
    lo, hi = zone.get("z") or (None, None)
    if (lo is not None and z < lo) or (hi is not None and z > hi):
        return False
    quad = zone.get("quad")
    if not quad:
        return True
    inside = False   # ray casting: count the edges crossed by a ray from the point to +x
    for (x1, y1), (x2, y2) in zip(quad, quad[-1:] + quad[:-1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def late_delay(a, b, period):
    """Delay (s) of frame b when it is late after frame a, else 0.0: the receive gap minus
    the stamp gap, when the receive gap is more than 1.5 periods."""
    recv_gap = b[1] - a[1]
    if recv_gap <= 1.5 * period:
        return 0.0
    return max(recv_gap - (b[0] - a[0]), 0.0)


class Session:
    """Frames since the last clear (one session), with lost and late frames, gaps and the rate.

    Start / Pause: a frame is scored only while started and (with zone_only) inside the zone.
    Every frame is kept, scored or not, with a flag (row[10], see FLAG_*), so the maps can draw
    the frames that are not scored gray and a save gives the same numbers. A gap counts only
    between two started frames with no Start in between, so the paused time is never lost
    frames. The zone and zone_only belong to the session: they can change only before the first
    Start of the session (set_zone)."""

    def __init__(self, fps, history=HISTORY, zone=None, zone_only=True):
        self.fps, self.period, self.history = fps, 1.0 / fps, history
        self.zone, self.zone_only = zone or None, bool(zone_only)
        self.epoch = 0
        self.started = False       # Start / Pause (kept across clear)
        self.clear()

    def clear(self):
        self.epoch += 1            # clients reload everything when this changes
        self.rows = []             # 11 values: frame (9), interpolated, flag (FLAG_*)
        self.log = []              # [receive, x, y, z, colour, interpolated, scored] per row
        # [receive, x, y, z, lost frames, x2, y2, z2, scored] per gap: the last frame before it
        # (receive, x, y, z) and the first frame after it (x2, y2, z2)
        self.gaps = []
        self.rate = collections.deque()   # [time, Hz]
        self.frames = self.lost = 0       # started frames, everywhere ("all" in stats)
        self.zframes = self.zlost = self.zgaps = 0   # scored: started and inside the zone
        self.late = self.zlate = 0
        self.late_max = self.zlate_max = 0.0         # longest delay of a late frame (s)
        self.ever_started = self.started             # the zone is fixed after the first Start
        self.last = None           # last frame added: (row, receive time, flag, inside)
        self.seen = None           # last frame received (status, position)
        self._fresh = self.started  # the next frame is the first one after a Start
        self.hz = 0.0              # rate of the last STATUS_WINDOW s
        self._recv = collections.deque()

    def inside(self, x, y, z):
        """True when a started frame here is scored: inside the zone, or zone_only is off."""
        return not self.zone_only or in_zone(self.zone, x, y, z)

    def set_started(self, started):
        """Start or pause scoring. The first frame after a Start gets FLAG_RESTART."""
        started = bool(started)
        if started and not self.started:
            self._fresh = True
            self.ever_started = True
        self.started = started

    def set_zone(self, zone, zone_only):
        """Change the zone of this session: only before its first Start (ValueError after)."""
        if self.ever_started:
            raise ValueError("A session uses one zone: save the session, press Pause and Clear, "
                             "then change the zone.")
        self.zone, self.zone_only = zone or None, bool(zone_only)

    def add(self, row, recv=None, flag=None):
        """Add one frame. recv, if given, is the real receive time, used only for late frames
        (replay puts the stamp in row[1], so the maps and the rate line use the Motive clock).
        flag: FLAG_* from a save; None = from Start / Pause now."""
        stamp, x, y, z = row[0], *row[2:5]
        recv = row[1] if recv is None else recv
        if flag is None:
            flag = (FLAG_RESTART if self._fresh else FLAG_ON) if self.started else FLAG_OFF
            if self.started:
                self._fresh = False
        self.seen = row
        inside = self.inside(x, y, z)
        scored = flag != FLAG_OFF and inside
        last = self.last
        # the frame before counts only if both are started with no Start between them
        linked = last is not None and flag == FLAG_ON and last[2] != FLAG_OFF
        if linked:
            gap = stamp - last[0][0]
            if gap > 1.5 * self.period:
                n = int(round(gap / self.period - 1))
                gscored = inside or last[3]
                self.lost += n
                self.gaps.append([last[0][1], *last[0][2:5], n, x, y, z, int(gscored)])
                if gap <= MAX_FILL + 1e-9:
                    self._fill(last[0], row, n, gscored)
                if gscored:
                    self.zlost += n
                    self.zgaps += 1
            else:
                delay = late_delay((last[0][0], last[1]), (stamp, recv), self.period)
                if delay:
                    self.late += 1
                    self.late_max = max(self.late_max, delay)
                    if inside:
                        self.zlate += 1
                        self.zlate_max = max(self.zlate_max, delay)
        if flag != FLAG_OFF:
            self.frames += 1
            if inside:
                self.zframes += 1
        self.log.append([row[1], x, y, z, GOOD, 0, int(scored)])
        self.rows.append((*row[:9], 0, flag))
        self._recv.append(row[1])
        self.last = (row, recv, flag, inside)

    def _fill(self, a, b, n, scored):
        """Add n estimated rows between frames a and b: each value on a straight line between
        them (the quaternion is normalised, and turned to the same side as a's first)."""
        qa, qb = a[5:9], b[5:9]
        if sum(u * v for u, v in zip(qa, qb)) < 0:
            qb = [-v for v in qb]
        for k in range(1, n + 1):
            f = k / (n + 1)
            v = [a[i] + f * (b[i] - a[i]) for i in range(5)]
            q = [u + f * (w - u) for u, w in zip(qa, qb)]
            m = sum(c * c for c in q) ** 0.5 or 1.0
            row = (*v, *[c / m for c in q], 1, FLAG_ON)
            self.rows.append(row)
            self.log.append([row[1], row[2], row[3], row[4], BAD, 1, int(scored)])

    def sample_rate(self, now):
        """Add one point to the rate line: frames received in the last RATE_WINDOW s, at the middle
        of that window (now - RATE_WINDOW / 2), so the line has no delay against the maps. Returns
        the rate of the last STATUS_WINDOW s (self.hz), for the status."""
        while self._recv and self._recv[0] <= now - STATUS_WINDOW:
            self._recv.popleft()
        self.hz = hz = len(self._recv) / STATUS_WINDOW
        n = 0
        for t in reversed(self._recv):   # frames of the last RATE_WINDOW s (newest at the right)
            if t <= now - RATE_WINDOW:
                break
            n += 1
        self.rate.append([now - RATE_WINDOW / 2, n / RATE_WINDOW])
        while self.rate and self.rate[0][0] < now - self.history:
            self.rate.popleft()
        return hz

    def status(self, now):
        if self.seen is None:
            return "WAITING"
        if now - self.seen[1] > 0.2:
            return "NO DATA"
        if self.rate and self.hz < 0.95 * self.fps:
            return "LOW RATE"
        return "OK"

    def scoring(self):
        """paused, waiting (started, the body is outside the zone) or scoring."""
        if not self.started:
            return "paused"
        if self.seen is not None and not self.inside(*self.seen[2:5]):
            return "waiting"
        return "scoring"

    def stats(self, now):
        total, ztotal = self.frames + self.lost, self.zframes + self.zlost
        return {"status": self.status(now), "hz": self.hz,
                # scored: started and inside the zone (or everywhere when zone_only is off)
                "frames": self.zframes, "lost": self.zlost,
                "lost_percent": round(100 * self.zlost / ztotal, 1) if ztotal else 0.0,
                "gaps": self.zgaps, "zone": self.zone, "zone_only": self.zone_only,
                # late frames: received more than 1.5 periods after the frame before (network)
                "late": self.zlate, "late_max_ms": round(1000 * self.zlate_max, 1),
                "late_percent": round(100 * self.zlate / self.zframes, 1) if self.zframes else 0.0,
                # started frames everywhere, inside the zone or not
                "all": {"frames": self.frames, "lost": self.lost, "gaps": len(self.gaps),
                        "lost_percent": round(100 * self.lost / total, 1) if total else 0.0,
                        "late": self.late, "late_max_ms": round(1000 * self.late_max, 1),
                        "late_percent": round(100 * self.late / self.frames, 1) if self.frames else 0.0},
                "started": self.started, "scoring": self.scoring(),
                "zone_locked": self.ever_started,
                "last": list(self.seen[2:5]) if self.seen else None,
                "since_last": round(now - self.seen[1], 2) if self.seen else None}


def replay(rows, fps, step=0.1, zone=None, zone_only=True):
    """Session of saved frames (10 values: frame, flag), on the Motive clock (stamp), with a rate
    point every step s. Late frames still use the saved receive times (row[1])."""
    s = Session(fps, history=float("inf"), zone=zone, zone_only=zone_only)

    def add(row):
        s.add((row[0], row[0], *row[2:9]), recv=row[1], flag=int(row[9]))

    if not rows:
        return s
    # Only full windows: the first point is RATE_WINDOW / 2 after the first frame, the last one
    # RATE_WINDOW / 2 before the last frame (no false drop at the start and the end).
    t, end, i = rows[0][0], rows[-1][0], 0
    while i < len(rows) and rows[i][0] < t + RATE_WINDOW:   # frames of the first window
        add(rows[i])
        i += 1
    t += RATE_WINDOW
    while t <= end + 1e-9:
        while i < len(rows) and rows[i][0] <= t:
            add(rows[i])
            i += 1
        s.sample_rate(t)
        t += step
    for row in rows[i:]:   # frames after the last rate point
        add(row)
    return s


def die_with_parent():
    """preexec_fn for subprocess.Popen: the kernel sends SIGTERM to the child when this program
    ends, however it ends (Ctrl+C, kill -9, or an error at start). Linux only (prctl)."""
    ctypes.CDLL("libc.so.6").prctl(1, signal.SIGTERM)   # 1 = PR_SET_PDEATHSIG


class Stream:
    """Runs vrpn_stream and gives each frame to on_row. Restarts it if it stops."""

    def __init__(self, binary, target, on_row):
        self.binary, self.target, self.on_row = str(binary), target, on_row
        self.proc, self.running = None, True
        self.restarts = 0
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while self.running:
            self.proc = subprocess.Popen([self.binary, self.target], stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, text=True, bufsize=1,
                                         preexec_fn=die_with_parent)
            for line in self.proc.stdout:
                try:
                    row = tuple(float(v) for v in line.split(","))
                except ValueError:
                    continue
                if len(row) == 9:
                    self.on_row(row)
            self.proc.wait()
            if self.running:
                self.restarts += 1
                time.sleep(2)

    def stop(self):
        self.running = False
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGINT)
            try:
                self.proc.wait(2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
