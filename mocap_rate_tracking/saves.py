"""Saved sessions: one folder per save, recordings/saves/<name>/ with
- data.csv: one row per frame (stamp, receive, x, y, z, qx, qy, qz, qw, interpolated, scoring);
  interpolated = 1 marks an estimated row for a lost frame (see core.py), 0 a frame from Motive;
  scoring is the Start / Pause flag (core.FLAG_*: 0 paused, 1 started, 2 first frame after a
  Start). Files from before 24/12/2026 have no interpolated column (all rows are frames); files
  without the scoring column were saved while scoring always ran (flag 1);
- info.json: save time, frames, lost frames, lost percent, duration, and the zone of the
  session (zone, zone_only); saves without it are scored on the whole space;
- window.png (only in old saves, made by a window version removed on 24/12/2026): not used.
"""
import datetime
import json
import re
import shutil
from pathlib import Path

HEADER = "stamp,receive,x,y,z,qx,qy,qz,qw,interpolated,scoring\n"
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")   # allowed folder names


def check_name(name):
    if not NAME.match(name or ""):
        raise ValueError("Use 1 to 80 letters, digits, '.', '_' or '-' (first: letter or digit).")
    return name


def new_save(saves_dir, rows, frames, lost, name=None, body=None, zone=None, zone_only=True):
    """Write rows to a new folder and return it. Without a name, the folder is <date>_<time>."""
    saves_dir = Path(saves_dir)
    saves_dir.mkdir(parents=True, exist_ok=True)
    base = check_name(name) if name else datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    folder, k = saves_dir / base, 2
    while folder.exists():
        folder = saves_dir / f"{base}_{k}"
        k += 1
    folder.mkdir()
    with open(folder / "data.csv", "w") as f:
        f.write(HEADER)
        for r in rows:
            f.write(",".join(f"{v:.6f}" for v in r[:9])
                    + f",{int(r[9]) if len(r) > 9 else 0},{int(r[10]) if len(r) > 10 else 1}\n")
    info = {"saved": datetime.datetime.now().isoformat(timespec="seconds"), "body": body, "frames": frames, "lost": lost,
            "lost_percent": round(100 * lost / (frames + lost), 1) if frames + lost else 0.0,
            "duration_s": round(rows[-1][0] - rows[0][0], 2) if rows else 0.0,
            "zone": zone, "zone_only": bool(zone_only)}
    (folder / "info.json").write_text(json.dumps(info, indent=1) + "\n")
    return folder


def info(folder):
    try:
        data = json.loads((folder / "info.json").read_text())
    except (OSError, ValueError):
        data = {}
    if "saved" not in data:
        data["saved"] = datetime.datetime.fromtimestamp(folder.stat().st_mtime).isoformat(timespec="seconds")
    data["name"] = folder.name
    return data


def list_saves(saves_dir):
    saves_dir = Path(saves_dir)
    if not saves_dir.is_dir():
        return []
    items = [info(p) for p in saves_dir.iterdir() if p.is_dir()]
    return sorted(items, key=lambda d: d["saved"], reverse=True)


def folder_of(saves_dir, name):
    """The folder of a save, only if the name is valid and the folder is inside saves_dir."""
    folder = Path(saves_dir) / check_name(name)
    if folder.resolve().parent != Path(saves_dir).resolve() or not folder.is_dir():
        raise FileNotFoundError(name)
    return folder


def load_rows(folder):
    """The frames from Motive of a save: 9 values and the Start / Pause flag (1 in files without
    it). Estimated rows are left out: core.replay makes them again from the frames."""
    rows = []
    with open(folder / "data.csv") as f:
        next(f, None)
        for line in f:
            try:
                row = tuple(float(v) for v in line.split(","))
            except ValueError:
                continue
            if len(row) >= 10 and row[9]:   # estimated row
                continue
            if len(row) in (9, 10, 11):
                rows.append((*row[:9], row[10] if len(row) == 11 else 1))
    return rows


def load_zone(folder):
    """(zone, zone_only, saved) of a save. Saves without a zone: (None, True, False), that is
    the whole space."""
    try:
        data = json.loads((folder / "info.json").read_text())
    except (OSError, ValueError):
        data = {}
    if "zone_only" not in data:
        return None, True, False
    return data.get("zone") or None, bool(data["zone_only"]), True


def rename(saves_dir, name, new_name):
    folder = folder_of(saves_dir, name)
    target = Path(saves_dir) / check_name(new_name)
    if target.exists():
        raise FileExistsError(new_name)
    folder.rename(target)
    return target


def delete(saves_dir, name):
    shutil.rmtree(folder_of(saves_dir, name))
