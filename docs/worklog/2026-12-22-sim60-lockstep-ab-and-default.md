# Lockstep: the repeat, the A/B and the default — SIM-60, continued

**2026-12-22**, recording work flown on 2026-12-21 (times UTC). It continues
[`2026-12-21-sim60-lockstep.md`](2026-12-21-sim60-lockstep.md), which ends with the first gate flight
with lockstep on. That worklog was already on `main` and is frozen. These sections were first
appended to it and moved here in the PR 71 review.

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
