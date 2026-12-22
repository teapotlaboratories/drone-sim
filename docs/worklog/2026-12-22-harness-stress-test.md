# Harness stress test

**2026-12-22.** Owner: *"can do stress test, just to make sure the test harness is good?"*, then
"10 seeds, one turn" and "Yes, add fault cases". SITL only; carbonite turns, torn down after each.
Report: `out/reports/2026-12-22-harness-stress-test.html`, shared as an artifact and as a file.

## What ran

1. **10-seed CitySample gate** through `run_gate.py` (`citysample-gate1`, moving and parked
   traffic off, lockstep on, chase on), 08:49–09:21 UTC.
2. **Fault cases**, 09:28–09:36 UTC: a forced abort 4 s into the waypoints on seed 3 (expected
   FAIL), and `run_scenario.py --no-restart` against a CitySample stack started *without* the
   scenario's `world_cvars` (expected refusal, no flight).

## Results

| run | verdict | |
|---|---|---|
| gate seeds 1–3, 5–10 | 9 × PASS | worst waypoint error 0.822–0.843 m, 0 collisions |
| gate seed 4 | VOID | bring-up failed: `no finite EKF origin` |
| fault 1, forced abort | did not run | the same bring-up failure, before take-off |
| fault 2, reused stack | refused, as designed | no arming; prints the exact `sim_up.sh` command |

The harness scored correctly. Seed 4 was VOID, not FAIL, and the gate said INCONCLUSIVE rather than
claiming 100%.

## Harness defects found, all fixed on branch `harness-stress-test`

1. **A report written outside the repo vanished.** `flight_report.sh` mounted only the repo and the
   archive drive, so `--out` elsewhere was written inside the throwaway container, with a success
   message. It now mounts the output directory, or stops if it does not exist.
2. **The report could not read a gate record.** New `--gate GATE_JSON`: one section per seed with
   the gate's own verdict and measured collisions, evidence from the paths the gate recorded,
   repo-relative ones included. Gate records and run directories can share one report.
3. **A gate's evidence was overwritten by the next flight of the same seed.** Re-reporting a
   September gate found all six of its files replaced (the new `--gate` mode refuses them).
   `run_gate.py` now copies each seed's bag, chase video and PX4/Unreal logs into
   `<outdir>/evidence/` and records those paths (`keep_evidence`). This run's evidence was copied by
   hand before the fault run could overwrite seed 3.
4. **A seed whose bring-up failed kept no logs**, so seed 4 could not be diagnosed.
   `keep_evidence` keeps the container logs for a seed that never flew, too.
5. **The teardown check was wrong both ways (`SIM-64`).** Reproduced: it flagged the agent's own
   tool shell, whose `bash -c` string mentions `sim_up.sh`, because `carb` runs the job outside that
   shell's process tree. And it had never seen a running Python runner: `/proc/<pid>/exe` is
   `python3.12`, which its filter did not accept. It now matches the script a process runs, not a
   mention; it is a function (`find_runners`) tested against five real processes; and it names
   what it matched. Proven to fail with the old filter.
6. **Refusals printed as tracebacks.** A reused-stack refusal and a failed bring-up now exit with a
   one-line message.

## A real stack defect: lockstep can freeze for good (`SIM-67`)

The failed fault case kept its logs. PX4 started healthy ("Ready for takeoff!" at +4 s), then from
+12 s logged `poll timeout` 150 times. AirSim logged "Enabling lockstep mode" once and never a
reset, so its own 1 s recovery never ran. PX4's DDS client never created a topic, hence the
misleading "no EKF origin". The cause is in `ScheduledExecutor.hpp:54-70`: `pauseForTime()`
(physics thread) and `pause(false)` (PX4's reply, MAVLink thread) write the same fields with no
lock. If the reply lands between `pauseForTime`'s first and last store, the executor ends up paused
with no timer armed, and nothing ever unpauses it. It struck 2 of this test's 12 bring-ups, and
probably SIM-59's original stall.

## Open

- `SIM-67`: patch the race (a small mutex in the header), or set `LockStep: false` until patched.
  The owner's decision.
- The forced-abort fault case still needs a run.
- `SIM-66`, `SIM-65` and the physics fault behind SIM-63 stand.
