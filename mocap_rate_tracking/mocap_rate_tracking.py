"""Live view of the mocap frame rate of one Motive rigid body, and of where frames are lost.

Walk around the capture area with the rigid body (for example the box). The window shows:
- the frame rate over the last 30 s (expected: the Motive frame rate, 120 Hz);
- under it, on the same time axis, the height z of the body, coloured like the maps;
- the current state: rate, frames lost, last position;
- three maps of the path (top view x-y, side views y-z and x-z). Each frame received is a
  green point. A gap (lost frames) is a red line from the last point before it to the first
  point after it; that first point is red. A cross also marks the last point before a gap;
  a bigger cross is a longer gap.
So the maps show which parts of the area the cameras do not cover well.

Move the mouse over the rate chart or the height chart: a vertical line marks that time on
both charts, and the values at that time show in the lower left corner of each chart.
Buttons (and keys):
- "Clear old data" (c): remove the old data from the window (maps, counts, charts), to start
  a new survey.
- "Save data" (s): save the frames received since the last clear (or since the start) to a
  new folder recordings/saves/<date>_<time>/ (data.csv, window.png, info.json).
- "Browse saves": a window that lists the saved folders, shows their pictures, and can
  rename or delete them.
Closing the window or Ctrl+C stops it. Only saved data is kept: frames that were not saved
before a clear or before the stop are dropped. Positions are in Motive coordinates (z up when Motive "Up Axis" is Z).

Needs build/vrpn_stream (run build.sh first), numpy and matplotlib. Example, from the root
of this repository:
  python3 mocap_rate_tracking/mocap_rate_tracking.py --body box --server 192.168.1.10
"""
import argparse
import collections
import ctypes
import datetime
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

import save_browser   # same folder as this script

ROOT = Path(__file__).resolve().parent.parent
INK, INK2, GRID = "#191919", "#666666", "#e5e5e5"
BLUE = "#257de0"
BUTTON_EDGE = "#767676"
GOOD, BAD = "#0aac23", "#dc3c3d"   # point colours: on time, or first frame after a gap
RATE_WINDOW = 0.2       # s: a point of the rate line is the frames received in this window,
                        # drawn at the middle of the window (so a drop shows where frames were lost)
STATUS_WINDOW = 0.5     # s: the state text uses the frames of the last 0.5 s
HISTORY = 30.0          # s shown in the rate chart


class Stream:
    """Runs vrpn_stream and keeps the frames (stamp, receive, x, y, z, qx, qy, qz, qw) in memory."""

    def __init__(self, binary, target):
        self.rows, self.lock = [], threading.Lock()
        # The kernel ends vrpn_stream when this program ends, however it ends (prctl PR_SET_PDEATHSIG = 1).
        self.proc = subprocess.Popen([str(binary), target], stdout=subprocess.PIPE, text=True, bufsize=1,
                                     preexec_fn=lambda: ctypes.CDLL("libc.so.6").prctl(1, signal.SIGTERM))
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            try:
                row = tuple(float(v) for v in line.split(","))
            except ValueError:
                continue
            if len(row) != 9:
                continue
            with self.lock:
                self.rows.append(row)

    def drop(self, n):
        """Forget the first n frames (after a clear), so memory does not grow."""
        with self.lock:
            del self.rows[:n]

    def take(self, start):
        with self.lock:
            return self.rows[start:]

    def stop(self):
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGINT)
            try:
                self.proc.wait(2)
            except subprocess.TimeoutExpired:
                self.proc.kill()


class Survey:
    """Frame counts, lost frames and the coloured path, updated from new frames."""

    def __init__(self, fps):
        self.period = 1.0 / fps
        self.recv = collections.deque()
        self.rate_t, self.rate_hz = collections.deque(), collections.deque()
        self.last = None
        self.hz = 0.0   # rate of the last STATUS_WINDOW s, for the state text
        self.message = ""   # last line of the state text, for example "saved ..."
        self.clear()

    def clear(self):
        """Forget the old data: maps, counts and rate chart. The CSV file keeps every frame."""
        self.points = {GOOD: [], BAD: []}
        self.gaps = []   # (x, y, z, lost frames, x2, y2, z2): last frame before, first frame after
        self.frames = self.lost = 0
        self.rate_t.clear()
        self.rate_hz.clear()
        self.height = collections.deque()   # (receive time, z, colour) over the last HISTORY s

    def add(self, rows):
        for r in rows:
            stamp, recv, pos = r[0], r[1], r[2:5]
            colour = GOOD
            if self.last is not None:
                gap = stamp - self.last[0]
                if gap > 1.5 * self.period:
                    n = int(round(gap / self.period - 1))
                    self.lost += n
                    self.gaps.append((*self.last[2:5], n, *pos))   # before it, lost, after it
                    colour = BAD
            self.points[colour].append(pos)
            self.recv.append(recv)
            self.height.append((recv, pos[2], colour))
            self.frames += 1
            self.last = r

    def sample_rate(self, now):
        while self.recv and self.recv[0] <= now - STATUS_WINDOW:
            self.recv.popleft()
        self.hz = hz = len(self.recv) / STATUS_WINDOW
        n = sum(1 for t in self.recv if t > now - RATE_WINDOW)
        self.rate_t.append(now - RATE_WINDOW / 2)
        self.rate_hz.append(n / RATE_WINDOW)
        while self.rate_t and self.rate_t[0] < now - HISTORY:
            self.rate_t.popleft()
            self.rate_hz.popleft()
        while self.height and self.height[0][0] < now - HISTORY:
            self.height.popleft()
        return hz


def build_window(plt, args):
    from matplotlib.collections import LineCollection
    # The keys c and s belong to this tool: remove them from the matplotlib default keys
    # ("back" and "save figure"), so one key press does not do two things.
    for key, name in (("c", "keymap.back"), ("s", "keymap.save")):
        plt.rcParams[name] = [k for k in plt.rcParams[name] if k != key]
    f = args.font_size   # every text size below is relative to this one
    plt.rcParams.update({"font.size": f, "text.color": INK, "axes.labelcolor": INK, "xtick.color": INK2,
                         "ytick.color": INK2, "axes.edgecolor": "#bbbbbb", "axes.titleweight": "bold",
                         "axes.titlelocation": "left", "axes.titlesize": f + 1})
    # Bigger text needs a bigger window: grow with the font, up to 17 inches high (fits a 4K
    # screen with the window title bar and toolbar).
    k = min(f / 15, 17 / 13.5)
    fig = plt.figure(figsize=(19 * k, 13.5 * k))
    fig.canvas.manager.set_window_title(f"mocap_rate_tracking: {args.body}@{args.server}")
    # Rows: rate chart, height chart (the main charts: same size, same time axis), then three
    # smaller maps.
    g = fig.add_gridspec(3, 3, height_ratios=[1.35, 1.35, 1])
    ax_rate, ax_state = fig.add_subplot(g[0, :2]), fig.add_subplot(g[0:2, 2])
    ax_z = fig.add_subplot(g[1, :2], sharex=ax_rate)
    views = [(fig.add_subplot(g[2, 0]), 0, 1, "Top view x-y (m)"),
             (fig.add_subplot(g[2, 1]), 1, 2, "Side view y-z (m)"),
             (fig.add_subplot(g[2, 2]), 0, 2, "Side view x-z (m)")]
    for ax in [ax_rate, ax_z] + [v[0] for v in views]:
        ax.grid(True, color=GRID, lw=0.8)
        ax.set_axisbelow(True)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
    ax_rate.set_title(f"Frames received per second (Hz), last {HISTORY:.0f} s")
    ax_rate.axhline(args.fps, color=INK2, lw=1, ls="--")
    ax_rate.text(0.0, args.fps, f" expected {args.fps:.0f} Hz", transform=ax_rate.get_yaxis_transform(),
                 va="bottom", fontsize=f - 1, color=INK2)
    ax_rate.set_ylim(0, args.fps * 1.25)
    ax_rate.set_xlim(-HISTORY, 0)
    ax_rate.tick_params(labelbottom=False)
    (rate_line,) = ax_rate.plot([], [], color=BLUE, lw=2)
    ax_z.set_title(f"Height z of the body (m), last {HISTORY:.0f} s; colour as in the maps")
    ax_z.set_xlabel("time (s, 0 = now)")
    ax_z.set_ylim(0, 2)
    m = f / 15   # symbol sizes grow with the text
    z_dots = ax_z.scatter([], [], s=10 * m * m, lw=0)
    # Mouse cursor: a vertical line on both time charts and the values in their lower left corner.
    hover = {"t": None, "lines": [], "texts": []}
    for ax in (ax_rate, ax_z):
        hover["lines"].append(ax.axvline(0, color=INK, lw=1, visible=False))
        hover["texts"].append(ax.text(0.01, 0.05, "", transform=ax.transAxes, fontsize=f - 1, family="monospace",
                                      va="bottom", ha="left", visible=False,
                                      bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="#bbbbbb", alpha=0.9)))
    ax_state.axis("off")
    state = ax_state.text(0.0, 1.0, "", va="top", ha="left", fontsize=f, family="monospace",
                          transform=ax_state.transAxes)
    artists = []
    for ax, i, j, title in views:
        ax.set_title(title)
        ax.set_xlabel("xyz"[i] + " (m)")
        ax.set_ylabel("xyz"[j] + " (m)")
        dots = {c: ax.scatter([], [], s=10 * m * m, color=c, lw=0) for c in (GOOD, BAD)}
        lines = ax.add_collection(LineCollection([], colors=BAD, linewidths=2.5 * m))
        cross = ax.scatter([], [], marker="x", color=BAD, lw=2)
        (now,) = ax.plot([], [], "o", ms=14 * m, mfc="none", mec=INK, mew=2 * m)
        artists.append((ax, i, j, dots, lines, cross, now))
    # Legend with small, equal-size symbols (the map symbols themselves are bigger or smaller).
    from matplotlib.lines import Line2D
    dot = dict(marker="o", ls="none", ms=8 * m, mew=0)
    handles = [Line2D([], [], color=GOOD, label="frame on time", **dot),
               Line2D([], [], color=BAD, lw=2.5 * m, label="gap: lost frames"),
               Line2D([], [], color=BAD, label="first frame after a gap", **dot),
               Line2D([], [], marker="x", ls="none", ms=9 * m, mew=2 * m, color=BAD, label="last point before a gap"),
               Line2D([], [], marker="o", ls="none", ms=9 * m, mfc="none", mec=INK, mew=1.5 * m, label="body now")]
    # The legend sits in the state panel, so it does not cover the small maps.
    ax_state.legend(handles=handles, loc="upper left", bbox_to_anchor=(0, 0.6), fontsize=f, frameon=True, framealpha=0.85,
                    title="Frames received", title_fontsize=f, alignment="left")
    fig.text(0.01, 0.005, "One point per frame; red lines are gaps. Keys: c = clear, "
             "s = save. Mouse over a time chart = values at that time. Close the window to stop.",
             fontsize=f - 1, color=INK2)
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    box = ax_state.get_position()
    # Three buttons in a column at the bottom of the state panel.
    bw, bh, gap = 0.16, 0.042, 0.008
    ax_browse = fig.add_axes((box.x0, box.y0, bw, bh))
    ax_save = fig.add_axes((box.x0, box.y0 + bh + gap, bw, bh))
    ax_clear = fig.add_axes((box.x0, box.y0 + 2 * (bh + gap), bw, bh))
    for ax in (ax_clear, ax_save, ax_browse):   # button border: 4.5:1 contrast on white
        for spine in ax.spines.values():
            spine.set_edgecolor(BUTTON_EDGE)
    return fig, (rate_line, z_dots, hover), state, artists, (ax_clear, ax_save, ax_browse)


def draw_hover(survey, now, hover):
    """Show the vertical lines and the values at the mouse time, or hide them."""
    t = hover["t"]
    for a in hover["lines"] + hover["texts"]:
        a.set_visible(t is not None)
    if t is None:
        return
    for line in hover["lines"]:
        line.set_xdata([t, t])
    rate = "no data"
    if survey.rate_t:
        rt = np.array(survey.rate_t) - now
        k = int(np.abs(rt - t).argmin())
        if abs(rt[k] - t) < 0.3:
            rate = f"{survey.rate_hz[k]:.1f} Hz"
    z = "no frame"
    if survey.height:
        ht = np.array([r for r, _, _ in survey.height]) - now
        k = int(np.abs(ht - t).argmin())
        if abs(ht[k] - t) < 0.02:
            z = f"{survey.height[k][1]:.2f} m"
    hover["texts"][0].set_text(f"t {t:6.2f} s   rate {rate}")
    hover["texts"][1].set_text(f"t {t:6.2f} s   z {z}")


def draw(survey, now, hz, lines, state, artists, fps):
    rate_line, z_dots, hover = lines
    t = np.array(survey.rate_t) - now
    rate_line.set_data(t, np.array(survey.rate_hz))
    if survey.height:
        tz = np.array([(r - now, z) for r, z, _ in survey.height])
        z_dots.set_offsets(tz)
        z_dots.set_facecolor([c for _, _, c in survey.height])
        top = max(2.0, tz[:, 1].max() + 0.2)
        z_dots.axes.set_ylim(min(0.0, tz[:, 1].min() - 0.1), top)
    else:
        z_dots.set_offsets(np.zeros((0, 2)))
    draw_hover(survey, now, hover)
    since = now - survey.last[1] if survey.last is not None else None
    if survey.last is None:
        status = "WAITING: no frame yet"
    elif since > 0.2:
        status = f"NO DATA for {since:.1f} s"
    elif hz < 0.95 * fps:
        status = "LOW RATE"
    else:
        status = "OK"
    total = survey.frames + survey.lost
    lines = [f"state   {status}", f"rate    {hz:6.1f} Hz (last {STATUS_WINDOW:.1f} s)",
             f"frames  {survey.frames}", f"lost    {survey.lost}" + (f" ({100 * survey.lost / total:.1f}%)" if total else ""),
             f"gaps    {len(survey.gaps)} (on the maps)"]
    if survey.last is not None:
        x, y, z = survey.last[2:5]
        lines.append(f"last    x {x:.2f} y {y:.2f}")
        lines.append(f"        z {z:.2f} m")
    if survey.message:
        lines += ["", survey.message]
    state.set_text("\n".join(lines))
    state.set_color(INK)
    every = []
    for c, pts in survey.points.items():
        a = np.array(pts) if pts else np.zeros((0, 3))
        every.append(a)
    allp = np.vstack(every + [np.zeros((0, 3))])
    gaps = np.array(survey.gaps) if survey.gaps else np.zeros((0, 7))
    for ax, i, j, dots, lines, cross, nowmark in artists:
        for (c, d), a in zip(dots.items(), every):
            step = 3 if c == GOOD and len(a) > 6000 else 1
            d.set_offsets(a[::step, [i, j]] if len(a) else np.zeros((0, 2)))
        lines.set_segments([[(g[i], g[j]), (g[4 + i], g[4 + j])] for g in gaps])
        cross.set_offsets(gaps[:, [i, j]] if len(gaps) else np.zeros((0, 2)))
        cross.set_sizes(30 + 4 * np.minimum(gaps[:, 3], 100) if len(gaps) else [])
        if survey.last is not None:
            nowmark.set_data([survey.last[2 + i]], [survey.last[2 + j]])
        if len(allp):
            lo, hi = allp[:, [i, j]].min(0) - 0.3, allp[:, [i, j]].max(0) + 0.3
            set_equal_limits(ax, lo, hi)


def set_equal_limits(ax, lo, hi):
    """Show at least lo..hi, with 1 m as long on the x axis as on the y axis (1:1 scale)."""
    box = ax.get_window_extent()
    centre, span = (lo + hi) / 2, hi - lo
    m_per_px = max(span[0] / box.width, span[1] / box.height)
    half = np.array([box.width, box.height]) * m_per_px / 2
    ax.set_xlim(centre[0] - half[0], centre[0] + half[0])
    ax.set_ylim(centre[1] - half[1], centre[1] + half[1])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--body", default="box", help="rigid body name in Motive (default: box)")
    p.add_argument("--server", default="192.168.1.10", help="Motive PC IP address (default: 192.168.1.10)")
    p.add_argument("--font-size", type=float, default=22,
                   help="main text size in points (default: 22); other texts follow it")
    p.add_argument("--fps", type=float, default=120.0, help="Motive frame rate (default: 120)")
    p.add_argument("--out", default=str(ROOT / "recordings"),
                   help="folder for the saves (one sub-folder per save in saves/)")
    p.add_argument("--headless", type=float, default=0.0,
                   help="no window: run this many seconds, then save the picture (for tests)")
    args = p.parse_args()

    import matplotlib
    matplotlib.use("Agg" if args.headless else "TkAgg")   # the save browser needs Tk
    import matplotlib.pyplot as plt

    binary = ROOT / "build" / "vrpn_stream"
    if not binary.is_file():
        sys.exit(f"{binary} is missing: run build.sh first")
    out = Path(args.out)
    saves_dir = out / "saves"
    stream = Stream(binary, f"{args.body}@{args.server}")
    survey = Survey(args.fps)
    fig, lines, state, artists, (ax_clear, ax_save, ax_browse) = build_window(plt, args)
    from matplotlib.widgets import Button
    clear_button = Button(ax_clear, "Clear old data", color="#f0f0f0", hovercolor="#dcdcdc")
    save_button = Button(ax_save, "Save data", color="#f0f0f0", hovercolor="#dcdcdc")
    browse_button = Button(ax_browse, "Browse saves", color="#f0f0f0", hovercolor="#dcdcdc")
    for button in (clear_button, save_button, browse_button):   # leave a margin inside the button
        button.label.set_fontsize(args.font_size - 1)
    tk_size = None
    if not args.headless:   # Tk text (browser, toolbar, dialogs) as high as the window text
        tk_root = fig.canvas.get_tk_widget().winfo_toplevel()
        # matplotlib scales the window by tk scaling / (96/72) once it is shown (1.25 on the tool computer)
        ratio = float(tk_root.tk.call("tk", "scaling")) / (96 / 72)
        line_px = (args.font_size - 1) / 72 * fig.dpi * ratio * 1.17
        tk_size = save_browser.tk_size_for_pixels(tk_root, line_px)
        save_browser.set_tk_font_size(tk_root, tk_size)
    seen = 0

    def update(_=None):
        nonlocal seen
        rows = stream.take(seen)
        seen += len(rows)
        survey.add(rows)
        now = time.monotonic()
        hz = survey.sample_rate(now)
        draw(survey, now, hz, lines, state, artists, args.fps)

    def clear(_=None):
        nonlocal seen
        stream.drop(seen)   # frames shown so far are not needed any more
        seen = 0
        survey.clear()
        survey.message = ""
        print("cleared old data")

    def save(_=None):
        """Save the frames since the last clear (CSV) and a picture of the window (PNG)."""
        update()
        rows = stream.take(0)[:seen]   # the frames shown in the window (since the last clear)
        folder = save_browser.new_save(saves_dir, rows, survey.frames, survey.lost)
        survey.message = f"saved {len(rows)} frames to\nsaves/{folder.name}/"
        now = time.monotonic()   # redraw with the message, without taking new frames
        draw(survey, now, survey.hz, lines, state, artists, args.fps)
        fig.savefig(folder / "window.png", dpi=110)
        print(f"saved {len(rows)} frames to {folder}/")
        return folder

    def browse(_=None):
        try:
            master = fig.canvas.get_tk_widget().winfo_toplevel()
        except AttributeError:
            print("Browse saves needs the TkAgg backend (a desktop session).")
            return
        save_browser.open_browser(saves_dir, master, tk_size)

    clear_button.on_clicked(clear)
    save_button.on_clicked(save)
    browse_button.on_clicked(browse)
    hover = lines[2]
    time_axes = {line.axes for line in hover["lines"]}

    def on_move(event):
        hover["t"] = event.xdata if event.inaxes in time_axes else None
        draw_hover(survey, time.monotonic(), hover)
        fig.canvas.draw_idle()

    fig.canvas.mpl_connect("motion_notify_event", on_move)

    def on_key(event):
        if event.key == "c":
            clear()
        elif event.key == "s":
            save()

    print(f"Reading {args.body}@{args.server}. Saves go to {saves_dir}/")
    try:
        if args.headless:
            end = time.monotonic() + args.headless
            while time.monotonic() < end:
                time.sleep(0.1)
                update()
        else:
            from matplotlib.animation import FuncAnimation
            fig.canvas.mpl_connect("key_press_event", on_key)
            anim = FuncAnimation(fig, update, interval=100, cache_frame_data=False)
            plt.show()
            del anim
    except KeyboardInterrupt:
        pass
    finally:
        stream.stop()
        if args.headless:   # test run: keep what was received
            save()
        print(f"stopped: {survey.frames} frames, {survey.lost} lost since the last clear")


if __name__ == "__main__":
    main()
