"""Saved surveys of mocap_rate_tracking: one folder per save, and a small window to browse them.

Each save is a folder recordings/saves/<name>/ with:
- data.csv: the frames (stamp, receive, x, y, z, qx, qy, qz, qw);
- window.png: a picture of the tool window at the time of the save;
- info.json: the frame count, lost frames and duration.

The browser window lists the folders (newest first), shows the picture of the selected one,
and can rename or delete it. It needs Tk (the matplotlib TkAgg backend).
"""
import datetime
import json
import shutil
import subprocess
from pathlib import Path

HEADER = "stamp,receive,x,y,z,qx,qy,qz,qw\n"


def new_save(saves_dir, rows, frames, lost):
    """Write rows to a new folder saves_dir/<date>_<time>/ and return the folder."""
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    folder = Path(saves_dir) / stamp
    k = 2
    while folder.exists():   # two saves in the same second
        folder = Path(saves_dir) / f"{stamp}_{k}"
        k += 1
    folder.mkdir(parents=True)
    with open(folder / "data.csv", "w") as f:
        f.write(HEADER)
        for r in rows:
            f.write(",".join(f"{v:.6f}" for v in r) + "\n")
    info = {"saved": datetime.datetime.now().isoformat(timespec="seconds"), "frames": frames, "lost": lost,
            "lost_percent": round(100 * lost / (frames + lost), 1) if frames + lost else 0.0,
            "duration_s": round(rows[-1][0] - rows[0][0], 2) if rows else 0.0}
    (folder / "info.json").write_text(json.dumps(info, indent=1) + "\n")
    return folder


def summary(folder):
    try:
        info = json.loads((folder / "info.json").read_text())
        return f"{info['frames']} frames, {info['lost_percent']}% lost, {info['duration_s']} s"
    except (OSError, ValueError, KeyError):
        return ""


def saved_time(folder):
    """Time of the save from info.json (kept after a rename), else the folder time."""
    try:
        return json.loads((folder / "info.json").read_text())["saved"]
    except (OSError, ValueError, KeyError):
        return datetime.datetime.fromtimestamp(folder.stat().st_mtime).isoformat(timespec="seconds")


def tk_size_for_pixels(root, line_px):
    """Tk font size whose line height is closest to line_px screen pixels.

    Tk and matplotlib turn points into pixels in different ways (Tk follows the desktop
    scale, for example Xft.dpi 192), so the size is found by measuring.
    """
    import tkinter.font as tkfont
    probe = tkfont.nametofont("TkDefaultFont", root=root).copy()
    best = 10
    for size in range(5, 60):
        probe.configure(size=size)
        if abs(probe.metrics("linespace") - line_px) < abs(_line(probe, best) - line_px):
            best = size
    return best


def _line(font, size):
    font.configure(size=size)
    return font.metrics("linespace")


def set_tk_font_size(root, size):
    """Set the size (Tk points) of the Tk standard fonts: this browser, dialogs, the matplotlib toolbar.

    Tk needs the Xft build (conda-forge tk "xft_*") to scale fonts; the "noxft" build only has
    fixed-size bitmap fonts.
    """
    import tkinter.font as tkfont
    for name in ("TkDefaultFont", "TkTextFont", "TkFixedFont", "TkMenuFont", "TkHeadingFont",
                 "TkCaptionFont", "TkSmallCaptionFont", "TkTooltipFont", "TkIconFont"):
        try:
            tkfont.nametofont(name, root=root).configure(size=size)
        except tk_error():
            pass


def tk_error():
    import tkinter
    return tkinter.TclError


def open_browser(saves_dir, master, font_size=20):
    """Open the browser as a Tk window on top of master (the tool window)."""
    import tkinter as tk
    from tkinter import messagebox, simpledialog

    saves_dir = Path(saves_dir)
    saves_dir.mkdir(parents=True, exist_ok=True)
    win = tk.Toplevel(master)
    win.title(f"Saved surveys: {saves_dir}")
    import tkinter.font as tkfont
    set_tk_font_size(master, font_size)
    bold = tkfont.nametofont("TkDefaultFont", root=master).copy()
    bold.configure(weight="bold")
    win.geometry("2600x1600")

    left = tk.Frame(win)
    left.pack(side="left", fill="y", padx=8, pady=8)
    tk.Label(left, text="Saved surveys (newest first)", font=bold).pack(anchor="w")
    listbox = tk.Listbox(left, width=48, height=20, exportselection=False, font="TkFixedFont")
    listbox.pack(fill="y", expand=True)
    buttons = tk.Frame(left)
    buttons.pack(fill="x", pady=6)
    right = tk.Frame(win)
    right.pack(side="left", fill="both", expand=True, padx=8, pady=8)
    title = tk.Label(right, text="", anchor="w", font=bold)
    title.pack(fill="x")
    picture = tk.Label(right)
    picture.pack(fill="both", expand=True)
    folders = []

    def selected():
        i = listbox.curselection()
        return folders[i[0]] if i else None

    def refresh(select=None):
        folders[:] = sorted((p for p in saves_dir.iterdir() if p.is_dir()), key=saved_time, reverse=True)
        listbox.delete(0, "end")
        for p in folders:
            listbox.insert("end", f"{p.name:<24} {summary(p)}")
        if folders:
            k = folders.index(select) if select in folders else 0
            listbox.selection_set(k)
            listbox.see(k)
        show()

    def show(_=None):
        folder = selected()
        picture.configure(image="")
        picture.image = None
        if folder is None:
            title.configure(text="No saved survey yet.")
            return
        title.configure(text=f"{folder.name}   ({summary(folder)})")
        png = folder / "window.png"
        if png.is_file():
            img = tk.PhotoImage(file=str(png))
            factor = max(1, -(-img.width() // 1700))   # shrink to at most 1700 px wide
            img = img.subsample(factor, factor)
            picture.configure(image=img)
            picture.image = img   # keep a reference, or Tk drops the picture
    title.bold_font = bold   # keep a reference to the copied font

    def rename():
        folder = selected()
        if folder is None:
            return
        name = simpledialog.askstring("Rename", "New folder name:", initialvalue=folder.name, parent=win)
        if not name or name == folder.name:
            return
        if "/" in name or name in (".", ".."):
            messagebox.showerror("Rename", "The name must not contain '/'.", parent=win)
            return
        target = saves_dir / name
        if target.exists():
            messagebox.showerror("Rename", f"{name} already exists.", parent=win)
            return
        folder.rename(target)
        refresh(select=target)

    def delete():
        folder = selected()
        if folder is None:
            return
        if messagebox.askyesno("Delete", f"Delete {folder.name} and all its files?", parent=win):
            shutil.rmtree(folder)
            refresh()

    def open_folder():
        folder = selected()
        if folder is not None:
            subprocess.Popen(["xdg-open", str(folder)])

    for text, command in (("Rename", rename), ("Delete", delete), ("Open folder", open_folder),
                          ("Refresh", lambda: refresh(select=selected()))):
        tk.Button(buttons, text=text, command=command, width=10).pack(side="left", padx=2)
    listbox.bind("<<ListboxSelect>>", show)
    refresh()
    return win
