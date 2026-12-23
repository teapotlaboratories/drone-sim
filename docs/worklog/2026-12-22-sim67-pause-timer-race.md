# Lockstep back on: two AirSim bugs that froze bring-up (SIM-67, SIM-68)

**2026-12-22.** Follows the harness stress test. Owner: *"I do want lock step to be on"*, then
*"lets do your pick"*: lockstep off for now, patch the race, and turn it back on once repeated
bring-ups are clean. SITL only: bring-ups, then **one
flight, 2026-12-23**. carbonite turns, torn down after every run.
Report: `out/reports/2026-12-22-lockstep-freeze-fix.html`, shared as an artifact and as a file.

## Result

| batch | plugin | came up | froze |
|---|---|---|---|
| 1 | `0012` | 14 of 15 | bring-up 2, a different bug (SIM-68) |
| 2 | `0012` + `0013` | 30 of 30 | none |
| 3 | same, stricter check | 10 of 10 | none |

All 55 teardowns were clean. `LockStep: true` is the shipped setting again.

## SIM-67: the pause timer

AirSim's `ScheduledExecutor` keeps "paused" and "when the pause started" as two separate fields,
written by the physics thread and by the thread that receives PX4's reply. An unlucky overlap leaves it
paused with no timer, and nothing resumes it. `0012-pause-timer-race.patch` puts the pause state under
one small mutex. `scripts/lockstep_race_probe.cpp`: upstream froze in 4 of 4 runs, within 1,000 steps
each; the shipped patched file ran 3 × 20 s (922,299 steps) without freezing.

## SIM-68: the lost first heartbeat, found by batch 1

Bring-up 2 looked like SIM-67 from outside, but the logs differ:

| | SIM-67 | SIM-68 |
|---|---|---|
| PX4's first timeout | after about 12 healthy seconds | on the first sensor read |
| AirSim logs "received first heartbeat" | yes | **never** |
| AirSim logs "Enabling lockstep mode" | once | never |
| needs lockstep | yes | no |

AirSim sends no sensor data until it has seen a heartbeat, and PX4 sends exactly one, on connecting.
AirSim started its reader (`acceptTcp`) *before* it registered the handler (`subscribe`), so a
heartbeat in that gap was dropped. `0013-listen-before-accept.patch` swaps the order.

`scripts/first_heartbeat_probe.cpp` runs the real MavLinkCom library against a stand-in for PX4:
upstream's order lost **8 of 1,500** heartbeats; subscribing first lost **0 of 7,500**.

## How strong is this

- **SIM-68: the probe is the proof, not the soak.** If 1 in 15 is the true rate, 40 clean bring-ups
  happen by luck about 6% of the time.
- **SIM-67:** none of the 54 bring-ups that reached lockstep froze. At the stress test's proven rate
  of 1 in 12, luck gives that about 1% of the time.
- **Correction.** The stress test's worklog and SIM-67 put both of its failed bring-ups down to SIM-67.
  Only the fault case has logs that prove it. Gate seed 4 kept none and could have been either bug.
- **Flown once** with the rebuilt plugin, see below. That shows it can fly, not how often it succeeds.

## Verification flight, 2026-12-23

One CitySample flight, owner-approved, seed 3, shipped settings (lockstep on), chase camera on:
**PASS**. 2/2 waypoints, 0.762 m and 0.846 m off against a 1 m accept radius, landed and disarmed,
185.7 s wall time with bring-up. 7 `poll timeout`s and 4 lockstep resets before arming, **none after**.
Not measured: collisions (only `run_gate.py` records them).
Report: `out/reports/2026-12-23-lockstep-fix-flight.html`. To repeat it:

```
DRONE_SIM_WORLDS=$PWD/assets SIM_CHASE_VIDEO=1 python3 scripts/run_scenario.py scenarios/citysample-gate1.yaml --seed 3
./scripts/sim_up.sh --down
```

## Review of PR 74: was PX4 even running?

Batches 1 and 2 scored OK on "no recent `poll timeout`", which a dead PX4 also satisfies. Now OK needs
a fresh PX4 message over ROS 2 after the hold. **Batch 3** ran that check, then two faults were
injected 5 s into the hold:

| fault | wanted | got |
|---|---|---|
| `docker kill sim-px4` | FAILED | FAILED (the old check would have said OK) |
| `docker pause sim-unreal` | FROZEN | FROZEN |

**The older 44 OK results stand, on weaker evidence.** After the kill AirSim logged `Error sending
message on connection 'hil'`; none of the 55 batch runs has that line. It rules out a PX4 that died,
not one that hung.

My first argument for them was wrong: that AirSim logs "resetting lock step mode" when PX4 goes away.
The kill produced no such line.

Also from the review:
- `sim_up.sh` refuses lockstep on a world whose plugin source predates `0012`. It checks the source,
  not the binary.
- In the report, a bring-up that fails in any way is a FAIL, not a VOID. A `--compare` log is scored by
  its content, and a log without timestamps is an error.
- `0012` does not cover the frame countdown (`continueForFrames`), and its text now says so.

## Left alone, both unproven

- `MavLinkConnectionImpl::publishPackets` can miss a wake-up: the reader posts only once
  `waiting_for_msg_` is set. The probe never caught it, and a fix means rebuilding `libMavLinkCom.a`.
- `sendHILSensor` sends the message *before* it starts the pause. A fast reply would cost a 1 s stall
  that recovers by itself. That may be the source of the 1–6 "resetting lock step mode" lines seen
  in every healthy bring-up.

## Mistakes on the way

- The first soak spawned at `z=-10` and its one bring-up failed ("vehicle never reached ground").
  Restarted at `z=0`; the bad batch is kept as `soak-wrong-spawn/`.
- The first `0012` diff rewrote the whole file, because the header is CRLF and my edit made it LF.
- It happened again during the review: editing `0012`'s prose turned its hunks into LF, and commit
  `59cce2a` held a patch that failed on all 7 hunks while tests and CI stayed green. Fixed in the next
  commit; `tests/test_patch_line_endings.py` now catches it.
- The first render of this report said "no tester note" for both batches: the notes file lacked its
  `runs` key and the generator ignored it silently. It now refuses an unknown key and warns about a
  note that matches no run.

## Added

- `scripts/bringup_soak.sh`: repeated bring-ups without a flight, with logs and a photo of each.
- `flight_report.sh --soak DIR` (repeatable) and `--compare LABEL=PX4_LOG`.

Evidence: `out/sim67-20261222/` (`batch-1-first-patch/`, `batch-2-both-patches/`,
`batch-3-stricter-check/`, `fault-px4-killed/`, `fault-unreal-paused/`,
`flight-seed3/`, build logs).

## Open

- Report both bugs upstream: the owner's call.
- The forced-abort fault case (seed 3) still needs a run: a flight, so ask first.
