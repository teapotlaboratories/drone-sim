# Seed 2 lands against a parked truck — SIM-63

**2026-12-22.** No flight: everything here comes from the SIM-62 seed 2 bag and chase video
(`out/sim62/seed2/`).

## What is wrong: the physics, not PX4

`/airsim_node/PX4/odom_local` is AirSim's own ground-truth kinematics. Binned at 10 s on the bag
clock, against PX4's `vehicle_local_position` (heights relative to the first sample):

| t (s) | PX4 height | AirSim ground truth | GPS altitude | IMU \|a\| |
|---|---|---|---|---|
| 70 | +4.69 | +4.70 | +4.69 | 9.87 |
| 80 | −1.47 | −1.41 | +0.48 | 9.42 |
| 100 | −3.11 | −3.11 | +0.40 | 9.07 |
| 150 | −7.31 | −7.31 | +0.35 | 9.12 |
| 200 | −17.47 | −17.51 | +0.27 | 9.38 |
| 230 | −24.28 | −24.28 | +0.18 | 9.52 |

PX4 and AirSim's ground truth agree to a few centimetres all the way down, descending at
1.80 m/s. **PX4's estimate is not drifting. It is correctly following a physics simulation in
which the aircraft sinks through the road.** Seed 1, the healthy reference, ends at −0.05 m on
both. Two side observations, not needed for the diagnosis: the simulated GPS altitude stays near
+0.4 m and does not follow ground truth down; and the IMU reads 9.0–9.5 m/s² through a
constant-speed descent, short of the 9.81 a steady body would show.

## What it is touching

AirSim prints each contact on screen. Cropped from the chase video at 120 s and 225 s:

```
Collision Count:496    Collision#903 with BP_vehTruck_vehicle04_Sandbox_C_0 - ObjID 0
Collision Count:1724   Collision#3154 with BP_vehTruck_vehicle04_Sandbox_C_0 - ObjID 0
```

A parked vehicle, contacted continuously for the whole landing. The rendered aircraft stops
against it. The integrator does not take a vehicle's side as ground and keeps descending: the
SIM-27 actor/integrator split, with a parked truck where SIM-27 had `FastGeoSurrogateActor`.

## It was never new

Every CitySample gate since 2026-09-01 failed seed 2 the same way: sim44-verify, sim45-baseline,
sim45-gate and review-gate, all `timeout in state land`. SIM-45's ticket already says *"the
parked car the handoff names"*, at +1.73 m/s (+1.80 now). SIM-44 left the cure open: its site
survey for the take-off corridor looked up for clear sky, never down at what the seed's spawn
jitter can land on. Filing SIM-63 as a fresh fault, and the first reading of its trace as an
"estimate drift", were both mine to have caught with a grep of the backlog.

It predates Cosys-AirSim 4.0.0 (the physics engine differs by one line between 3.4.1 and
4.0.0), lockstep, and traffic-off.

## Ways out

1. **Parked vehicles off for flight scenarios**, the same mechanism as SIM-62:
   `MassTraffic.NumParkedVehiclesScale: 0`. Cheap, but it only works if this truck is a Mass
   parked vehicle, not one placed in the level. One seed 2 flight would tell.
2. **SIM-44's downward survey**: move the base spawn so no seed's jitter reaches a vehicle. More
   principled, since the landing site is then clear by construction.
3. Make the integrator accept a vehicle contact as ground: a change to upstream physics, which
   SIM-27's history argues against.
