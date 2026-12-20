"""Saved surveys: one folder per save, recordings/saves/<name>/ with
- data.csv: the frames (stamp, receive, x, y, z, qx, qy, qz, qw);
- info.json: save time, frames, lost frames, lost percent, duration;
- window.png (only in saves made by the old window version): a picture of the window.
"""
import datetime
import json
import re
import shutil
from pathlib import Path

HEADER = "stamp,receive,x,y,z,qx,qy,qz,qw\n"
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")   # allowed folder names


def check_name(name):
    if not NAME.match(name or ""):
        raise ValueError("Use 1 to 80 letters, digits, '.', '_' or '-' (first: letter or digit).")
    return name


def new_save(saves_dir, rows, frames, lost, name=None):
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
            f.write(",".join(f"{v:.6f}" for v in r) + "\n")
    info = {"saved": datetime.datetime.now().isoformat(timespec="seconds"), "frames": frames, "lost": lost,
            "lost_percent": round(100 * lost / (frames + lost), 1) if frames + lost else 0.0,
            "duration_s": round(rows[-1][0] - rows[0][0], 2) if rows else 0.0}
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
    rows = []
    with open(folder / "data.csv") as f:
        next(f, None)
        for line in f:
            try:
                row = tuple(float(v) for v in line.split(","))
            except ValueError:
                continue
            if len(row) == 9:
                rows.append(row)
    return rows


def rename(saves_dir, name, new_name):
    folder = folder_of(saves_dir, name)
    target = Path(saves_dir) / check_name(new_name)
    if target.exists():
        raise FileExistsError(new_name)
    folder.rename(target)
    return target


def delete(saves_dir, name):
    shutil.rmtree(folder_of(saves_dir, name))
