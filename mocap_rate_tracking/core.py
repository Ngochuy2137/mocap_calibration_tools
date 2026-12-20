"""Shared logic of mocap_rate_tracking: read frames from vrpn_stream, and count lost frames.

A frame is one row: stamp, receive, x, y, z, qx, qy, qz, qw
  stamp    time Motive took the frame (s, Motive PC clock)
  receive  time this computer got it (s, monotonic clock of this computer)
A frame is lost when two stamps are more than 1.5 frame periods apart.
"""
import collections
import ctypes
import signal
import subprocess
import threading
import time

GOOD, LOW, BAD = 0, 1, 2   # colour of a point: share of frames received around it
QUALITY_WINDOW = 0.25      # s: the share is measured over this window
RATE_WINDOW = 0.5          # s: the rate is the number of frames received in this window
HISTORY = 30.0             # s of rate history kept for the live chart


def colour_of(share):
    return GOOD if share >= 0.95 else LOW if share >= 0.6 else BAD


class Survey:
    """Frames since the last clear, with lost frames, gaps, point colours and the rate."""

    def __init__(self, fps, history=HISTORY):
        self.fps, self.period, self.history = fps, 1.0 / fps, history
        self.epoch = 0
        self.clear()

    def clear(self):
        self.epoch += 1            # clients reload everything when this changes
        self.rows = []             # raw frames, for saving
        self.log = []              # [receive, x, y, z, colour] per frame
        self.gaps = []             # [receive, x, y, z, lost frames]: last frame before a gap
        self.rate = collections.deque()   # [time, Hz]
        self.frames = self.lost = 0
        self.first = self.last = None
        self._recent = collections.deque()
        self._recv = collections.deque()

    def add(self, row):
        stamp, recv, x, y, z = row[:5]
        if self.last is not None:
            gap = stamp - self.last[0]
            if gap > 1.5 * self.period:
                n = int(round(gap / self.period - 1))
                self.lost += n
                self.gaps.append([self.last[1], *self.last[2:5], n])
        self._recent.append(stamp)
        while self._recent and self._recent[0] <= stamp - QUALITY_WINDOW:
            self._recent.popleft()
        if self.first is None:
            self.first = stamp
        span = min(QUALITY_WINDOW, stamp - self.first + self.period)   # shorter window at the start
        self.log.append([recv, x, y, z, colour_of(len(self._recent) * self.period / span)])
        self.rows.append(row)
        self._recv.append(recv)
        self.frames += 1
        self.last = row

    def sample_rate(self, now):
        """Add one point to the rate line: frames received in the last RATE_WINDOW s."""
        while self._recv and self._recv[0] <= now - RATE_WINDOW:
            self._recv.popleft()
        hz = len(self._recv) / RATE_WINDOW
        self.rate.append([now, hz])
        while self.rate and self.rate[0][0] < now - self.history:
            self.rate.popleft()
        return hz

    def status(self, now):
        if self.last is None:
            return "WAITING"
        if now - self.last[1] > 0.2:
            return "NO DATA"
        if self.rate and self.rate[-1][1] < 0.95 * self.fps:
            return "LOW RATE"
        return "OK"

    def stats(self, now):
        total = self.frames + self.lost
        return {"status": self.status(now), "hz": self.rate[-1][1] if self.rate else 0.0,
                "frames": self.frames, "lost": self.lost,
                "lost_percent": round(100 * self.lost / total, 1) if total else 0.0,
                "gaps": len(self.gaps), "last": list(self.last[2:5]) if self.last else None,
                "since_last": round(now - self.last[1], 2) if self.last else None}


def replay(rows, fps, step=0.1):
    """Survey of saved frames, on the Motive clock (stamp), with a rate point every step s."""
    s = Survey(fps, history=float("inf"))
    if not rows:
        return s
    t, end, i = rows[0][0], rows[-1][0], 0
    while t <= end + step:
        while i < len(rows) and rows[i][0] <= t:
            s.add((rows[i][0], rows[i][0], *rows[i][2:]))
            i += 1
        s.sample_rate(t)
        t += step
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
