# mocap_calibration_tools

Tools to check and tune an OptiTrack Motive motion capture (mocap) setup. They read the
VRPN stream of Motive directly, so they need no ROS.

## Table of contents

- [1. Tools](#1-tools)
- [2. Setup](#2-setup)
  - [2.1. Before you start](#21-before-you-start)
  - [2.2. Where to run the tool](#22-where-to-run-the-tool)
  - [2.3. Get the code](#23-get-the-code)
  - [2.4. Build](#24-build)
  - [2.5. Python](#25-python)
- [3. mocap_rate_tracking (web page)](#3-mocap_rate_tracking-web-page)
  - [3.1. Run it](#31-run-it)
  - [3.2. Open the page](#32-open-the-page)
  - [3.3. Read the page](#33-read-the-page)
  - [3.4. Saved files](#34-saved-files)
  - [3.5. Problems](#35-problems)

## 1. Tools

| Folder | What it does |
|---|---|
| `mocap_rate_tracking/` | Live frame rate of one rigid body and maps of where frames are lost, as a web page (`mocap_rate_web.py`). Walk around with the body to find the parts of the area the cameras do not cover well. Saves surveys and shows them again |

## 2. Setup

### 2.1. Before you start

- A Linux computer on the same network as the Motive PC (here: the tool computer, 192.168.1.20). The
  tool runs there; you look at it in a web browser on that computer or on another
  computer of the mocap network. See [2.2. Where to run the tool](#22-where-to-run-the-tool).
- In Motive (Streaming pane): "Broadcast Frame Data" on, VRPN streaming on (port 3883),
  and the rigid body you want to track created and active. The rigid body name must not
  start with a digit if you also use it with ROS (`vrpn_mocap`).
- Python 3.7 or newer, g++, make, cmake and git. On Ubuntu, install them with:

  ```bash
  sudo apt install python3 build-essential cmake git
  ```

  If cmake is missing, `build.sh` installs it with pip into `build/`; this needs the
  `python3-venv` package on Ubuntu.
- conda is **not** needed.

### 2.2. Where to run the tool

Run the tool on a computer that is connected to the mocap network **by an Ethernet
cable** (here: the tool computer). Other computers, for example a laptop on Wi-Fi, only open the web
page to look at it.

Why: the tool counts lost frames from the frames it receives. On a cable the network
loses almost nothing, so the lost frames you see are frames that Motive did not send: places the cameras do not cover well. On Wi-Fi,
frames lost or delayed by the radio link add to them, and you cannot tell the two causes
apart.

A laptop (also a Mac) can still be used to watch the page while you walk with the body:
join the mocap network (cable, or its Wi-Fi) and open http://192.168.1.20:8780. Nothing
needs to be installed on the laptop.

### 2.3. Get the code

The repository is private on GitHub: your GitHub account needs access to it. Run in the
folder where you keep your checkouts:

```bash
git clone <URL of this repository>
cd mocap_calibration_tools
```

All commands below run from this folder (the root of the repository).

### 2.4. Build

Run once:

```bash
bash build.sh
```

`build.sh` downloads the VRPN source into `build/vrpn`, builds it, and writes
`build/vrpn_stream`. Expected last line: `Built .../build/vrpn_stream`. If you already have
a VRPN source checkout, set `VRPN_SRC` to it to skip the download, for example
`VRPN_SRC=$(pwd)` in that checkout.

### 2.5. Python

The tool uses only Python's standard library, so the system `python3` is enough. Nothing
else to install.

## 3. mocap_rate_tracking (web page)

The tool runs on the computer that receives the Motive stream (the tool computer) and shows a web page.
Only the tool computer itself and computers of the mocap network (192.168.1.0/24) can open it. There
is no login:

- Every computer that can open the page can use every button: Save, Clear, Rename and
  Delete, as on the tool computer.
- With `--view-only-others`, only the tool computer can change data. Other computers then only view:
  they see the live survey and the saved surveys and can download a CSV, but the buttons
  that change data are hidden, and the tool refuses these actions from them. The page
  shows "View only" at the top right.

### 3.1. Run it

From the root of this repository, on the tool computer:

```bash
python3 mocap_rate_tracking/mocap_rate_web.py --body box --server 192.168.1.10
```

Expected output: `Reading box@192.168.1.10. Open http://localhost:8780 ...`. Press Ctrl+C
to stop. Options:

- `--body`: rigid body name in Motive; `--server`: IP address of the Motive PC;
- `--fps`: Motive frame rate (default 120);
- `--port`: web port (default 8780);
- `--allow`: networks that may open the page (default `192.168.1.0/24`; the tool computer itself is
  always allowed). Other computers get "403 Forbidden".
- `--view-only-others`: only the tool computer can change data; other computers can only view.

### 3.2. Open the page

- On the tool computer: http://localhost:8780
- On another computer of the mocap network: http://192.168.1.20:8780

Everyone sees the same live survey. If a firewall on the tool computer blocks the port, allow
it only from the mocap network, for example
`sudo ufw allow from 192.168.1.0/24 to any port 8780 proto tcp`.

### 3.3. Read the page

The Live tab after a throw of the box. The rate line stays near 120 Hz, and the path of
the throw is green. The red crosses mark the gaps, near the throw point at the edge of the
scoring zone.

![Live tab of the mocap_rate_tracking page after one throw](docs/images/mocap_rate_web_live.webp)

**Live** tab:

- **Status (top bar):** `OK`, `LOW RATE` (under 95% of the frame rate) or `NO DATA` (no
  frame for more than 0.2 s).
- **Frames received per second:** a 30 s window, one dot per sample (10 per second). Each
  dot counts the frames received in the 0.2 s around it (24 frames at 120 Hz; each lost
  frame lowers the dot by 5 Hz), so a drop sits where the frames were lost (at the red
  hollow points of the maps), and the line ends 0.1 s before now. The dots
  should stay on the dashed line (the Motive frame rate). A drop means Motive lost the
  body. Dot colours (legend under the chart): blue, the body was inside the scoring zone;
  gray, it was outside; red, no frames at all (0 Hz). The status and the Rate number use
  the last 0.5 s, so they show the newest state.
- **Height z of the body:** on the same time axis, one point per frame. A green point is a
  frame received; a red hollow point is a lost frame, estimated (see the maps). A hole is a
  gap of more than 0.5 s.
- **Mouse on a time chart:** a vertical line marks that time on both charts, and the
  lower left corner shows the rate and the height at that time.
- **Zoom on a time chart** (as in W&B line charts): drag across a time chart to mark a time
  range; both time charts then show only that range (they share the time axis). A zoom stops
  the auto-scroll. Double-click a time chart or press **Reset zoom** (above each time chart,
  shown while zoomed) to see the whole window again. The mouse read-out and the purple point
  on the maps still work when zoomed.
- **Shift+drag a time chart left or right** to look at older data (up to 1 hour back). This
  stops the auto-scroll; the times are then counted from the moment it stopped. Press
  **Resume auto-scroll** (above the rate chart) to follow the newest data again; this also
  ends the zoom.
The Live page has two columns. Left: what happens over time (rate, height), then where the
body went (three maps) with one legend line under them. Right: the survey (numbers, then Save
and Clear), then the scoring zone that the numbers count in.

- **Three small maps** (top view x-y, side views y-z and x-z, 1:1 scale; each axis is named):
  where the body went since the last clear, one point per frame. Green points are frames
  received. For a gap (lost frames) of at most 0.5 s, each lost frame is a red hollow point,
  estimated on a straight line between the frames before and after the gap. A longer gap
  is a dashed red line between them, without points. A red cross marks the last position
  before a gap; a bigger cross is a longer gap. **Zoom:** scroll on a map to zoom around the
  mouse, drag to move it; **Reset view** (above the map, shown when it is zoomed) or a
  double-click goes back to the automatic view. Zoom is only in that browser. The black dot in a small
  ring is the body now; it is drawn on top, so old points never hide it (also on the
  scoring-zone map). The blue dashed lines are the scoring zone: the four-sided area on
  the top view, its extent and the z limits on the side views. The **Legend** line under the
  maps names all marks. Gray points (on the maps and the height chart) are frames outside
  the scoring zone; the ring is gray when the body is
  outside it, and "Last position" then ends with "· outside the zone".
  When the mouse is on a time chart, each map shows the frame at that time as a purple
  dot and writes its time and two coordinates at the bottom left ("no frame" if none).
  The **Axes** button of a map sets its axis ranges in metres (from, to; an empty box is
  automatic, **Automatic** clears all four). A map with set ranges shows exactly that range,
  not at 1:1 scale. The ranges are saved on the tool computer in `recordings/map_ranges.json` and are
  used on the Live and Saved pages of every computer, also after a restart.
- **Survey since the last clear** (right, top): rate, lost frames, frames, gaps and last
  position ("· in the scoring zone" when a zone is set), and the buttons:
  - **Save data** (key `s`): saves the frames since the last clear. Type a name first if
    you want one (letters, digits, `.`, `_`, `-`); without a name the folder is
    `<date>_<time>`.
  - **Clear old data** (key `c`): starts a new survey. Frames that were not saved are
    dropped, so press Save first if you want to keep them.
  - **Pause map points** (key `p`, next to Clear): new points are then drawn faded gray,
    below the points already on the maps, so they never cover them; the ring still shows
    the body now. **Resume map points** draws points normally again; the points from the
    paused time stay faded (gaps from that time get no cross). This works on every
    computer and changes only the maps in that browser; the survey numbers and saved data
    still count every frame.
- **Scoring zone** (right, below the survey): a four-sided area on the floor, and if set a
  z range. Lost frames, frames and gaps (the survey numbers, and the saved surveys) count
  only the frames inside it; a gap counts when the frame before or after it is inside.
  Drag the corners 1-4 on its top-view map, or type the corners and z in the table, then
  press **Save zone**; **Whole space** removes the zone. The centre of the zone is shown as
  a small frame: a red arrow for +x and a green arrow for +y (the usual RViz colours). The
  zone is saved on the tool computer in `recordings/score_zone.json`. The list of saved surveys still
  shows the numbers of the whole space.

Walk slowly with the rigid body through the whole area you need, at every height you need
(for a thrown box: also low, near the floor, where it is caught). Areas with red hollow
points, dashed red lines and crosses are covered badly: turn or move cameras toward them, or add markers to
the body, then press Clear and walk the area again.

Lost frames are found from the Motive frame times, so they show what Motive did not send.
A slow network shows as a lower rate line without crosses.

**Saved surveys** tab: the list of saves (newest first, with frames, lost percent and
duration). Select one to see its charts (time from the start of the save). The time charts zoom
  as on the Live tab: drag to zoom, shift+drag to move the zoomed range, double-click or
  **Reset zoom** to see the whole save. The buttons
**Rename**, **Download CSV** and **Delete** (asks first) act on the selected save; other
computers have only Download CSV.

### 3.4. Saved files

Each save is a folder `recordings/saves/<name>/` (not in git):

- `data.csv`: one row per frame: `stamp` (time Motive took the frame, Motive PC clock),
  `receive` (time this computer got it), `x, y, z` (m), `qx, qy, qz, qw` (orientation),
  `interpolated`: `0` for a frame from Motive, `1` for a lost frame estimated on a straight
  line between the frames around a gap of at most 0.5 s (the quaternion is normalised).
  Use only rows with `interpolated` = 0 when you need measured data. Files saved before
  24/12/2026 have no `interpolated` column: all their rows are frames from Motive.
  Frames, lost frames and `info.json` count only frames from Motive;
- `info.json`: save time, frames, lost frames, lost percent, duration (s);
- `window.png`: only in old saves, made by a window version of the tool that was removed
  on 24/12/2026. The page does not use it.

### 3.5. Problems

| What you see | What to check |
|---|---|
| `.../build/vrpn_stream is missing: run build.sh first` | Run `bash build.sh` (section 2.4). |
| `OSError: [Errno 98] Address already in use` | Another program uses port 8780, often an older copy of this tool. Stop it, or start with another port, for example `--port 8781`. |
| The page stays at `NO DATA` or `WAITING` | In Motive: VRPN streaming is on and the rigid body is active and seen by the cameras. The `--body` name matches the name in Motive exactly (case too). `--server` is the IP address of the Motive PC. This computer can reach it: `ping 192.168.1.10`. |
| Another computer gets "403 Forbidden" | Its address is not in `--allow`. It must be in the mocap network 192.168.1.0/24. |
| The buttons Save, Clear, Rename and Delete are missing ("View only") | Normal on computers other than the tool computer. Use the page on the tool computer to change data. |
| Another computer cannot open the page at all | A firewall on the tool computer blocks port 8780 (section 3.2), or the computer is not in the mocap network. |
