# Parked vehicles off: CitySample gate seeds 1–3 green — SIM-63

**2026-12-22.** Follows `2026-12-22-sim63-seed2-lands-against-a-parked-truck.md`, which found the
cause: seed 2 lands against a parked truck that AirSim's physics will not take as ground. Owner:
"yes" to testing parked vehicles off, then "yes" to making it the default and verifying.

## The test: one flight, seed 2 — 02:19 UTC

A scratch copy of `citysample-gate1.yaml` with `MassTraffic.NumParkedVehiclesScale: 0` added to
`world_cvars` (the committed scenarios untouched); SITL, lockstep on, chase recorded. **2/2,
191.6 s**: seed 2's first pass in a CitySample gate since 2026-09-01. PX4's height returns to take-off
level and stops (−0.20 m); the last chase frames show an empty road where the truck stood. So the
truck was a Mass parked vehicle, which the same console variable mechanism as SIM-62 removes.
Report: `out/reports/2026-12-22-sim63-seed2-parked-off.html` (shared as an artifact).

## The change

- `scenarios/citysample-{gate1,probe,updown-30m,sensors}.yaml`: `world_cvars` gains
  `MassTraffic.NumParkedVehiclesScale: 0`; the comment block explains both settings, the evidence,
  and the cost.
- `tests/test_world_cvars.py`: every CitySample scenario must set both.
- `scenarios/README.md`, and `CLAUDE.md`'s operator command, which now passes both `--cvar`s.

**Rollback:** remove the `MassTraffic.NumParkedVehiclesScale` line from the four scenarios and the
assertion from the test; nothing else depends on it.

## Verification — seeds 1–3 on the committed scenario, 02:30–02:40 UTC

Owner-approved, SITL, lockstep on, chase recorded, torn down after each flight
(`out/sim63/verify-seed{1,2,3}/`).

| seed | before | now |
|---|---|---|
| 1 | fail: moving car at the spawn point (fixed by SIM-62) | **2/2**, 188.4 s |
| 2 | fail: landing against a parked truck, every gate since 2026-09-01 | **2/2**, 184.7 s |
| 3 | pass | **2/2**, 183.5 s |

**The first fully green CitySample gate since 2026-09-01.** Report
`out/reports/2026-12-22-sim63-empty-streets-gate.html`, shared as an artifact and as a file.

Each `--down` exited 1, flagging the calling script (the same PID all three times) as a "detached
bring-up / runner"; every other check was clean and `docker ps -a` was empty. Filed as `SIM-64`.

## Cost, and what stays open

- CitySample's streets are empty during scenario flights. Flying it by hand with `sim_up.sh` keeps
  both kinds of car. A vision task that needs cars in the scene would set its own `world_cvars`.
- The physics still sinks through anything it does not take as ground (SIM-27's family). This
  change removes the obstacle; it does not make the integrator handle a vehicle contact.
- `SIM-65`: the simulated GPS altitude did not follow ground truth while the physics sank.
