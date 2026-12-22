# PX4 lockstep, and the GPU-LiDAR's cost, on Cosys-AirSim 4.0.0 — SIM-60, SIM-61

**2026-12-21.** With `LockStep: true`, the SIM-59 bring-up stalled: AirSim logged "Enabling
lockstep mode", then PX4 logged `simulator_mavlink poll timeout 0, 25` on every cycle and
`/fmu/out` never spoke. This log works out why.

## What the stalled run showed (SIM-59, CitySample)

From that run's `sim_up.sh` output: the vehicle-settle step ran **before** PX4 connected, and
the stall came **after** ("waiting for /fmu/out telemetry and a FINITE EKF origin" → FATAL). So
the pause-and-probe that SIM-30 added, the first suspect in the ticket, ran too early to be the
cause, unless it ran again later. Not yet confirmed.

## How the handshake works, read from source

AirSim (`AirLib/.../MavLinkMultirotorApi.hpp`, 5.8-v4.0.0):

- `sendHILSensor` (:1790) sends, clears `received_actuator_controls_`, and if lockstep is active
  calls `world_->pauseForTime(1)`: the **physics world** pauses until PX4 answers, for at most
  1 s of wall clock (`ScheduledExecutor::nanos()` is `std::chrono`, not the sim clock).
- `handleLockStep` (:1609) turns lockstep on when PX4's `HIL_ACTUATOR_CONTROLS.time_usec` equals
  the last sensor timestamp, and calls `world_->pause(false)`.
- `update` (:126) drops every tick while waiting for PX4. After 1 s of **sim** time with no answer,
  it logs `timeout on HilActuatorControlsMessage, resetting lock step mode` and starts over.
  Upstream documents this recovery (`docs/px4_lockstep.md`, commit `91f7a4ef`).
- With `SteppableClock`, sim time advances one step (20 ms × `ClockSpeed`) per physics
  `World::update` (`physics/World.hpp:45`), so it stands still while the world is paused.

PX4 v1.16 (`simulator_mavlink/SimulatorMavlink.cpp`): each `HIL_SENSOR` sets PX4's clock
(:494) and progresses its lockstep component. Controls go out only when `actuator_outputs_sim`
updates **and** every lockstep component (each work queue, the logger) has caught up (:1040).
`poll timeout` (:1197) means **nothing at all** arrived from AirSim for 1 s.

**One shared switch.** `simPause`, which our bring-up uses to hold the vehicle while World
Partition streams (SIM-30), lands in the same `ScheduledExecutor` pause flag
(`SimModeWorldBase::pause` → `PhysicsWorld::pause` → `World::pause`). Each answer from PX4 calls
`pause(false)`, which un-pauses physics under a bring-up that paused it. Any `pause` call also
cancels lockstep's 1 s timer.

So "AirSim never sends again" needs AirSim's update loop to stop, not just to wait. The documented
recovery should otherwise resend about once a second.

## Next

A bring-up on **Blocks** (no streaming, no pause-and-probe) with lockstep on and **no flight**,
counting AirSim's enable and reset messages and PX4's poll timeouts. If Blocks stalls too, the
handshake itself is at fault. If it doesn't, our CitySample bring-up is.

## Blocks, lockstep on, no flight — 10:10 UTC

**It works.** AirSim connected to PX4 at 10:13:53.186 and logged "Enabling lockstep mode" 52 ms
later. PX4 logged **zero** `poll timeout`s. AirSim logged no lockstep reset. The vehicle settled at
z = +0.575 m, and the EKF origin was sane (ref_alt 123.324 m vs GPS 123.324 m). `sim_up.sh`
exited 0, and `--down` verified the teardown.

So the handshake itself is sound. The SIM-59 stall is specific to CitySample: World Partition
streaming, the pause-and-probe, a PX4 restart after a ground repair, or slow frames. The stalled
run's bring-up log was not kept, so it cannot say which. The same probe on CitySample comes next,
and this time it keeps the full log.

## CitySample, lockstep on, no flight — 10:46 UTC

**It came up.** `sim_up.sh` exited 0: settled at z = +0.662 m without a ground repair or PX4
restart, and the EKF origin was sane (123.026 m vs 123.026 m). The SIM-59 stall **did not
reproduce**.

This time the handshake shows the documented recovery at work. In the first 19 s after
connecting, AirSim logged 5 × "Enabling lockstep mode" and 4 × `timeout on
HilActuatorControlsMessage, resetting lock step mode` (10:47:27, :29, :37, :43), and PX4 logged 7
`poll timeout`s. Then it settled, with nothing after 10:47:43. These are early-frame hitches
(streaming, shader work) longer than lockstep's 1 s budget. Lockstep drops out and re-engages, as
upstream says it should.

So the SIM-59 run differed in something this one did not reproduce. In that run PX4 logged poll
timeouts with no end, and AirSim never logged a reset after its one "Enabling", so AirSim's update
loop had stopped altogether. The likeliest difference: it was the **first** bring-up on the new
plugin, with a cold shader and DDC cache, so frame hitches were far longer. The bring-up's own
`simPause` also shares lockstep's pause flag (above) and could stop the loop if it landed inside
a lockstep wait. Neither is proven. A stall that happens only on a cold cache is still a stall a
fresh machine would hit, which matters under the Docker-reproducibility goal.

Not yet shown: a **flight** with lockstep on, and repeatable timing. Both need the owner's go-ahead
for a flight.

## SIM-61 — the GPU-LiDAR's frame cost on 4.0.0, 10:55 UTC

Same method and view as SIM-57: CitySample spawn, `--display`, no flight, Unreal's `stat unit`
overlay captured with `x11grab` twice per configuration, 10 s apart. Only `gpulidar.Enabled`
differs between the two runs (16 channels, 512 per cycle, 10 rotations/s).

| LiDAR | Frame | Game | Draw (render thread) | GPU |
|---|---|---|---|---|
| on | 97.73 / 96.84 ms | 13.04 / 12.60 | 90.88 / 90.27 | 53.58 / 52.94 |
| off | 60.61 / 63.23 ms | 14.13 / 13.07 | 20.38 / 20.37 | 37.27 / 37.89 |

**Still about +35 ms a frame**, roughly 16 → 10 FPS, the same penalty SIM-57 measured on 3.4.1
(84 vs 54 ms). The cost sits almost all on the render thread (Draw 20 → 90 ms). **Decision: the
LiDAR stays off.**

Why 4.0.0's fix didn't help: it removed the two **unread** captures, but the cost was never mainly
those. 4.0.0 captures one depth view per 60° slice (`kMaxCaptureSpanDegrees`, up to 8 per tick),
so at 10 rotations/s and ~16 FPS each frame needs ~3–4 depth captures to keep up with the sweep.
Multirotors default to `AsyncCaptureMode` (`GPULidarSimpleParams.hpp:72`), the path patch 0006
guards. `RotationsPerSecond` is the setting that would move this number. Testing it is a
separate decision, since it changes what the sensor delivers.

- 0006: **0** "readback incomplete" warnings with the LiDAR on, so its guard never fired. The
  re-cut code ran on the async path without breaking capture, but its drop-a-slice branch is
  still unexercised.
- **Not verified:** that point clouds reached ROS 2. The rate check found no LiDAR topic in
  either run, and this measurement did not establish whether that is expected in this graph.
- **Two harness slips, both mine.** The first SIM-61 attempt (10:47) captured no overlay: the
  console helper imported `cosysairsim`, which is not installed in `sim-ros2`, and the script
  swallowed the error. It now uses the repo's `scripts/airsim_rpc_client.py` and fails loudly.
  And `--down`, called from inside the measurement script, flagged that same script as a
  "detached bring-up / runner" and exited 1. The containers were all gone, and `docker ps -a`
  confirmed it afterwards.
- **Unexplained:** the LiDAR-off bring-up (default settings, lockstep off) stopped at "no finite
  EKF origin" 2 s after the previous teardown, having logged "renderer link up after 0s". The
  renderer was up with the vehicle on the ground, so its frame timing stands. The PX4 log was not
  kept, so the bring-up failure itself is open.

## The first flight with lockstep on — CitySample gate, seed 1, 13:54 UTC

Owner-approved, SITL. `--settings` was `sim/ue5/settings.json` with only `LockStep` set to true
(kept as `out/sim60/gate-lockstep/settings-lockstep-on.json`), and the chase camera recorded.

**Gate 2/2, outcome success**, 189.9 s wall (SIM-59 flew the same seed without lockstep in 186.5
s). The chase video (`out/sim60/gate-lockstep/chase.mp4`, 84 s: the recorder keeps frames, not
wall time) shows spawn on the street, the climb, the cruise between buildings, and the landing
back on the street.

| time (UTC) | event |
|---|---|
| 13:55:19.518 | lockstep enabled, 45 ms after PX4 connected |
| 13:55:23.791, 13:55:32.337 | two resets, each re-enabled within 30 ms; PX4 logged 3 `poll timeout`s around them |
| 13:56:07 | armed — **no lockstep event from here to the end** |
| 13:56:09 | take-off detected |
| 13:56:51 | landing |

So lockstep held through the whole flight. The resets were bring-up hitches, 35 s before arming.

- `max_pose_split_m` **0.803 m** against 0.38 m in SIM-59's run. The SIM-27 probe notes it is
  above the 0.5 m that healthy landings stay under, without meeting its fault condition. One run
  of each cannot say whether lockstep causes it. Watch it in the repeat.
- `lidar_readback_drops` 0 (the LiDAR is off).

**Still open for SIM-60:** repeatable timing, the point of lockstep, which needs a second flight
of the same seed to compare; the shared pause switch; and whether to make `LockStep: true` the
default.

## The repeat flight, and what lockstep does and does not make repeatable — 14:04 UTC

Owner-approved, SITL, identical to the first: seed 1, the same settings file, chase recorded
(`out/sim60/gate-lockstep-2/`). **Gate 2/2 again.** Three lockstep resets, all during bring-up
(the last at 14:05:51, 34 s before arming at 14:06:25), and none in flight.

Both bags measured with the same script, every time taken from arming:

| | flight 1 | flight 2 | difference |
|---|---|---|---|
| reach 28 m, PX4 time | 17.665 s | 18.669 s | +1.004 s |
| reach 28 m, wall | 13.381 s | 13.366 s | −0.015 s |
| landed, PX4 time | 77.831 s | 78.913 s | +1.082 s |
| landed, wall | 73.522 s | 73.638 s | +0.116 s |
| PX4 s per wall s | 1.059 | 1.072 | |
| max pose split | 0.803 m | 0.657 m | (0.38 m without lockstep, SIM-59) |

**The flights match in wall time, not in PX4 time.** Reaching altitude and landing agree within
0.12 s by the wall clock, but differ by a steady ~1 s by PX4's clock, and the positions at fixed
PX4 times differ accordingly (x = 10.42 vs 11.66 m at 30 s). That is what this graph predicts:
lockstep binds **AirSim and PX4** to one clock, but the mission comes from `offboard_control`, a
ROS 2 node on wall-clock timers. The point of the flight where it acts lands at a different PX4
time each run. The sim also ran slightly **faster** than real time (1.06–1.07), so PX4 rarely
waited on AirSim, and lockstep had little lag to absorb on this machine.

**Conclusion for SIM-60.**
- Lockstep **works and is safe to fly**: two gates out of two, unbroken from arming to landing,
  and it self-recovers from bring-up hitches as upstream documents.
- It does **not** make a run repeatable on its own. That needs the ROS 2 side on sim time
  (`use_sim_time` and a `/clock` the controller obeys): a separate, larger change, so a new
  ticket rather than an extension of this one.
- Pose split above 0.5 m in both lockstep runs (0.80, 0.66) against 0.38 m in the one run
  without. Two against one is a hint, not a finding.
- **Recommendation: leave `LockStep` false by default for now.** It buys no repeatability yet,
  and the pose split is unexplained. Turn it on with the ROS 2 sim-time work, when it would.

## The A/B — lockstep on vs off, 8 flights, 14:29–15:04 UTC

Owner's call: *"do a/b"*. CitySample gate, SITL, chase recorded, torn down after every flight.
Seeds 1–3 alternated on/off (two carbonite turns), plus a **loaded** pair: seed 1 with the
GPU-LiDAR on (~97 ms frames, SIM-61). Settings differ only in `LockStep` (and `gpulidar.Enabled`
for the pair): `out/sim60/ab/*.json`. A seed sets the spawn pose only, so these are not varied
conditions.

| run | lockstep | outcome | in-flight resets / PX4 poll timeouts | pose split |
|---|---|---|---|---|
| seed 1 | on | **fail**, 0/2, timeout in takeoff | 0 / 0 | 1.54 m |
| seed 1 | off | **fail**, 0/2, timeout in takeoff | 0 / 0 | 0.63 m |
| seed 2 | off | **fail**, 2/2, timeout in land | 0 / 0 | 0.48 m |
| seed 2 | on | **fail**, 2/2, timeout in land | 0 / 0 | 0.58 m |
| seed 3 | on | pass 2/2, 184.1 s | 0 / 0 | 0.39 m |
| seed 3 | off | pass 2/2, 186.4 s | 0 / 0 | 1.06 m |
| seed 1 + LiDAR | on | pass 2/2, 183.3 s | 0 / 0 | 1.40 m |
| seed 1 + LiDAR | off | pass 2/2, 184.9 s | 0 / 0 | 0.91 m |

**All four failures are CitySample traffic, identical on both sides.** The chase videos show it.
Seed 1: a car drives into the aircraft at the spawn point (a grey SUV with lockstep on, a police
car with it off), and PX4 logs accelerometer bias, the SIM-59 signature. Seed 2: the aircraft
lands in a traffic lane with cars squeezing past, and the landing never completes. The harness
scored them **FAIL**, but they are the environment, not the stack. That is a gap in VOID ≠ FAIL
scoring, filed as `SIM-62`.

**Timing, from the bags** (times from arming):

| run | reach 28 m, PX4 / wall | landed, PX4 / wall | PX4 s per wall s |
|---|---|---|---|
| seed 3, on | 19.76 / 13.41 s | 79.51 / 73.19 s | 1.086 |
| seed 3, off | 15.17 / 13.39 s | 74.98 / 73.20 s | 1.024 |
| seed 1 + LiDAR, on | 19.39 / 13.38 s | 79.26 / 73.23 s | 1.082 |
| seed 1 + LiDAR, off | 15.13 / 13.35 s | 75.07 / 73.28 s | 1.024 |

- **The mission is paced by the wall clock in every run**: 13.4 s to altitude and 73.2 s to
  landing, within 0.1 s, whatever the setting or the load.
- **Slow frames did not slow PX4's clock, with or without lockstep.** With the LiDAR at ~97 ms a
  frame, PX4 time still ran at or above real time (1.08 on, 1.02 off), and no flight logged a
  sensor timeout. AirSim's physics and sensors run on their own ~3 ms thread
  (`physics_loop_period_ = 3000000LL`, `SimModeWorldBase.h:76`; started by
  `physics_world_->startAsyncUpdator()`, `SimModeWorldBase.cpp:47`; for a multirotor the steppable
  clock steps by that same period, `SimModeWorldMultiRotor.cpp:61`), not on the render frame. So the hazard lockstep
  exists to absorb, sensors starved by a slow frame, **does not occur on this stack**.
- With lockstep on, PX4's clock runs ~8% **ahead** of the wall-clock controller (1.08 vs 1.02).
- **Pose split shows no lockstep effect.** Passing flights, on: 0.80, 0.66, 0.39, 1.40 m; off:
  0.38, 1.06, 0.91 m. The earlier "hint" was noise.

**Conclusion.** Across 8 A/B flights plus the 2 earlier ones, lockstep changed nothing measurable
in outcome, in-flight sensor health or pose split. It brings no repeatability, because the ROS 2
controller sets the pace. And it brings no protection from slow frames, because physics already
runs off the render thread. What it does add is a few resets at every bring-up, the unexplained
SIM-59 stall, a PX4 clock ~8% ahead of the controller, and the pause-switch hazard. **Keep
`LockStep: false`, now on evidence.** Revisit only together with running the ROS 2 graph on sim
time.

## Decision — lockstep on

The owner: *"I do want lock step to be on."* Taken: `LockStep: true` in `sim/ue5/settings.json`
and both examples, with a comment that says what to expect (bring-up resets are normal) and
what it does not deliver (repeatable runs). The "lockstep is off" statements in CLAUDE.md,
`.ai/`, the READMEs, `docs/conventions.md` and `docs/quickstart.md` now say it is on, and that
the ROS 2 controller is still wall-clocked. Evidence for the default: the A/B's four lockstep
flights plus the two earlier ones, all with the same settings file except this flag.

## Confirmation on the shipped settings — 20:48 UTC

The branch's own `sim/ue5/settings.json` (`"LockStep": true`, no `--settings`), CitySample gate
seed 3, SITL, chase recorded (`out/sim60/confirm-seed3/`). Owner-approved. **2/2, success,
190.0 s.** Lockstep enabled 3 times with 2 resets, all before arming; **0 resets and 0 PX4 poll
timeouts after arming.**

`--down`, called from inside the flight script, again exited 1, flagging that script as a
"detached bring-up / runner". Afterwards no containers or processes were left. That check cannot
tell its caller from a runaway runner, so every wrapper script will trip it. Worth fixing.

## Correction — seed 2 was not traffic (from SIM-62, 23:20 UTC)

The A/B section above says all four failures were CitySample traffic. **Seed 1's two were. Seed
2's were not.** With moving traffic switched off (SIM-62), seed 2 failed the same way a third
time. PX4's estimate ends 25 m below the take-off point, still descending, while the aircraft
sits on the road between parked cars. The earlier reading of its video ("cars squeezing past")
mistook passing traffic for the cause. The A/B's conclusion does not change: seed 2 failed on
both sides alike. Now `SIM-63`.
