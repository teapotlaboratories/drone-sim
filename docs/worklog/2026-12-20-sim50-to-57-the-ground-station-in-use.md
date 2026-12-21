# The ground station in use — SIM-50 to SIM-57

**Written 2026-12-20, after the fact.** The work happened on 2026-09-02 and 2026-09-03, driven
by the owner flying the SIM-45/46 ground station and reporting what went wrong. The findings
below were recorded at the time in `docs/todo.md`; this log gathers them because the rule says
non-trivial work gets a worklog, and this one was not written as it went. That is the gap it
closes, not a claim that it was kept live.

Every ticket here started from something the owner said while using the page. None came from a
plan.

## SIM-50 — the leash was too short, and it was hiding a real bug

*"Why can't I move forward anymore from that position"*, then *"why is the limit necessary"*.

- The 50 m radius fence stopped the aircraft barely outside the plaza CitySample spawns in.
- The fence was not load-bearing for safety. The SITL interlock (take-off refused unless the
  AirSim RPC answers) and the rosbridge publish allowlist (`/mission/command` only) are.
- **The real defect was the page.** The owner's session measured **10.0 commands/s**: the
  browser's key auto-repeat, with no `ev.repeat` guard. At a 2 m step that moves the target at
  20 m/s against `MPC_XY_VEL_MAX` = 12 m/s, so the aircraft chases a target it cannot catch.
- Fixed: `ev.repeat` guard; defaults raised to 500 m radius and a 2–120 m band; the limits are
  shown and editable on the page; a notice appears when a move is clamped.
- `alt_min_m` is a **floor**, and clamps in the other direction from the ceiling. A test pins it.

## SIM-51 — joystick overlay

- Two sticks over the spotlighted view. The joystick speed follows the step size.
- **A JavaScript temporal dead zone killed the page twice.** A top-level `const` read before its
  line throws and aborts the rest of the script. Constants moved to the top, plus a guard test
  that strips comments and checks declaration order.
- `.viewport` was not a positioning context, so the sticks rendered at the bottom of the page
  while every functional test passed. Found only by looking at it.

## SIM-53 — take-off altitude is relative to the aircraft

*"I can't takeoff."* The aircraft was parked on a roof at `z = -18.58`; "take off to 10 m" was
absolute, so it commanded an **8.6 m descent into the roof**. PX4 armed, never climbed and
auto-disarmed, with no error anywhere.

- Manual mode: take-off target = current altitude + requested height.
- Mission mode stays absolute, because scenarios' `waypoints_enu` heights are absolute.
- Verified by the owner flying it.

## SIM-54 — `web_ui.sh` bounced a whole component for one dead process

*"Depth camera is missing now."*

- `depth_view` had never been added to the SIGINT list. A `.replace()` without an assertion
  silently did nothing, so it only ever died by SIGKILL (`exit code -9`), which was first misread
  as an out-of-memory kill. `memory.events` said `oom 0`.
- `pkill -f chase_camera` would also have matched and signalled the XRCE agent's supervisor.
  Patterns are now `<pkg>.launch.py` and `lib/<pkg>/<pkg>`, with a test.

## SIM-55 — rates on the page, so "is it laggy" can be answered by looking

*"The video stream is very laggy. Is it the simulation speed or the stream?"*

- Simulation ran at **1.000× real time**. The ~1.4 s frame "age" was a **fixed** clock-epoch
  offset (drift −0.009 s over 22 s), not latency. A growing offset would have meant the
  simulator falling behind.
- The lag was frame rate. New `sim_stats` node publishes `/sim/rates` at 1 Hz; each pane shows
  its own source rate.

## SIM-56 — 30 Hz chase camera, and the encoders that did nothing

*"Can we increase it to 30 FPS, and improve the stream with proper encoding?"*

- `web_video_server`'s H.264, VP8 and VP9 streamers produced **zero bytes**, even from a genuine
  raw topic, and the server **aborted** (`Broken pipe`, uncaught) when a client disconnected.
- Decisive: republishing 1080p to a raw topic sustained only **8.2 Hz of a 30 Hz source**, so
  transcoding could never have reached 30 FPS. MJPEG tuned at the source instead.
- Chase now **30 Hz at 5.03 Mbit/s**, down from 10 Hz at 9.83 Mbit/s (1280×720, `-q:v 12`).
- **`width`/`height` had been cropping, not scaling.** `-video_size` before `-i` sets the x11grab
  capture region. Caught because a "smaller" capture ran slower (17.6 vs 30.0 fps).
- **The rate meter was the slow thing.** `/sim/rates` read 18–19 Hz for a 29.99 Hz topic, because
  rclpy deserialised every JPEG to take a timestamp. `raw=True` fixed it (30.24 vs 30.000).

## SIM-57 — the scene is rendered six times a frame

*"Why is the onboard only 8 Hz?"*, then *"A game can easily run 60 FPS on this machine."*

- **The first diagnosis was wrong.** It blamed the game thread at 99.5% CPU; Unreal's `stat unit`
  showed Game 18.5 ms of a 116 ms frame. The 99.5% was the game thread spin-waiting on the
  renderer. The owner's pushback is what sent the measurement inside the engine.
- `stat scenerendering`: **InitViews CallCount 6**. Main view, the drone camera (`ForceUpdate`),
  the depth camera, and **three GPU-LiDAR captures** (`LidarCamera.cpp:350-352`), two of which
  are discarded because `GroundTruth` and `GenerateIntensity` gate the data, not the render.
- The LiDAR cannot be turned down, only off: its guard fires 595× over threshold.
- Disabled in `sim/ue5/settings.json`, by the owner's decision ("configure it from the
  configuration file", not a `--no-lidar` flag). `citysample-gate1` dropped `lidar`;
  `tests/test_sensor_config.py` keeps scenarios and settings consistent.
- Measured at the identical CitySample view:

| run | LiDAR | ForceUpdate | perception | frame |
|---|---|---|---|---|
| A | on | on | off | 83.93 ms |
| B | off | on | off | 54.13 ms |
| C | off | off | on | 58.05 ms |
| D | off | on | on | 59.80 ms |

  A→B is **+55% frame rate**. C vs D is ~3%, inside the noise, so `ForceUpdate` stays on.
- **A methodology miss:** the first attempt measured Blocks, because `sim_up.sh` defaults to it
  without `--world`. The frame JPEG sat at 51 KB where a streamed city is ~125 KB.
- Still open: the frame is render-thread bound from an editor build against uncooked content.

## What lands

374 off-target tests. Stack torn down and verified after every run.
