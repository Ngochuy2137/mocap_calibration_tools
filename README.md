# mocap_calibration_tools

Tools to check and tune an OptiTrack Motive motion capture (mocap) setup. They read the
VRPN stream of Motive directly, so they need no ROS.

## Table of contents

- [1. Tools](#1-tools)
- [2. Setup](#2-setup)
  - [2.1. Before you start](#21-before-you-start)
  - [2.2. Build and Python environment](#22-build-and-python-environment)
- [3. mocap_rate_tracking](#3-mocap_rate_tracking)
  - [3.1. Run it](#31-run-it)
  - [3.2. Read the window](#32-read-the-window)
  - [3.3. Output files](#33-output-files)

## 1. Tools

| Folder | What it does |
|---|---|
| `mocap_rate_tracking/` | Live view of the frame rate of one rigid body, and maps of where frames are lost. Walk around with the body to find the parts of the area the cameras do not cover well |

## 2. Setup

### 2.1. Before you start

- A Linux computer on the same network as the Motive PC, with a screen (the tool opens a
  window).
- In Motive (Streaming pane): "Broadcast Frame Data" on, VRPN streaming on (port 3883),
  and the rigid body you want to track created and active. The rigid body name must not
  start with a digit if you also use it with ROS (`vrpn_mocap`).
- g++, make and git. cmake is used if it is installed; if not, `build.sh` installs it with
  pip into `build/`.
- conda (for example Miniforge), for the Python packages.

### 2.2. Build and Python environment

Run once, from the root of this repository:

```bash
bash build.sh
conda env create -f environment.yml
```

`build.sh` downloads the VRPN source into `build/vrpn`, builds it, and writes
`build/vrpn_stream`. Expected last line: `Built .../build/vrpn_stream`. If you already have
a VRPN source checkout, set `VRPN_SRC` to it to skip the download, for example
`VRPN_SRC=$(pwd)` in that checkout.

`environment.yml` makes the conda environment `mocap_calibration_tools` (Python, numpy,
matplotlib).

## 3. mocap_rate_tracking

### 3.1. Run it

From the root of this repository:

```bash
conda activate mocap_calibration_tools
python3 mocap_rate_tracking/mocap_rate_tracking.py --body box --server 192.168.1.10
```

If the terminal says `conda: command not found` (conda is not loaded in this shell), call
the Python of the environment directly. The path below is for a Miniforge install in the
home folder; change it if conda is installed elsewhere:

```bash
~/miniforge3/envs/mocap_calibration_tools/bin/python mocap_rate_tracking/mocap_rate_tracking.py --body box --server 192.168.1.10
```

`--body` is the rigid body name in Motive and `--server` the IP address of the Motive PC.
`--fps` is the Motive frame rate (default 120). `--font-size` sets the main text size in
points (default 22); the other texts follow it. A window opens and updates 10 times per
second. Walk slowly with the rigid body through the whole area you need, at every height
you need (for a thrown box: also low, near the floor, where it is caught).

Three buttons sit at the right, under the state text:

- **Clear old data** (or the key `c`) removes the old data from the window: the maps, the
  frame and lost counts, and the two time charts. Use it to start a new survey, for
  example before each throw.
- **Save data** (or the key `s`) saves the frames received since the last clear (or since
  the start, if you did not clear) to a new folder `recordings/saves/<date>_<time>/`:
  - `data.csv`: one row per frame: `stamp,receive,x,y,z,qx,qy,qz,qw`;
  - `window.png`: a picture of the window at the time of the save;
  - `info.json`: frames, lost frames, lost percent and duration.
- **Browse saves** opens a second window. It lists the saved folders (newest first, with
  frames and lost percent), shows the picture of the selected one, and has the buttons
  **Rename**, **Delete** (asks first), **Open folder** and **Refresh**.

Only saved data is kept. Frames that you did not save before a clear, or before you stop
the tool, are dropped. So press **Save data** before **Clear old data** if you want to keep
the last survey.

Close the window, or press Ctrl+C in the terminal, to stop.

### 3.2. Read the window

- **Top left, rate line:** frames received per second over the last 30 s. It should stay
  on the dashed line (the Motive frame rate). A drop means Motive lost the body there.
- **Top left, under the rate line: height z** of the body (m) on the same time axis, with
  the same colours as the maps. A hole in it is a time with no frames. Read the two charts
  together to see at which height the rate drops. The two charts have the same size.
- **Mouse on a time chart:** move the mouse over the rate chart or the height chart. A
  vertical line marks that time on both charts, and the lower left corner of each chart
  shows the time, the rate and the height z at that time.
- **Top right, state:** `OK`, `LOW RATE` (under 95% of the frame rate) or `NO DATA` (no
  frame for more than 0.2 s), the frames and lost frames so far, and the last position.
- **Bottom, three small maps (help only; the two time charts are the main view):** the path seen from the top (x-y) and from two sides (y-z, x-z).
  Each point is coloured by the share of frames received in the 0.25 s before it: green
  95% or more, yellow 60-95%, red under 60%. A red cross is the last position seen before
  a gap; the longer the gap, the bigger the cross. The black circle is the body now.

Areas with yellow or red points and crosses are covered badly: turn or move cameras
toward them, or add markers to the body, then press `c` and walk the area again.

Lost frames are found from the Motive frame times, so they show what Motive did not
send. A slow network shows as a lower rate line without crosses.

### 3.3. Output files

Each run writes to `recordings/` (not in git):

- `mocap_rate_tracking_<date>_<time>.csv`: every frame, with the columns `stamp` (time
  Motive took the frame, Motive PC clock), `receive` (time this computer got it), `x, y, z`
  (m) and `qx, qy, qz, qw` (orientation);
- `mocap_rate_tracking_<date>_<time>.png`: a picture of the window when the run stopped,
  and one more picture each time you press `s`.
