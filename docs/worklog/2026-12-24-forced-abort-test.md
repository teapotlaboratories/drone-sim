# Forced-abort fault case: a flight stopped half-way is scored FAIL (harness)

**2026-12-24.** The last open case of the harness stress test
(`2026-12-22-harness-stress-test.md`): it could not run then, because its bring-up froze (`SIM-67`).
Owner-approved, one flight. **SITL only**, CitySample, seed 3, shipped settings (lockstep on), chase
camera on. One carbonite turn, torn down after the flight.
Report: `out/reports/2026-12-24-forced-abort-test.html`, shared as an artifact and as a file.

## Result

**The harness did what it should.** The run record says `outcome: failure`, 0/2 waypoints, and
`failure_reason` is the test's own text, word for word: `fault test: abort forced about 2 s into
the waypoints`. The report shows it as FAIL, which is the wanted verdict here: a flight stopped
half-way is a failure of that flight, not a VOID.

| time (UTC) | after arming | event | source |
|---|---|---|---|
| 00:49:08.8 | 0 s | armed | `px4.log` |
| 00:49:10.6 | +1.9 s | take-off detected | `px4.log` |
| 00:49:29 | about +20 s | abort file written, mission in `STATE_WAYPOINTS` | the test's watcher (1 s resolution) |
| 00:49:30.9 | +22.1 s | `Failsafe activated` | `px4.log` |
| 00:49:37 | about +28 s | runner had returned (exit 1); teardown starts | the test script |

- Bring-up was normal: 6 `poll timeout`s and 4 lockstep resets before arming, none after. No freeze.
- `max_pose_split_m` 0.297, so the split watcher did not fire and the reason is the injected one.
- Teardown: `sim_up.sh --down` exit 0, every check clear.

## How the abort was injected

`run_scenario.py` gives the controller an `abort_file` (`out/<tag>-abort.json`), which
`offboard_control` polls on every tick; it is the route the pose-split watcher uses. The test polled
`/mission/status` once a second, and when it saw `STATE_WAYPOINTS` it waited 2 s and wrote
`{"reason": "…"}` to that file, through a `.tmp` name and a rename so a half-written file is never read.

To repeat it:

```
DRONE_SIM_WORLDS=$PWD/assets SIM_CHASE_VIDEO=1 python3 scripts/run_scenario.py scenarios/citysample-gate1.yaml --seed 3
# in a second terminal, once the aircraft is flying to its waypoints:
echo '{"reason": "manual abort"}' > out/citysample-gate1-seed3-abort.json.tmp && mv out/citysample-gate1-seed3-abort.json.tmp out/citysample-gate1-seed3-abort.json
./scripts/sim_up.sh --down
```

## Observed, not changed

**An abort does not land the aircraft.** The controller goes to `STATE_FAILED` and stops; PX4
logged `Failsafe activated` about 2 s later, and the stack was torn down some 7 s after that with the
aircraft still at 29.9 m (PX4's estimate; the height trace in the report ends in the air). Harmless in
SITL, where the teardown ends the flight. Whether an abort should land first is the owner's call.

## Not verified

- The same abort inside a multi-seed `run_gate.py` gate.
- An abort in other states (take-off, landing).
- Collisions: only the gate's witness records them.

## Open

- Report `SIM-67` and `SIM-68` upstream: drafts written, waiting for the owner.

Evidence: `out/stress-20261222/faults/abort-seed3-rerun/` (run record, bag, `chase.mp4`, `px4.log`,
`unreal.log`, `down.log`, `notes.json`).
