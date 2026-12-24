"""Print the quality of a mocap recording made by mocap_record.

Usage: python3 mocap_record_report.py <recording.csv>

It prints:
- frame rate, frames per 1 s window, and lost frames (from gaps in the Motive
  frame times);
- the spread of the time between received frames (network and reading jitter);
- extra delay: (receive - stamp) minus its smallest value. The two clocks are not
  synchronised, so this is the delay added on top of the fastest frame;
- "frozen" frames: the same pose repeated exactly, which can mean Motive lost
  the body and kept sending its last pose;
- a list of the longest gaps, with time and position, to see where the box was
  when frames were lost (for example, hidden from the cameras).
Only numpy is needed.
"""
import sys

import numpy as np

PERIOD_MS = 1000.0 / 120.0


def main(path):
    a = np.loadtxt(path, delimiter=",", skiprows=1, ndmin=2)
    if len(a) < 3:
        print(f"only {len(a)} frames in {path}")
        return
    stamp, recv, pos, quat = a[:, 0], a[:, 1], a[:, 2:5], a[:, 5:9]
    t = stamp - stamp[0]
    print(f"{path}: {len(a)} frames in {t[-1]:.1f} s")

    for name, times in (("Motive frame time", stamp), ("receive time", recv)):
        d = np.diff(times) * 1000.0
        windows = np.bincount(np.floor(times - times[0]).astype(int))[:-1]
        line = (f"{name}: {(len(times) - 1) / (times[-1] - times[0]):.1f} Hz; gap ms mean {d.mean():.2f}, "
                f"sd {d.std():.2f}, p99 {np.percentile(d, 99):.2f}, max {d.max():.2f}; "
                f"gaps > 12.5 ms: {(d > 12.5).sum()}, > 25 ms: {(d > 25).sum()}, > 50 ms: {(d > 50).sum()}")
        if len(windows):
            line += f"; frames per 1 s: min {windows.min()}, max {windows.max()}"
        print(line)

    gaps = np.diff(stamp) * 1000.0
    lost = np.round(gaps / PERIOD_MS - 1).clip(0)
    print(f"lost frames (from Motive frame time gaps): {int(lost.sum())}")

    extra = (recv - stamp) * 1000.0
    extra -= extra.min()
    print(f"extra delay ms: median {np.median(extra):.1f}, p99 {np.percentile(extra, 99):.1f}, max {extra.max():.1f}")

    same = np.all(np.diff(a[:, 2:9], axis=0) == 0, axis=1)
    print(f"frozen frames (pose exactly equal to the previous frame): {int(same.sum())}")

    speed = np.linalg.norm(np.diff(pos, axis=0), axis=1) / np.maximum(np.diff(stamp), 1e-6)
    print(f"position: min {pos.min(0).round(3)}, max {pos.max(0).round(3)}; top speed {speed.max():.2f} m/s")

    order = np.argsort(-gaps)[:10]
    order = order[gaps[order] > 12.5]
    if len(order):
        print("longest gaps (time since start s, gap ms, lost frames, position before the gap):")
        for i in sorted(order):
            print(f"  {t[i]:7.2f}  {gaps[i]:7.1f}  {int(lost[i]):3d}  {pos[i].round(3)}")
    else:
        print("no gap longer than 12.5 ms")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
