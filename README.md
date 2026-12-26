# mocap_calibration_tools

![The Live tab of the mocap_rate_tracking page while a box is thrown through the scoring zone](docs/images/mocap_rate_web_live.webp)

This repository has a tool to check the quality of an OptiTrack Motive motion capture
(mocap) system, so that you can adjust the camera positions and angles to get the best
tracking in the mocap zone. While you move an object through the zone where you need
tracking, the tool shows two problems:

- signal gaps: frames that Motive did not send;
- drops in the frame rate (the ideal rate is 120 Hz);
- late frames: frames that arrive late because of the network (for example Wi-Fi).

It shows every frame as a point on maps of the zone. A green point means the tracking there
is good. A red point is a lost frame. Each session can be saved and viewed again later. The
picture above shows the page while a box is thrown through the zone.

The tool is `mocap_rate_tracking/mocap_rate_web.py`: a small Python program that shows the
page in a web browser. It reads the VRPN stream of Motive directly, so it needs no ROS.

A second, smaller tool, `mocap_record`, records every frame of one rigid body to a CSV file
on any Linux computer, for example the computer of a robot that uses the mocap data, and
prints a report: lost frames, late frames and where the body was when frames were lost.
See [3. mocap_record](#3-mocap_record-record-on-any-computer).

## Table of contents

- [1. Setup](#1-setup)
  - [1.1. Before you start](#11-before-you-start)
  - [1.2. VRPN and the Motive settings](#12-vrpn-and-the-motive-settings)
  - [1.3. Where to run the tool](#13-where-to-run-the-tool)
  - [1.4. Get the code](#14-get-the-code)
  - [1.5. Build](#15-build)
  - [1.6. Python](#16-python)
- [2. mocap_rate_tracking (web page)](#2-mocap_rate_tracking-web-page)
  - [2.1. Run it](#21-run-it)
  - [2.2. Open the page](#22-open-the-page)
  - [2.3. Read the page](#23-read-the-page)
  - [2.4. Saved files](#24-saved-files)
  - [2.5. Problems](#25-problems)
- [3. mocap_record (record on any computer)](#3-mocap_record-record-on-any-computer)

## 1. Setup

### 1.1. Before you start

- A Linux computer on the same network as the Motive PC. The tool runs there, so this
  README calls it the **tool computer**. You look at the page in a web browser on that
  computer or on another computer of the mocap network. See
  [1.3. Where to run the tool](#13-where-to-run-the-tool).
- In Motive: VRPN streaming on, and the rigid body you want to track created and active.
  See [1.2. VRPN and the Motive settings](#12-vrpn-and-the-motive-settings).
- Python 3.7 or newer, g++, make, cmake and git. On Ubuntu, install them with:

  ```bash
  sudo apt install python3 build-essential cmake git
  ```

  If cmake is missing, `build.sh` installs it with pip into `build/`; this needs the
  `python3-venv` package on Ubuntu.
- conda is **not** needed.

### 1.2. VRPN and the Motive settings

VRPN is a network protocol (with an open-source library) for streaming tracker data.
Motive has a built-in VRPN server, so any computer on the mocap network can read the
rigid bodies without installing OptiTrack software.

What you need is just a VRPN client on the computer that uses the mocap data (this tool,
or the computer that feeds the data into a robot policy, for example the robot itself):

- Without ROS: use the VRPN library, https://github.com/vrpn/vrpn (C++, with Python
  bindings). A client reads a rigid body by the address `<rigid body name>@<Motive PC IP>`,
  port 3883. This tool does this: `build.sh` builds a small VRPN client, `build/vrpn_stream`.
- With ROS 2: use the `vrpn_mocap` package, https://github.com/alvinsunyixiao/vrpn_mocap
  (install with `sudo apt install ros-<distro>-vrpn-mocap`). It publishes each rigid body
  as a ROS topic, `/vrpn_mocap/<rigid body name>/pose`.

The only setup in Motive is to turn on VRPN streaming in the Streaming pane, as in the
picture: **Broadcast VRPN Data** on (port 3883, the default). The other switches in the
picture are for other OptiTrack streams; this tool does not use them. Do not start a rigid
body name with a digit, because `vrpn_mocap` cannot use such names.

![The Streaming pane of Motive 2.3 with Broadcast VRPN Data on](docs/images/motive_streaming_pane.png)

### 1.3. Where to run the tool

Run the tool on a computer that is connected to the mocap network **by an Ethernet
cable**. Other computers, for example a laptop on Wi-Fi, only open the web page to look
at it.

Why: the tool finds lost frames from the frames it receives. On a cable the network
loses almost nothing, so the lost frames you see are frames that Motive did not send:
places the cameras do not cover well. On Wi-Fi, frames lost or delayed by the radio link
add to them, and you cannot tell the two causes apart.

A laptop (also a Mac) can still be used to watch the page while you walk with the body:
join the mocap network (cable, or its Wi-Fi) and open `http://<tool computer IP>:8780`.
Nothing needs to be installed on the laptop.

### 1.4. Get the code

Run in the folder where you keep your checkouts (use the URL of this repository):

```bash
git clone <URL of this repository> mocap_calibration_tools
cd mocap_calibration_tools
```

All commands below run from this folder (the root of the repository).

### 1.5. Build

Run once:

```bash
bash build.sh
```

`build.sh` downloads the VRPN source into `build/vrpn`, builds it, and writes
`build/vrpn_stream` and `build/mocap_record`. Expected last line:
`Built .../build/vrpn_stream and .../build/mocap_record`. If you already have
a VRPN source checkout, set `VRPN_SRC` to it to skip the download, for example
`VRPN_SRC=$(pwd)` in that checkout.

### 1.6. Python

The tool uses only Python's standard library, so the system `python3` is enough. Nothing
else to install.

## 2. mocap_rate_tracking (web page)

The tool runs on the tool computer, which receives the Motive stream, and shows a web page.
Only the tool computer itself and computers of the networks in `--allow` can open it. There
is no login:

- Every computer that can open the page can use every button: Start / Pause, Save data, Clear old data, Rename and
  Delete, as on the tool computer.
- With `--view-only-others`, only the tool computer can change data. Other computers then
  only view: they see the live session and the saved sessions and can download a CSV, but the buttons
  that change data are hidden, and the tool refuses these actions from them. The page
  shows "View only" at the top right.

### 2.1. Run it

From the root of this repository, on the tool computer. Replace `<Motive PC IP>` with the
IP address of the Motive PC, for example `192.168.1.10`:

```bash
python3 mocap_rate_tracking/mocap_rate_web.py --body box --server <Motive PC IP>
```

Expected output: `Reading box@<Motive PC IP>. Open http://localhost:8780 ...`. Press Ctrl+C
to stop. Options:

- `--body`: rigid body name in Motive at the start (the page can change it, see 2.3);
  `--server`: IP address of the Motive PC (needed);
- `--fps`: Motive frame rate (default 120);
- `--port`: web port (default 8780);
- `--allow`: networks that may open the page, comma separated, for example
  `192.168.1.0/24` (default: the private networks `10.0.0.0/8`, `172.16.0.0/12` and
  `192.168.0.0/16`; the tool computer itself is always allowed). Other computers get
  "403 Forbidden".
- `--view-only-others`: only the tool computer can change data; other computers can only view.

### 2.2. Open the page

- On the tool computer: http://localhost:8780
- On another computer of the mocap network: `http://<tool computer IP>:8780`

Everyone sees the same live session. If a firewall on the tool computer blocks the port,
allow it only from the mocap network, for example
`sudo ufw allow from 192.168.1.0/24 to any port 8780 proto tcp`.

### 2.3. Read the page

The picture at the top of this README shows the Live tab after one throw of a box.

The page has two tabs, **Live** and **Saved sessions**. The Live tab has two columns. Left:
the session since the last clear (numbers, then the controls in the order you use them), then
the scoring zone. Right: what happens over time (rate, height), then where the body went
(three maps), then the **Legend** of the marks. The controls are on the left on both demo pages
(also on the catch operation page of `real_humanoid_catching_demo`).

**Scored frames:** a frame is scored (used in the numbers) only after **Start**, and only
inside the scoring zone when **Score only inside the scoring zone** is on. Frames that are not scored
are still drawn, in gray, and saved.

**Top bar (status):** `WAITING` (no frame yet), `OK`, `LOW RATE` (under 95% of the frame
rate) or `NO DATA` (no frame for more than 0.2 s). The status and the **Rate** number use
the frames of the last 0.5 s, so they show the newest state.

**Object (top of the Session card, Live tab):** the rigid body that is read now. To read
another one, type its name as in Motive (case too, for example `robot_trunk`) and press **Change object** or
Enter. This clears the live session and goes back to Pause, so the page asks first when the
session has scored frames that were not saved. Like Save data and Clear old data, it is hidden on computers
that may only view (with `--view-only-others`).

**Frames received per second** (30 s window, one dot per sample, 10 samples per second):

- Each dot is the number of frames received in the 0.2 s around it (24 frames at 120 Hz; each
  lost frame lowers the dot by 5 Hz). So a drop sits where the frames were lost, and the
  line ends 0.1 s before now.
- The dots should stay on the dashed line (the Motive frame rate). A drop means Motive
  lost the body.
- Dot colours (legend under the chart): blue, scored; gray, not scored (paused, or outside
  the zone); red, no frames at all (0 Hz). The rate uses every frame, also when paused.

**Height z of the body:** on the same time axis, one point per frame, with the same marks
as the maps (below). A hole is a gap of more than 0.5 s.

**Use the two time charts:**

- **Mouse on a chart:** a vertical line marks that time on both charts, the lower left
  corner shows the rate and the height at that time, and each map shows the frame at that
  time as a purple dot.
- **Zoom:** drag across a chart to mark a time range; both charts
  then show only that range. Double-click a chart, or press **Reset zoom** (above the
  chart, shown while zoomed), to see the whole window again.
- **Scroll back in time:** shift+drag a chart left or right (up to 1 hour back). A zoom or
  a scroll stops the auto-scroll; the times are then measured from the moment it stopped.
  **Resume auto-scroll** follows the newest data again and ends the zoom.
- **Pause stops the scrolling too:** after **Pause**, the frames-per-second chart and the height
  chart keep the last 30 s before Pause (times measured from the moment of Pause). The tool
  still receives frames during the pause. **Start** makes both charts follow the newest data
  again; the frames of the pause are then on the time axis in gray (not scored).
  **Resume auto-scroll** shows the newest data while paused.

**Three small maps** (top view x-y, side views y-z and x-z, 1:1 scale): where the body went
since the last clear, one point per frame.

- Green point: a frame received.
- Red hollow point: a lost frame, estimated on a straight line between the frames before
  and after the gap. Only gaps of at most 0.5 s are estimated.
- Dashed red line: a gap of more than 0.5 s, from the last position before it to the first
  position after it (no estimated points).
- Red cross: the last position before a gap; a bigger cross is a longer gap.
- Gray points (filled or hollow): not scored (paused, or outside the zone). The scoring zone,
  when it is used, is drawn with blue dashed lines: the four-sided area on the top view, its
  extent and z limits on the side views.
- Black dot in a ring: the body now, drawn on top of all points. The ring is gray when its
  last frame was not scored; "Last position" ends with "· outside the zone" when the body is
  outside a zone that is used.
- **Zoom:** scroll on a map to zoom around the mouse, drag to move it; **Reset view**
  (above the map, shown while zoomed) or a double-click goes back. This zoom is only in
  that browser.
- **Axes** button: sets the axis ranges of that map in metres (an empty box is automatic;
  **Automatic** clears all four). A map with set ranges shows exactly that range, not at
  1:1 scale. The ranges are saved on the tool computer in `recordings/map_ranges.json`
  and used on every computer, also after a restart.

**Session since the last clear** (right, top): rate, lost frames, frames scored, gaps, late
frames and last position. Lost frames, frames, gaps and late frames are scored numbers. A late
frame is not lost, but it arrived more than 1.5 frame periods after the frame before; "max" is
its longest delay. Below the numbers are the controls, from top to bottom:

1. **Score only inside the scoring zone** (switch): on, only frames inside the zone are
   scored; a gap is scored when the frame before or after it is inside. Off, the zone is kept
   but the whole space is scored. It is grayed while the zone is locked (see below).
2. **Scoring state:** gray "Paused: not scoring", amber "Started: waiting for the box to enter
   the zone" (only when the zone is used) or green "Scoring". The top bar shows the same state.
3. **Start** (blue) / **Pause** (red), key `p`: starts or pauses scoring, for every browser.
   The page opens paused. The paused time is never scored as lost frames.
4. **Save name** (optional): letters, digits, `.`, `_`, `-`; without a name the folder is
   `<date>_<time>`.
5. **Save data** (key `s`): saves the frames since the last clear, scored or not, with the zone
   of the session. **Clear old data** (key `c`): starts a new session; Start / Pause stays as
   it is. Frames that were not saved are dropped, so press Save data first if you want to keep
   them.

A typical use: set the zone, press Start, throw or carry the body through the zone a few
times, press Pause, type a name, press Save data, then Clear old data for the next session.

**Scoring zone** (right, below the session): a four-sided area on the floor, and if set a z
range. Drag the corners 1-4 on its map, or type the corners and z in the table, then press
**Save zone**. The small red (+x) and green (+y) arrows mark the centre of the zone.

- Whether the zone is used is set by the switch **Score only inside the scoring zone** in the
  Session card (above).
- **One zone per session:** the zone and the switch can change only before the first Start
  of the session. After that the editor is locked; to change the zone, save the session,
  press Pause and Clear, then change it.
- The zone is saved on the tool computer in `recordings/score_zone.json`, and each save keeps
  the zone of its session.

**How to check the coverage:** press Start, then walk slowly with the rigid body through the whole area you need, at
every height you need (also low, near the floor, if objects are caught or land there).
Areas with red hollow points, dashed red lines and crosses are covered badly: turn or move
cameras toward them, or add markers to the body, then press Clear old data and walk the area
again.
Lost frames are found from the Motive frame times, so they show what Motive did not send.
A slow network shows as a lower rate line without lost frames, and as late frames: on a
cable they should be near 0; on Wi-Fi they show how often and how long frames arrive late.

**Saved sessions** tab: the list of saves (newest first, with the object, scored frames, lost
percent and duration). Select one to see its charts, with the time from the start of the
save. The charts and maps work as on the Live tab; on a zoomed time chart, shift+drag
moves the zoomed range. A save is scored with its own zone (drawn on its maps), not the
current one; "Scored in" names it. Old saves without a zone show "no zone saved: whole
space". The buttons **Rename**, **Download CSV** and **Delete** (asks first) act on
the selected save.

### 2.4. Saved files

Each save is a folder `recordings/saves/<name>/` (not in git):

- `data.csv`: one row per frame: `stamp` (time Motive took the frame, Motive PC clock),
  `receive` (time this computer got it), `x, y, z` (m), `qx, qy, qz, qw` (orientation),
  `interpolated`: `0` for a frame from Motive, `1` for a lost frame estimated on a straight
  line between the frames around a gap of at most 0.5 s (the quaternion is normalised),
  `scoring`: `0` paused, `1` started, `2` first frame after a Start.
  Use only rows with `interpolated` = 0 when you need measured data;
- `info.json`: save time, object (rigid body name), scored frames, lost frames, lost percent,
  duration (s), and the zone of the session (`zone`, `zone_only`). The numbers, like all
  numbers on the page, use only frames from Motive, never estimated rows.

### 2.5. Problems

| What you see | What to check |
|---|---|
| `.../build/vrpn_stream is missing: run build.sh first` | Run `bash build.sh` (section 1.5). |
| `OSError: [Errno 98] Address already in use` | Another program uses port 8780, often an older copy of this tool. Stop it, or start with another port, for example `--port 8781`. |
| The page stays at `NO DATA` or `WAITING` | In Motive: VRPN streaming is on and the rigid body is active and seen by the cameras. The `--body` name matches the name in Motive exactly (case too). `--server` is the IP address of the Motive PC. This computer can reach it: `ping <Motive PC IP>`. |
| Another computer gets "403 Forbidden" | Its address is not in `--allow`. Add its network, for example `--allow 192.168.1.0/24`. |
| `NO DATA`, but Motive shows the body tracked (for example after cameras were switched to MJPEG and back) | The VRPN sender of Motive is stuck. In Motive, open View → Data Streaming Pane and turn **Broadcast VRPN Data** off and on. If that does not help, save the project and restart Motive. |
| The buttons Start / Pause, Save data, Clear old data, Rename and Delete are missing ("View only") | The tool was started with `--view-only-others`, and this is not the tool computer. Use the page on the tool computer to change data. |
| Another computer cannot open the page at all | A firewall on the tool computer blocks port 8780 (section 2.2), or the computer is not in the mocap network. |

## 3. mocap_record (record on any computer)

`mocap_record` records every frame of one rigid body, as this computer receives it, until
you press Ctrl+C. Use it on the computer that uses the mocap data (for example a robot on
Wi-Fi), to see whether frames are lost or late there, for example while someone throws the
object. It only listens to Motive. On that computer, get this repository and run
`bash build.sh` (sections [1.4](#14-get-the-code) and [1.5](#15-build)); it builds
`build/mocap_record`.

Record, from the root of this repository (replace `<Motive PC IP>`; `box` is the rigid
body name in Motive):

```bash
build/mocap_record box@<Motive PC IP>
```

It prints the number of frames received in each second (expected: the Motive frame rate,
for example 120; 0 means Motive sends nothing, for example because it cannot see the body).
Press Ctrl+C to stop. The file `mocap_record_<date>_<time>.csv` (in the current folder; a
second argument gives another file name) has one row per frame: `stamp` (time Motive took
the frame, Motive PC clock), `receive` (time this computer got it), `x, y, z` (m) and
`qx, qy, qz, qw` (orientation). The two clocks are not synchronised, so only differences
inside one column have a meaning.

Report (needs Python 3 with numpy):

```bash
python3 mocap_record/mocap_record_report.py mocap_record_<date>_<time>.csv
```

It prints the frame rate, the lost frames (gaps in the Motive frame times), the spread of
the time between received frames (network jitter), the extra delay on top of the fastest
frame, frozen frames (the same pose sent again) and the longest gaps with the position of
the body at that moment.
