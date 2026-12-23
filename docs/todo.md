# drone-sim — the backlog

> **Running the simulator?** See [`quickstart.md`](quickstart.md) ([HTML](quickstart.html)) —
> how to launch it, choose a world, select and tune sensors, the full list of sensor topics
> with types and measured rates, and how to command the drone. **The control interface is
> ROS 2 only.** Status as a single page: [`roadmap.html`](roadmap.html).

**This is the project's backlog, and there is one.** Every feature or non-trivial change
exists here as a documented TODO *before* it is built, and is marked done when it lands
(`.ai/AGENTS.md:154`). One cross-cutting area keeps its own file — Docker reproducibility, in
[`docker/todo.md`](docker/todo.md). The retired Gazebo and Isaac Sim backlogs, and the
research plan that framed them, are preserved under [`history/`](history/) rather than
deleted — the measurements that retired them are the reason not to repeat them.

**Status legend:** `todo` · `in progress` · `done` · `blocked`

---

## What this repo is

**A photoreal drone simulator: Unreal Engine 5.8 + Cosys-AirSim + PX4 SITL + ROS 2 Jazzy.**
Bring your own Unreal world, place the vehicle in it, choose your sensors, and fly it over
ROS 2 — the same graph you would fly on real hardware.

Goals, in order:

1. **A photoreal simulator that flies, on your world.** Not a curated demo scene: the
   deliverable is the *mechanism* that takes a `.uproject` this project has never seen,
   injects the AirSim plugin into it with no compile, no editor and no GUI, places the
   vehicle deliberately, and flies it. `SIM-11`, `SIM-13`, `SIM-14`.
2. **The whole setup reproducible as Docker from this repo alone.** *(added 2026-07-29)* A
   fresh machine must reach a working stack from the repo — no undocumented manual steps, no
   "it works on carbonite". Pin the versions actually built and smoke-tested, and record
   deviations from the reference docs; a Dockerfile written from the docs rather than from
   evidence reproduces a *broken* stack. Backlog: [`docker/todo.md`](docker/todo.md).

   **One documented exception, forced by upstream licensing** *(amended 2026-07-31)*. The
   engine base image `ghcr.io/epicgames/unreal-engine` is **credential-gated**: anonymous
   pulls are HTTP 403 (`DENIED: invalid token`), and building needs EpicGames GitHub org
   membership plus a PAT with `read:packages`. A clone plus a Dockerfile is therefore **not
   sufficient**, and no amount of pinning changes that. The goal is restated rather than
   quietly failed: **from the repo alone, plus one documented credential step** — documented
   in `docker/README.md`, failing with a readable message rather than a registry 403, and
   named up front rather than discovered halfway through a 24 GB pull. See
   [`docker/todo.md`](docker/todo.md) `D-04`.
3. **Reuse and integrate upstream, don't reinvent.** PX4, Cosys-AirSim, Isaac ROS and
   EGO-Planner are pinned and wrapped. The glue — the ROS 2 graph, the bring-up, the
   scenario and eval harness — is the original work.
4. **Sim-to-real parity: one ROS 2 graph, swap only the transport.** The controller that
   flies here is byte-identical to the one that would fly the real Pixhawk 6C; the only
   difference is what sits on the far end of uXRCE-DDS. That is demonstrated rather than
   argued — see `SIM-09`.

**What people build *on* the simulator** — vision-based navigation, VLM agents, planners,
perception research, benchmark reproduction — are applications. They are named here only as
examples of what the simulator is *for*. They are not the repo's purpose, and the repo does
not carry their code.

---

## Status — 2026-08-04

**The simulator flies, its sensors are verified by value, and its imagery is
photorealistic.** Those are three separate measurements, so they are stated separately:

| | |
|---|---|
| **It flies** | The unmodified ROS 2 `offboard_control` node reaches **4/4 waypoints** — errors 0.78 / 0.79 / 0.78 / 0.78 m — then lands and disarms. Reproduced three times, once from a cold start. **The controller was never patched**; only the transport was swapped (`SIM-09`). |
| **The sensors are real** | RGB, depth, GPU-LiDAR, IMU, GPS, magnetometer and odometry all publish and pass **value-based** checks: IMU reads 9.807 m/s² at rest, depth carries bounded returns, LiDAR points are not all at the origin, RGB is not a blank frame (`SIM-04`, `scripts/verify_sensors.py`). |
| **The imagery is photoreal** | `simGetImages` matches Unreal's own render of the **same camera actor at the same transform** to **1.15 of 255**, across six scenes from close-up to 70 m — on a **stock** plugin binary, via three `settings.json` keys (`SIM-11`). |
| **It runs on someone else's world** | A real Fab project declaring `EngineAssociation: "4.24"` — a UE4 project from 2019 — loaded in UE5.8 headless with no conversion: 856 scene objects, AirSim serving, the vehicle placed by coordinate (`SIM-11`, `SIM-13`). |

**The current work is dynamic actors in the user's world — the remaining half of `SIM-11`.**
The world is photorealistic and the drone can be placed in it deliberately; what it lacks is
people, vehicles and moving obstacles — anything to navigate *around*.

The path is settled and needs **no project C++ and no plugin change**: the RPC surface
(`simListAssets`, `simSpawnObject`, `simSetObjectPose`, `simSetObjectScale`,
`simDestroyObject`, plus `simAddDetectionFilterMeshName` for ground-truth labels) works in any
project, which keeps the drop-in property that makes bring-your-own-world work at all.
`simGetObjectPose` was exercised against City Park on 2026-08-03, so that surface is known
live in this build.

**One design decision to make deliberately:** the vendored `-startSeed`/`-spawnAI`
determinism lives on the **C++ side**, which means adding a `Source/` module to the user's
project — breaking bring-your-own-world for exactly the feature the eval gate needs. **Seed
it in our own scenario harness instead** (seeded RNG → `simSpawnObject` poses → record the
seed): reproducible in *any* world, no vendor change, and squarely the "the glue is the
original work" split this project is built on.

**First step, deliberately small:** spawn a few actors into City Park over RPC, confirm they
appear in **both** RGB and GPU-LiDAR, and re-measure sensor rates with actors present — RGB
already sits at 17.1 Hz against a 20 Hz cap.

### `SIM-07` — the flight gate, RUN and MET: 10/10 over independent seeded cold starts

**Status:** `done` — **2026-08-07.** First full gate run in the project's history.

```
success rate : 10/10  (100%)   zero VOID
wall clock   : 1944s
waypoint error: 0.775 - 0.805 m against a 1.0 m accept radius
per-seed time : 193 - 195 s
PASS -- flight gate criterion met
```

**The simulator has an acceptance criterion of its own for the first time.** Ten independent
cold starts, spawn pose applied per seed, each leaving a bag, a video and a collision record.

### It took two defects to get here, and neither was visible before

**1. The gate could never complete a single seed.** Jittered spawns are frequently negative in
X, and `sim_up.sh` relayed the value to `apply_spawn.py` as two arguments:

```
apply_spawn.py: error: argument --spawn: expected one argument
[sim] FATAL: spawn rejected; not starting
```

argparse read `-3.656,3.474,0,94.956` as a flag. Fixed by relaying `--spawn=VALUE`.

**This is why the entry sat "wired but never run" for so long.** `--reuse` always spawns at
`0,0,0` -- no minus sign -- so every test anyone ever ran took the one path where the bug
cannot fire. The bug lived exactly in the code path nobody exercised.

**2. The scenario's own premise was false.** `square-10m` says "an empty world, no obstacles by
design", and at 10 m altitude in Blocks that was not true. The mission is a square RELATIVE TO
THE SPAWN, so jitter walks it across the map. Measured, first real run:

```
10 m   9/10   seed 2 FAIL -- 2 collisions (TemplateCube_Rounded_101, _102), worst 0.820 m
20 m  10/10   seed 2 PASS -- 0 collisions,                                  worst 0.799 m
```

**Seed 2 is the argument for `SIM-22` in one line.** At 10 m it scored **0.820 m** -- inside
tolerance, and indistinguishable from every passing run on waypoint error alone. It failed only
because the collision witness saw the impacts. Without that witness this gate reports 100%
either way, and one of those two 100%s is a lie.

Altitude raised to 20 m, which is what the park tour flies a wider circuit at with zero
collisions.

### What a gate run now produces, per seed

```
out/<scenario>-gate.json                  the report: pass/reason/collisions/errors + SR
out/<scenario>-seed<N>/                   MCAP bag
out/<scenario>-seed<N>.json               raw controller result
out/<scenario>-seed<N>.mp4                video, ~37 MB
out/<scenario>-seed<N>-collisions.json    impact points, objects, durations
```

Video is on by default (`SIM_NO_VIDEO=1` opts out) and records over the AirSim **RPC**, not ROS 2
topics -- `airsim_node` is not running during a gate run, so subscribing to camera topics would
have recorded nothing at all, silently.

Collision detail is persisted per seed because the count alone is not actionable: the first
question after "it hit something" is "how high was the something", and only the impact points
answer it.

### Unchanged limitations, stated so the number is not over-read

**A seed still controls the SPAWN POSE ONLY.** No wind, no mass variation -- that needs
`simSetWind`, still unwired (`SIM-08`). **Do not describe this as covering varied conditions.**
It is the same mission from ten different starting points.

**It proves the controller and the harness, not perception.** `airsim_node` does not run; there
are no camera or LiDAR topics in the loop, and the controller flies fixed waypoints blind. Give
it a waypoint inside a building and it will fly at the building -- which is exactly what seed 2
did at 10 m.

### Three facts worth carrying into any session on this stack

- **Lockstep is confirmed dead code** in Cosys-AirSim -- `initialize()` sets the flag and
  `openAllConnections()` clears it twice. `"LockStep": true` is silently ineffective and
  **every timing number here is free-running**. Never quote an RTF from this simulator as
  deterministic.
- **A stale PX4 EKF origin makes the vehicle report tens of metres of altitude while
  grounded**, and it looks exactly like a control bug. `sim_up.sh` verifies and repairs it;
  `run_gate.py` **VOIDs** such runs rather than failing them. Zero VOID in this run.
- **Frames are NWU, not ENU**, despite upstream's docs saying otherwise. The conversion lives
  in `control/frames.py` and, unlike `enu_to_ned`, the NWU pair is **not** an involution.

### Follow-up

The intermittent leg timeout seen in `SIM-22`'s park-tour runs did **not** appear in the 10-seed
gate -- uniform 193-195 s, no timeouts.

**Updated 2026-08-07: it is NOT park-tour-specific.** A later single-seed gate run failed with
`timeout in state waypoints` at 89 s, worst error 0.323 m, with **zero collisions**; the
immediate re-run passed at 109 s. So the same failure reaches the square mission too, and the
"specific to the longer circuit" half of the earlier guess is dead.

What is known: it is not a collision, not a VOID, and not spawn-dependent (it has appeared on
`--reuse`, which always spawns at 0,0,0). Frequency is somewhere under 1-in-10 -- ten seeds
passed uniformly, then a single-seed run failed. Still open, and it is the one thing standing
between this gate and a success rate anyone should quote without a caveat.

`scripts/run_gate.py` is the simulator's gate: `scripts/run_scenario.py` drives
`scripts/sim_up.sh`, and the gate keeps its scoring semantics unchanged — **VOID is distinct
from FAIL**, a void run is excluded from the success rate *and* separately blocks the
criterion (excluding without blocking would let a gate where 9 of 10 runs were void report
100%). What does not exist yet is a full seeded run against this stack. **Until it does, the
simulator has no acceptance criterion of its own.**

**One honest limitation of the gate as it stands: a seed controls the SPAWN POSE ONLY.** The
retired Gazebo harness seeded wind and vehicle mass through a generated world overlay, and
there is no equivalent here — it would need Cosys-AirSim's wind API (`simSetWind`), which is
not wired in; the RPC surface is recorded under `SIM-08`. **Do not describe a gate run as
covering varied conditions.**

### Three facts worth carrying into any session on this stack

- **Lockstep is confirmed dead code** in Cosys-AirSim — `initialize()` sets the flag and
  `openAllConnections()` clears it twice. So `"LockStep": true` is silently ineffective and
  **every timing number here is free-running**. Never quote an RTF from this simulator as
  deterministic.
- **A stale PX4 EKF origin makes the vehicle report tens of metres of altitude while
  grounded**, and it looks exactly like a control bug. Bring the stack up with
  `scripts/sim_up.sh`, which verifies and repairs it; `run_gate.py` **VOIDs** such runs rather
  than failing them.
- **Frames are NWU, not ENU**, despite upstream's docs saying otherwise. The conversion lives
  in `control/frames.py` — the single conversion point [`conventions.md`](conventions.md) §3
  mandates — and, unlike `enu_to_ned`, the NWU pair is **not** an involution.

---

## Settled decisions, and the evidence behind them

### UE5.8 and tag `5.8-v3.4.1`, not UE5.5

The design doc [`history/reference/04_ue5_stack_architecture.md`](history/reference/04_ue5_stack_architecture.md)
targets UE5.5, because UE5.5 was upstream's target when it was written. Research on
2026-07-31 turned up a conflict it could not have known about.

**UE5.5 and ROS 2 Jazzy cannot be had from one upstream tag.** The last UE5.5 release is
`5.5-v3.3` (2025-04-16, SHA `e029c244…`). It predates the Jazzy fix, and upstream's v3.4
CHANGELOG says the 5.5 branch "will no longer be receive updates or be actively maintained".
The Jazzy fix — commit `83d1b81c`, rewriting `cv_bridge`/`tf2_geometry_msgs` includes from
`.h` to `.hpp` — landed in v3.4, which targets **UE5.8**.

**Measured on this machine rather than inferred:**

```
$ ls /opt/ros/jazzy/include/cv_bridge/cv_bridge/
cv_bridge.hpp  cv_bridge_export.h  cv_mat_sensor_msgs_image_type_adapter.hpp
rgb_colors.hpp  visibility_control.h
```

`ros-jazzy-cv-bridge 4.1.0-1noble.20260615.144656` ships **no `cv_bridge.h` shim at all**,
and `tf2_geometry_msgs` likewise ships only `.hpp`. So `5.5-v3.3` was not merely
unsupported-on-paper — **it was measurably unbuildable here.**

Two further marks against UE5.5, both open upstream issues:
`Cosys-Lab/Cosys-AirSim#135` reports segmentation and annotation rendering **all black** on
exactly UE5.5 + Ubuntu 24.04 + clang-18 — and segmentation ground truth is load-bearing for
label generation. `Cosys-Lab/Cosys-AirSim#129` reports PX4 SITL lockstep desync against
`5.5-v3.3` with PX4 v1.16.0, the exact PX4 line this project runs.

**And the fallback inverted the same day.** Cesium for Unreal **v2.28.0** added UE5.8
(`CHANGES.md`: *"Added support for Unreal Engine 5.8."*, PR `CesiumGS/cesium-unreal#1856`),
while **v2.29.0 removes UE5.5** (*"Unreal Engine 5.6 or later is now required"*). Falling
back to UE5.5 would now mean an end-of-line Cosys-AirSim branch **plus** a header patch owned
forever **plus** a Cesium frozen permanently at v2.28.0. **UE5.5 is no longer a safe fallback
and must not be described as one.**

### ROS 2 Jazzy, not Humble

`04` recommends Humble. **That recommendation is overridden, and the evidence inverted it
rather than merely outvoting it.** Upstream now documents Jazzy on Ubuntu 24.04
(`docs/ros2.md`: *"The following was tested with ROS2 Jazzy"*, changed 2026-07-10;
`install_linux.md`: *"The current recommended and tested environment is **Ubuntu 24.04
LTS**"*). Humble is now the **riskier** choice: current upstream includes
`<cv_bridge/cv_bridge.hpp>`, and Humble's `vision_opencv` ships only `cv_bridge.h`, so `04`'s
Humble recommendation would fail to compile immediately. The decision was originally made on
the reasoning that `04`'s Humble was inherited from example docs rather than measured; the
evidence then showed it is simply out of date.

Jazzy is also where the GPU perception stack lives — cuVSLAM and nvblox are Jazzy packages
(`SIM-05`) — so a move to Humble would put perception on the wrong side of the split.

### What `04` says that no longer applies

`04` is kept in [`history/reference/`](history/reference/) as the survey that chose
Cosys-AirSim, and its simulator comparison still stands: Microsoft AirSim was archived
2023-12-15 and Colosseum 2026-07-11, which leaves Cosys-AirSim as the only actively
maintained option meeting every hard requirement. **What is superseded:** UE5.5, ROS 2
Humble, its weeks-based phase numbering, and everything it says about running a second,
Gazebo-based stack alongside this one. Those stacks are retired — see
[`history/`](history/).

**The 2026-07-31 framing also said, correctly at the time, that none of this had ever been
built**, and the plan rated it **High likelihood / Med impact** for build fragility
(`02_development_plan.md:252`). That is now historical: the stack builds, flies, and is
pinned. The fragility that remains is in the vendored C++, and every deviation from upstream
is recorded in [`vendor/cosys-airsim.md`](vendor/cosys-airsim.md).

---

## Task ID convention

Tasks are `SIM-NN` — `SIM-01`, `SIM-11`. **Never write them as `#N`.** A bare `#N` in a PR
body, issue, or commit message auto-links to an unrelated same-repo issue
(`.ai/AGENTS.md:243`). `SIM-11` cannot mis-link, which is why the scheme exists.

Cross-repo references are always fully qualified: `PX4/PX4-Autopilot#25089`, never
`PX4-Autopilot#25089` (which does not link at all) and never a bare `#25089`.

**The old `C-NN` IDs are the same numbers** — `C-11` is `SIM-11`; nothing was renumbered.
`D-*` IDs are the Docker reproducibility backlog in [`docker/todo.md`](docker/todo.md).
`P0-*` and `P1-*` IDs belong to the retired Gazebo and Isaac Sim work and live in
[`history/`](history/); an active doc citing one is citing an archive.

---

## Cross-cutting rules that shape every task

These are not tasks; they are constraints every task inherits.

- **Verify by running it, end to end.** A clean `colcon build` proves nothing about flight.
  Exercise the full ROS 2 graph against the simulator and record the evidence — MCAP bag,
  metric table, measured latency. If you cannot verify, say so and name the blocker
  (`.ai/AGENTS.md:305`).
- **A success rate over N seeded runs, never a single pass.** A flaky green is a fail until
  the real-time-factor floor holds.
- **Reuse upstream; don't reinvent.** PX4, Cosys-AirSim, Isaac ROS and EGO-Planner are pinned
  and wrapped. The original work is the glue and the experiment harness.
- **Version coupling is the architecture.** `px4_msgs` branch-matched to firmware, one ROS 2
  distro (Jazzy), and the engine tag pinned together with the Cosys-AirSim SHA. See
  [`../versions.lock`](../versions.lock). **The two-PX4-tree question is settled:** the
  simulator drives **v1.16.0** — the same line the real Pixhawk 6C is flashed from — so the
  project needs one tree, not two (`SIM-03`). The v1.14.3 pin belonged to Pegasus, which is
  retired with Isaac Sim.
- **Least-destructive vendor edits.** `vendor/` stays byte-identical to upstream; every
  deviation is a numbered patch under `patches/`, applied to a container-local copy by
  `scripts/build_airsim_wrapper.sh`, and written down in
  [`vendor/cosys-airsim.md`](vendor/cosys-airsim.md).
- **Never command the real aircraft without explicit per-run approval.** SITL is exempt and
  safe; say which you are doing. Approval never carries over (`.ai/AGENTS.md:120`).

---

## Open blockers

Tracked here because they cross task boundaries. Detail lives with the task.

| ID | Blocker | Blocks | Detail |
|---|---|---|---|
| `SIM-17b` | **NVENC cannot open an encode session** on driver 610.43.03 — `OpenEncodeSessionEx: unsupported device (2)`. CUDA works; the encoder specifically refuses. UE 5.8's only NVIDIA backend is NVENC, so Pixel Streaming would fall back to *software* VP8 — which reintroduces the readback it exists to avoid | `SIM-17` (1080p60 video). **Nothing that flies** | [`nvenc-driver-blocker.md`](nvenc-driver-blocker.md) |

**Everything that flies is unaffected**: perception imagery (640×480 → ROS 2 at ~17–20 Hz),
flight, control, sensors and MCAP recording all work. What is lost is presentation-quality
video above ~14 Hz.

**The calculus for fixing it changed with the pivot, and the change is worth stating rather
than quietly dropping.** The same driver also SIGSEGVs Isaac Sim 5.1 (validated driver:
580.65.06), so a host rebase to R580 would once have bought back **two** capabilities. Isaac
Sim is retired, so the rebase now buys exactly one: hardware video encoding. The measurement
is unchanged and still recorded in
[`history/isaac/driver-decision.md`](history/isaac/driver-decision.md); what changed is what
it is worth.

**Cruel detail worth knowing before deciding:** the driver *does* expose
`VK_KHR_video_encode_h264` — the hardware encoder is present and functional through Vulkan.
Neither UE 5.8 (no Vulkan-video-encode backend) nor our ffmpeg 6.1 (no `h264_vulkan`) can
reach it. The capability exists; the software cannot use it.

---

## Related documents

| Doc | What it is |
|---|---|
| [`quickstart.md`](quickstart.md) | How to run it — launch, world selection, sensors, topics, commanding |
| [`../versions.lock`](../versions.lock) | The pinned toolchain and the couplings CI must assert |
| [`roadmap.html`](roadmap.html) | Capabilities and status, as a single page |
| [`bench.md`](bench.md) | The machine and container being worked in |
| [`conventions.md`](conventions.md) | Frames, units and message contracts — ENU/FLU outside, NED inside, converted in one tested place |
| [`vendor/cosys-airsim.md`](vendor/cosys-airsim.md) | Every deviation from upstream Cosys-AirSim, and the evidence for each |
| [`docker/todo.md`](docker/todo.md) | The reproducible-as-Docker backlog |
| [`nvenc-driver-blocker.md`](nvenc-driver-blocker.md) | Why hardware video encoding is blocked on this host |
| [`history/reference/04_ue5_stack_architecture.md`](history/reference/04_ue5_stack_architecture.md) | The simulator survey that chose Cosys-AirSim — read with the overrides above |
| [`history/`](history/) | The retired Gazebo and Isaac Sim backlogs, and the research plan that framed them |
| [`worklog/`](worklog/) | Running record of each non-trivial investigation, written as it happens |

---

## Execution order — deliberately not ID order

IDs are stable references (`versions.lock` and the roadmap cite `SIM-01`, `SIM-02`,
`SIM-03`), so new tasks take new numbers rather than renumbering the old ones. Execution
order is a separate question, and it has changed twice.

| Order | Task | State |
|---|---|---|
| 1 | `SIM-06` ROS 2 wrapper on Jazzy | ✅ **done 2026-08-01** — builds in 1m21s, artifacts asserted |
| 2 | `SIM-01` harden the Cosys-AirSim / UE pin | ✅ **done 2026-07-31** — both gates cleared, tag and SHA in `versions.lock` |
| 3 | `SIM-02` UE5.8 base image and source build | ✅ **done 2026-08-01** — image pulled, digest matched the registry query, plugin compiles and links |
| 4 | `SIM-03` PX4 ↔ Cosys-AirSim and `/fmu/*` parity | ✅ **done 2026-08-01** — 51 `/fmu/` topics, identical to the Gazebo baseline's |
| 5 | `SIM-09` make it actually fly | ✅ **done 2026-08-01** — 4/4 waypoints; a stale PX4 EKF origin, not lockstep |
| 6 | `SIM-10` deterministic EKF-origin bring-up | 🟡 **built, verified once** — the "N cold starts in a row" run is outstanding |
| 7 | `SIM-04` sensors into the ROS 2 graph | ✅ **done 2026-08-02** — RGB, depth, LiDAR, IMU, GPS, mag, odom, verified by value |
| 8 | `SIM-13` operator-supplied spawn | ✅ **done 2026-08-03** — pose holds unheld, drift 0.000 m over 6 s |
| 9 | `SIM-15` the navigation command interface | ✅ **done 2026-08-03** — all five capabilities confirmed by movement |
| 10 | `SIM-16` an example mission, recorded | ✅ **done 2026-08-03** — waypoint and smooth-orbit modes, MCAP + video + ground track |
| 11 | **`SIM-11` the user's own world + dynamic actors** | 🟡 **in progress — the current work.** Photorealism ✅; **actors not started** |
| 12 | `SIM-07` the flight gate | ✅ **run and MET 2026-08-07 — 10/10, zero VOID.** Wants a real world and actors to be worth gating |
| 13 | `SIM-14` automatic spawn derivation | 📋 backlog — unblocked; `SIM-13` handed it a working ground probe |
| 14 | `SIM-12` capture aliasing | ⏸️ deferred — `ForceUpdate` fixed the Lumen part; the residual metric is untrustworthy |
| 15 | `SIM-05` Isaac ROS perception on this imagery | ⏸️ deprioritised 2026-08-02 — not abandoned; the imagery is ready whenever it resumes |
| 16 | `SIM-17` 1080p60 video via Pixel Streaming | 🚫 blocked on NVENC — see open blockers above |
| 17 | `SIM-08` Cesium georeferenced terrain | 📋 backlog — georeferencing is benchmark reproduction, not photorealism |

**The ordering lesson worth keeping.** `SIM-06` ran first because it was the cheapest test
that could invalidate the ROS 2 distro decision, and it needed no Unreal Engine, no GPU and
no simulator: the wrapper is an ordinary colcon package. Discovering a distro incompatibility
*after* a multi-hour engine build would have been the most expensive possible ordering of the
same two facts. It cost 1m21s instead of a 24 GB pull.

**Scene work moved forward on 2026-08-02.** The reason it had been last — *"scene work on an
unproven simulator"* — stopped holding once the simulator flew and its sensors were verified
by value.

---

## SIM-06 — Build the Cosys-AirSim ROS 2 wrapper against Jazzy

**Status:** ✅ **`done` (2026-08-01)** — **it builds.** Evidence:
[`worklog/2026-08-01-c06-wrapper-on-jazzy.md`](worklog/2026-08-01-c06-wrapper-on-jazzy.md)

```
colcon build --symlink-install   # ROS 2 Jazzy / Ubuntu 24.04 / g++ 13.3.0
Summary: 2 packages finished [1min 21s]     exit 0, 0 errors, warnings only
```

**The stay-on-Jazzy decision is now evidence rather than reasoning** — which was the entire
point of running this first, for 1m21s instead of after a 24 GB engine pull.

**Artifacts asserted, not assumed** (the `D-01` rule): `airsim_node` is 12 MB, `ldd` reports
**0 unresolved libraries**, it links `/opt/ros/jazzy`, and 24 `airsim_interfaces` types
register. No clang needed — `colcon` builds AirLib itself via `add_subdirectory`.

**Two findings that outlived the task:**

- **A CARLA UE4 instance on this host is bound to `0.0.0.0:41451`** — the exact AirSim RPC
  port. The node connected to *it*, negotiated a version handshake and failed. The log line
  before the failure said `Connected!`. **A port conflict is waiting for `SIM-03`**, and the
  failure mode looks like success. Recorded as coupling `airsim-rpc-port-conflict`.
- **The wrapper crashes rather than degrades** when an API call fails — the ROS context is
  torn down and a timer handle throws (`exit 250`). Worth knowing before `SIM-04` relies on it
  surviving a simulator hiccup.

**Still unproven:** it has never run against an actual Cosys-AirSim server. That needs
`SIM-02`.

**Original definition:** ~~`todo` · RUN THIS FIRST · Blocks: the distro decision, and therefore `SIM-02`~~

**What.** Check out Cosys-AirSim at **`5.8-v3.4.1`** (SHA `a552dd6cd517b8d5d26629ad88004356c3007326`)
and attempt `colcon build` of its ROS 2 wrapper package alone, on the existing Jazzy /
Ubuntu 24.04 container. No Unreal Engine, no GPU, no simulator — just the bridge package and
its dependencies. **~30 minutes, and it needs no 12 GB engine image.**

**Why this is a task and not an assumption.** Upstream's own CI never builds this. The only
workflow (`build-linux.yml`) runs `setup.sh`, `build.sh` and a `MavLinkTest --help` smoke
check — **`colcon` is never invoked and `ros2/` is never built, on any distro or tag.**
"Tested with ROS2 Jazzy" is a maintainer assertion with no automated signal behind it, and a
GitHub issue search for "jazzy" in the repo returns **zero** results. That is ambiguity, not
health: we are plausibly an early adopter of this path.

**Acceptance.** One of two recorded outcomes, both useful:

- **Builds** → record the dependency list and any patches needed, and set the wrapper's
  `builds_against: jazzy` in `versions.lock` with the evidence.
- **Does not build** → record the *specific* failure (missing package, API change, message
  incompatibility), not "it failed". The escape hatch is a small header patch carried as a
  patch file in this repo — **not** a distro flip, and **not** a Humble sidecar (the
  `ros2_distro_fallback` entry in `versions.lock` explains why that idea was withdrawn the
  same day it was written).

**Traps.**
- **Do not judge this by a green `colcon build` alone.** An `ament_cmake` build succeeding
  says nothing about whether the node runs — this project already learned that an
  `ament_python` build reports success while the package fails at import (`P1-01`).
- **Do not copy upstream's ROS 2 container tooling.** `docker/build_ros2.sh` hardcodes
  `ROS_DISTRO=humble` and `tools/Dockerfile-ROS2` is `FROM ros:foxy-ros-base` — both stale
  and both contradict upstream's own docs. Write our own Jazzy/24.04 image, which the
  reproducible-as-Docker goal wants anyway.
- **`docs/ros2.md` still says `source /opt/ros/iron/setup.bash`.** The Jazzy update touched
  one line; the rest of that page was not re-validated. Expect other stale build steps.
- **Do not patch the vendored tree to make it build** without recording it. Least-destructive
  vendor edits: push integration into the build layer and write the deviation down.
- **`tf2/LinearMath/*.h` shims are still used upstream** — deprecation warnings on Jazzy.
  `CMAKE_CXX_FLAGS` sets `-Wall -Wextra` but **not** `-Werror`, so they will not fail the
  build. Do not "fix" them by adding `-Werror`.

---

## SIM-01 — Harden the Cosys-AirSim / UE pin

**Status:** ✅ **`done`** — release chosen and both gates cleared 2026-07-31; the pin then
proved itself when `SIM-02` pulled the image and the digest matched byte for byte.
**Blocked:** every build in the stack, until it was answered.

**Chosen 2026-07-31:** tag **`5.8-v3.4.1`**, SHA **`a552dd6cd517b8d5d26629ad88004356c3007326`**,
targeting **UE5.8**. Reasoning and the measured evidence are above; the full record is in
`versions.lock`, under the Cosys-AirSim entry.

### Both gates cleared — 2026-07-31

**Gate 1 — Cesium for Unreal on UE5.8: PASSED.** Cesium for Unreal **v2.28.0** (2026-07-01,
current `releases/latest`) adds UE5.8. `CHANGES.md`: *"Added support for Unreal Engine 5.8."*
PR `CesiumGS/cesium-unreal#1856` merged 2026-06-26. The UE5.8 asset is a real 1.23 GB
download returning HTTP 200 — an artifact, not a roadmap promise.

**Gate 2 — the Epic image tag: EXISTS, and this one was re-confirmed by hand.**
`dev-slim-5.8.0`, digest `sha256:daac0262…4a0c46`, published 2026-06-17 — the day UE5.8
shipped. Found by an authenticated tag listing (85 tags, four carrying 5.8), then
**independently re-queried from this container**: the manifest resolves, 30 layers,
**24.0 GB compressed**, and the config blob reads back
`org.opencontainers.image.version 22.04`.

**Inspection costs ~17 KB and needs no `docker login`.** The `gh` CLI token exchanges for a
read-only ghcr bearer, so the pin can be checked without touching the 24 GB — worth wiring
into `SIM-02` as a preflight rather than discovering a 403 partway through a build.

**Sanity check that could have sunk the whole pin: UE5.8 is a released engine**, shipped
2026-06-17 as current stable, with hotfix 5.8.1 on 2026-07-28. The `5.8-v3.4.1` upstream tag
targets a production engine ~6 weeks old, not a preview.

> **The fallback has inverted — this reverses what this document said hours ago.** Cesium
> **v2.29.0 removes UE5.5 support** (*"Unreal Engine 5.6 or later is now required"*), and
> v2.28.0 is the terminal Cesium release for 5.5. Falling back to UE5.5 would now mean an
> end-of-line Cosys-AirSim branch **plus** a header patch we own forever **plus** a Cesium
> frozen permanently at v2.28.0. **UE5.5 is no longer a safe fallback and must not be
> described as one.** UE5.8 is the only forward-supported path.

**Held at `TODO-verify` deliberately, and then settled by `SIM-02`.** The tag was *observed*,
not *pulled* — and existing is not working. The re-confirmation was therefore left to the
pull itself:

```bash
docker login ghcr.io      # Epic-org account, PAT with read:packages
docker manifest inspect ghcr.io/epicgames/unreal-engine:dev-slim-5.8.0
```

**It reproduced.** `SIM-02` pulled the image on 2026-08-01 and the digest came back
`sha256:daac02628ea880513e18ccd1364b1cac949d40609b24c040d73872d8214a0c46` — byte-identical to
the one recorded from the registry query. The pin is now `LOCKED` in `versions.lock`.

**Pin the three-component tag, never `dev-slim-5.8`.** Both resolve to the same digest
today, but the two-component form is a moving alias — the registry shows `dev-slim-5.5` and
`dev-slim-5.5.4` sharing one digest, i.e. `-5.5` tracked four patch releases. It is the
pin-a-SHA-not-a-branch coupling in `versions.lock`, applied to an image. And do not write a
`5.8.1` tag on the
assumption it will appear: `dev-slim-5.8.1` is a 404, and Epic does not image every hotfix
(there is no `dev-5.7.1` at all).

**Pin a SHA, not a branch — and here that is not stylistic.** There is **no `5.5` branch in
the repo at all** (only a stale `5.5dev` last touched 2026-01-14), and `main` has already
migrated 5.5 → 5.6dev → 5.7pdev → 5.8. The exact branch-evaporation failure this rule exists
for has already happened upstream. `main` currently points at `a552dd6c` — **do not pin
`main`**, it will move to 5.9. Recorded as a `versions.lock` coupling, which this project
earned twice: eProsima deleted the Fast-DDS branch the XRCE agent's `v2.4.2` tag depended on,
and QGroundControl's `latest` channel had to be repinned to an exact release.

**Also verify before pinning: the Epic base image tag — and note the ground is softer than it
looked.** *(corrected 2026-07-31)* **Neither tag has ever been confirmed to exist.** What was
verified on 2026-07-28 is EpicGames **org membership** — the access hurdle — not the tag. The
string `dev-slim-5.5.4` traces to `02_development_plan.md:145`: it came from a reference doc,
never from a registry query or a pull, and no UE image has ever been pulled here.

That makes it a documentation artifact, not a precedent — so it cannot be used to infer the
5.8 naming pattern. **List the registry's tags.**

Checked and blocked 2026-07-31: `ghcr.io` denies anonymous reads for this repository
(HTTP 403, `DENIED: invalid token`), and no ghcr credentials are configured in the container.
Confirming the tag needs an authenticated `docker manifest inspect` as the Epic-org account.

**Acceptance.** `versions.lock` carries the SHA, the confirmed engine image tag, and the
Cesium answer — with the evidence each was chosen for.

**Fallback, with a caveat that has changed.** Colosseum (UE5.6) — but Colosseum was
**archived read-only on 2026-07-11** (`04`). It is a *frozen* fallback, not a maintained
one, and building on it is technical debt from day one. Prefer an older Cosys-AirSim release
over a dead fork.

---

## SIM-02 — UE5.8 base image and source build

**Status:** ✅ **`done` (2026-08-01)** — image pulled in 9m05s with the digest matching
`SIM-01`'s registry query exactly, and the Cosys-AirSim plugin **compiles and links** against
it (`./build.sh --ue-root` inside `drone-sim/unreal:ue5.8`, exit 0). Evidence:
[`worklog/2026-08-01-c02-ue58-engine-image.md`](worklog/2026-08-01-c02-ue58-engine-image.md).
**Measured on the way through:** 24.0 GB compressed / 30 layers expands to **57.4 GB on
disk**, 54 GB of which is the engine at `/home/ue4/UnrealEngine` — a 2.4× expansion the
compressed figure did not predict, and the `D-04` disk decision was made on the compressed
figure.

**What.** Build from `ghcr.io/epicgames/unreal-engine:dev-slim-5.8.0`, digest
`sha256:daac0262…4a0c46` — the tag `SIM-01` found in the registry. Pin the three-component
form, never `dev-slim-5.8`.

> ### The engine image is Ubuntu 22.04, not 24.04
>
> **Confirmed by reading the image config blob directly (2026-07-31) — measured, not
> inferred:**
>
> ```
> org.opencontainers.image.version   22.04
> org.opencontainers.image.ref.name  ubuntu
> maintainer                         NVIDIA CORPORATION <cudatools@nvidia.com>
> ```
>
> **ROS 2 Jazzy has no jammy packages**, so **nothing Jazzy can be installed inside the
> engine image.**
>
> This makes `04`'s separate `sim` and `ros2` containers **mandatory rather than stylistic**.
> The AirSim ↔ ROS 2 boundary must stay the RPC / MAVLink socket; it cannot become a shared
> filesystem or a single container.
>
> **The plan already survives this** — `SIM-06` builds the wrapper in the existing 24.04/Jazzy
> container, which is now the only place it *can* be built. But anyone who assumed one image
> would hold both halves needs to stop assuming it. Verify the label at first pull.

**Why.** Cosys-AirSim must be built from source against the engine. The precompiled Linux
plugin is **not** an option: the UE5.5 one was built on Ubuntu 22.04 / CMake 3.22.1 /
clang-14 with upstream's explicit warning to "use the same toolchains … otherwise it is
better to build the plugin from source", and we are on Ubuntu 24.04.

**Access** — EpicGames org membership (verified 2026-07-28) **plus a PAT with
`read:packages`**. Org membership alone is not enough, which is the distinction that caused
the earlier "the tag was verified" error.

**Reproducibility hazard, flag it now:** CI will need its own credential with the same org
membership. That is a real gap against the *"fresh machine from the repo alone"* goal — a
clone plus a Dockerfile is not sufficient to build the engine image. It is the one documented
exception in the project goals above. Document the credential step in `docker/README.md`
before `D-05`.

**Check the CUDA runtime against the host driver at first pull**, not after a failed build.
The image sits on an NVIDIA CUDA base and this bench runs driver 610.43.03 — the same class
of mismatch that killed Isaac Sim on this host.

**Acceptance.** Engine image pulls and a trivial project packages.

**Traps.**
- **Do not run a UE5 shader compile concurrently with other GPU work** — the hardware
  assessment is explicit that 64 GB will not comfortably hold UE5 compilation alongside a
  heavy sim (`03_hardware_assessment.md:86`). Recorded as a `versions.lock` rule.
- **Budget disk before starting.** The internal NVMe is the constrained volume — currently
  ~262 GB free. Isaac Sim's images were already deleted to reclaim ~36 GB when that stack was
  dropped. UE5 projects and assets belong on the **external drive**, under
  `<drive-root>/Developments/projects/drone-sim/`, never in `~`.
- **Headless rendering needs the explicit flag.** Vulkan requires `-RenderOffScreen`;
  without it UE falls back to OpenGL silently. Mount the Vulkan/EGL ICD JSONs.
  **`NVIDIA_DRIVER_CAPABILITIES` is already set correctly by the base image**
  (`graphics,compat32,utility,compute,display,video`, read from the config blob) — do not
  override it with a narrower list, which is the more likely mistake here.
- **Budget the download before starting it: 24.0 GB compressed, 30 layers.** Docker's
  data-root is on the internal NVMe. Settle the storage question in `docker/todo.md` `D-04`
  *first* — this is the actual blocker for `SIM-02`, not the credential.
- **GPU selection under `-RenderOffScreen` has historically ignored `SDL_HINT_CUDA_DEVICE`
  and defaulted to GPU 0.** The project's GPU work split (render on the 3080, infer on the
  5060 Ti) is a hard rule — enforce it at the **container boundary** with
  `--device nvidia.com/gpu=0`, the way the Isaac probe did, rather than trusting an
  application-level flag.
- **Toolchain ABI mismatch is a real link failure, not a theoretical one.** Building AirLib
  with the plain system `clang` can produce a library incompatible with UE's linker.
  `5.8-v3.4.1`'s `build.sh` supports `--ue-root`/`UE_ROOT` to use the engine's bundled
  toolchain — **use it.** (The 5.5 line has no such flag at all, which was one more reason
  to move off it.)
- **This is a `docker/todo.md` `D-04` dependency** — build it containerized from the start,
  per the reproducibility goal.

---

## SIM-03 — PX4 ↔ Cosys-AirSim, and `/fmu/*` parity

**Status:** ✅ **`done` (2026-08-01)** — parity proved. **The vehicle arms but does not
climb; that is [`SIM-09`](#sim-09--make-it-actually-fly-lockstep-first), not a reopening of
this task.** Evidence:
[`worklog/2026-08-01-c03-px4-airsim-link.md`](worklog/2026-08-01-c03-px4-airsim-link.md)

```
Gazebo baseline : 51 /fmu/ topics (24 /fmu/out)
this simulator  : 51 /fmu/ topics (24 /fmu/out)
diff            : IDENTICAL
```

**The acceptance criterion as written is met** — identical topic names, transport swapped
only, verified by diffing rather than inspection. `Simulator connected on TCP port 4560`,
`lockstep_scheduler` initialised, `uxrce_dds_client` publishing.

**What the criterion did NOT ask for, and is therefore still open:** the vehicle has never
armed, taken off or moved. Identical *names* is necessary, not sufficient — the real test is
flying the same controller, unchanged, against this simulator. Filed as the next step rather
than folded into this task, because the stated bar was met and moving the bar retroactively
hides what was actually proved.

**Also unresolved here:** `/fmu/out/vehicle_status` was silent in the sample; lockstep
initialises but was not characterised (do not quote an RTF from this run); sensor values are
unchecked for physical sanity.

> **Port collision, found the hard way — and now historical.** The Gazebo stack published
> 4560, 8888, 14540, 14550 and 18570 — exactly what this simulator needs — so the two could
> not run at once and the parity diff had to be captured sequentially. That constraint
> disappeared with the Gazebo stack; it is recorded because the *sequential* comparison it
> forced is how the diff above was actually taken.

**Original definition:** ~~`todo` · Blocked by: `SIM-02`~~

**What.** Connect Cosys-AirSim to PX4 SITL via the Simulator MAVLink API (TCP 4560),
external-autopilot mode, **with PX4 also running `uxrce_dds_client`**.

**Why.** PX4↔AirSim over the Simulator MAVLink API is a **documented upstream capability of
AirSim**, not a bridge this project would have to write — which is the whole reuse-upstream
argument in one link.

**The parity requirement is the whole point, and it is easy to get subtly wrong.** MAVLink
lockstep drives the *sim physics handshake*; XRCE-DDS drives the *autonomy code*. The ROS 2
graph must see the same `/fmu/out/*` topics the real Pixhawk 6C produces, so a controller
written against the real aircraft ports across **unchanged**. If autonomy ends up subscribing
to `/airsim/*` poses instead, the code that flies in sim is not the code that flies on the
aircraft, and that divergence will not surface until the first real flight. Recorded as a
topic-parity coupling in `versions.lock`.

**Which PX4 tree?** The open question this task exists to answer. **v1.16.0** is already
built and working, and it is the tree the real Pixhawk 6C is flashed from. Cosys-AirSim talks
MAVLink rather than uXRCE-DDS for the physics handshake, so the v1.14.3 tree that Pegasus
needed may not be required at all. **If this simulator can use v1.16.0, the project drops
from two PX4 trees to one** — collapsing the development plan's dominant architectural risk.

**Do not assume it.** AirSim-lineage sims have broken across PX4 releases before (the
documented 1.10-vs-1.11 breakage), and Project AirSim pins v1.12.3 verbatim.

> **Answered: v1.16.0.** The parity diff below was taken against PX4 v1.16.0 and the flight
> in `SIM-09` flew on it. The v1.14.3 pin belonged to Pegasus and retired with it, so the
> project now carries **one** PX4 tree — the same one the aircraft runs.

**Acceptance.** Vehicle spawns in a UE5 scene, PX4 arms, and
`ros2 topic list | grep '^/fmu/'` **diffs clean against a Gazebo-baseline run** — identical
topic names, transport swapped only. Verified by diffing, not by inspection.

**Three defects to expect, found by research before the first build.** None is a blocker;
each costs a day if hit blind:

1. **`PX4Scripts/run_airsim_sitl.sh` is broken for any PX4 ≥ v1.14.** It exports
   `PX4_SIM_MODEL=iris`, which no longer matches an airframe filename after the rename to
   `10016_none_iris` — `rcS` exits 1 with "Unknown model". Upstream's multi-vehicle docs
   also reference `Tools/sitl_multiple_run.sh`, which 404s at v1.16.0. **This stack needs its
   own launch scripts**, which is fine — we already have a `bringup` package.
2. **`LockStep` may be dead code.** `initialize()` sets `lock_step_enabled_`
   (`MavLinkMultirotorApi.hpp:66`) and then `openAllConnections()` → `resetState()` clears
   it back to false. If that holds, **every documented "LockStep: true" setup is actually
   running free-running** — precisely the mode that degrades under LiDAR + multi-camera +
   heavy inference load, i.e. our exact target workload. **Verify empirically before trusting
   any timing result.** The fix is a small patch; the danger is not knowing.
3. **The "disabling lockstep" docs point at `boards/px4/sitl/default.cmake`**, which 404s in
   v1.16.0 — it is `sitl.cmake` now.

**Known upstream defect that lands squarely on obstacle avoidance.**
`Cosys-Lab/Cosys-AirSim#129` reports lockstep desync with ~1.2 s stale timestamps causing
PX4 to **reject `/fmu/in/obstacle_distance` as too old**. Obstacle avoidance writes exactly
that topic. Any graph mixing `/airsim_node/*` and `/fmu/*` needs an explicit time-alignment
design — do not assume both are on the same clock.

**Traps.**
- **PX4 lockstep is fragile against slow UE frames** — a slow render can trip SITL timeouts.
  Set `LockStep:true`, `UseTcp:true`, `SteppableClock`, and the `PressureFactorSigma`
  barometer tweak for fast GPS lock — then confirm lockstep is *actually engaged*, per
  defect 2 above.
- **Assert an AGGREGATE real-time metric, never an instantaneous one.** This project already
  paid for that lesson twice on the Gazebo baseline: the instantaneous `real_time_factor`
  field is a short-window estimate that swings 0.14–1.01 while the true ratio is 0.977. See
  `couplings.rtf-floor`.
- **Arming needs a GCS datalink** (`NAV_DLL_ACT=2`), supplied by the `sim-qgc` container, and
  the check is deliberately left enforced. The failure mode is "refuses to arm with no useful
  error".
- **Verify hover thrust and motor ordering empirically.** Actuator-output semantics changed
  at PX4 v1.13 (control allocator): pre-1.13 PX4 normalised PWM internally, v1.14+ forwards
  `actuator_outputs_sim` directly. Both are nominally 0..1 for multirotors and AirSim applies
  `0.8*x + 0.20`, so it *should* hold — but nothing upstream tests thrust fidelity against
  v1.16.
- **PX4 classifies AirSim as community-supported** and explicitly disclaims that it "may or
  may not work with current versions of PX4". No upstream regression test protects this
  integration. That is the argument for the exact tag pin we already have, and for `SIM-07`:
  with no upstream signal, our own flight gate is the only thing that would catch a
  regression.

---

## SIM-09 — Make it actually fly (lockstep first)

**Status:** ✅ **`done` (2026-08-01) — THE SIMULATOR FLIES.** The unmodified
`offboard_control` node reached 4/4 waypoints (errors 0.78 / 0.79 / 0.78 / 0.78 m), landed
and disarmed. Filed from `SIM-03`'s evidence:
[`worklog/2026-08-01-c03-px4-airsim-link.md`](worklog/2026-08-01-c03-px4-airsim-link.md)

**Symptom, reproduced twice.** The *unmodified* `offboard_control` node — the one written
against the Gazebo baseline, byte for byte — arms and then never climbs:

```
wait_for_fcu -> stream_setpoints -> request_offboard -> armed     ✓
FAILED: timeout in state takeoff                                  ✗   0/4 waypoints
PX4:  Preflight: GPS Vertical Pos Drift too high
PX4:  Ready for takeoff!  ->  Disarmed by auto preflight disarming
```

**What is already ruled out.** The first version of this failure was a `settings.json` bug —
a `Sensors` block *replaces* the defaults rather than extending them, so listing only the
barometer left the vehicle with no IMU, GPS or magnetometer. Fixed; the complaint moved from
`ekf2 missing data` to `GPS Vertical Pos Drift too high`, which is the difference between
having no GPS and having one that will not settle. **The controller is not at fault** — it is
byte-identical to the one that scored 10/10 on the Gazebo baseline.

### Diagnosed 2026-08-01 — root cause found. Evidence: [`worklog/2026-08-01-c09-lockstep-dead-and-the-35m-offset.md`](worklog/2026-08-01-c09-lockstep-dead-and-the-35m-offset.md)

**Two real defects; only one causes the failure.**

**(a) Lockstep is dead code — CONFIRMED, and NOT the cause.** `initialize()` sets
`lock_step_enabled_` (`:66`) and `openAllConnections()` (`:68`) clears it *twice* before
returning — `close()`→`disconnect()`→`resetState()` (`:957`) and directly (`:992`). Nothing
sets it again, so the `:1613` guard can never pass. Runtime confirms: **zero** `"Enabling
lockstep mode"` across a full session while another message from the *same* `addStatusMessage`
path does appear; measured RTF 0.9193 tracks wall time. **`"LockStep": true` is silently
ineffective, so every timing number from this simulator is free-running** — recorded in `versions.lock` and
`sim/ue5/settings.json`. It does not explain the takeoff failure; free-running SITL flies fine.

**(b) The vehicle thinks it is already at 35 m — THIS is the cause.**

```
z (NED, negative = up):  min=-35.168  max=-35.166  samples=9415   <- 2 mm spread
ref_alt          88.113 m   (EKF local origin)
altitude_msl_m  123.280 m   (GPS)          difference = 35.167 m  <- exactly the stuck z
dist_bottom       0.0999 m  z_valid true  fix_type 3  sats 15     <- it is ON THE GROUND
```

The EKF's local origin sits 35.17 m below where GPS says the vehicle is. Nothing is drifting;
`GPS Vertical Pos Drift too high` is that 35 m disagreement under a misleading name.

**Why it stops the flight:** `offboard_control.py:344` captures home as **x,y only (z dropped)**
and `:395` targets **absolute** ENU z = 10 m. On the Gazebo baseline the vehicle rests at
z ≈ 0 so that is 10 m AGL; here it reports +35.17 m, so **the controller commands a 25 m
descent into the ground**. `_reached()` measures 25.17 m against a 1 m radius, never passes, times out — and PX4,
having armed without taking off, auto-disarms via `COM_DISARM_PRFLT`. Every symptom accounted for.

**The controller is not at fault and must not be patched.** It is byte-identical to the one
scoring 10/10 on the Gazebo baseline, and correct for any sim whose origin is at ground level.
The fix belongs in the sim — a controller needing per-simulator altitude fudging is not the
same controller, which is the whole parity claim.

**Open question, deliberately not silently fixed:** capturing `cur[2]` at `:344` would make the
controller origin-agnostic, but it changes what `takeoff_altitude` means (AGL vs local-frame
absolute). Decide it; do not patch it mid-diagnosis.

**(c) CORRECTION — the sensor diagnosis above was inferred, and measuring refuted it.**
Querying directly: `getBarometerData` → 122.883 m, `getGpsData` → 123.280 m. **They agree.**
There is no sensor disagreement; the 35 m lives entirely in PX4's `ref_alt`, an origin set at
88.113 m and never revised while both sensors read ~123 m throughout. So it is a **stale EKF
origin**, i.e. a **startup-ordering** problem, not a sensor one — and `OriginGeopoint` would
have fixed nothing.

**Confirmed by restarting `sim-px4` alone, sim untouched:**

```
before:   ref_alt  88.113 m    z = -35.167 m
after:    ref_alt 123.280 m    z =  -0.0002 m     <- matches GPS exactly; no config change
```

**This also explains the intermittent bring-up** that `SIM-03` recorded and could not pin down —
an order-dependent origin works some runs and not others. Same root, two symptoms.

**(d) RESULT — it flies.**

```
reached takeoff altitude 10.0 m
waypoint 1/4 (0.78 m)  2/4 (0.79 m)  3/4 (0.78 m)  4/4 (0.78 m)
landed and disarmed          outcome: success   4/4
```

Peak −10.233 m NED against a 10 m target; AirSim truth and PX4 EKF tracked within 0.8 m. The
run was recorded to video under the untracked `out/` directory. **The controller was never
patched**, which is what makes the parity claim mean anything.

**Remaining work:**

1. **Make the ordering deterministic in the bring-up** so this cannot regress — PX4 must
   initialise its EKF origin only after the vehicle has settled. The restart is the *diagnosis*,
   not the fix; the launch layer should enforce it, and a gate should assert `ref_alt` matches
   GPS before a run counts. **Filed as `SIM-10`.**
2. **Patch lockstep separately** — restore `lock_step_enabled_` from `connection_info_` rather
   than forcing false in `resetState()`, which also survives reconnects. Vendored C++: needs a
   recorded patch plus a plugin rebuild, and **two** copies of the header exist
   (`AirLib/…` and `Unreal/Plugins/AirSim/Source/AirLib/…`) — both must be patched.
3. **Decide the AGL-vs-absolute question** above.

<details><summary>Original hypotheses as filed (kept — 1 and 2 both proved real)</summary>

1. **Settle whether lockstep is actually engaged.** The highest-value open question here.
   `initialize()` sets `lock_step_enabled_`; `openAllConnections()` → `resetState()` appears
   to clear it. If AirSim free-runs while PX4's `lockstep_scheduler` is active, sensor cadence
   and sim time diverge — and GPS vertical drift is exactly what an EKF would then report.
   **The same defect would explain the intermittent bring-up deadlock already observed**, so
   two open symptoms may have one cause. Measure it; do not read it off the config.
2. **Set `OriginGeopoint`.** Currently unset, so AirSim's GPS origin and PX4's `LPE_LAT`/
   `LPE_LON` may disagree — `04` flags this as where AirSim+Cesium coordinate mismatches bite.
3. **Confirm AirSim physics steps at all**, by commanding the vehicle over AirSim's own RPC
   with PX4 out of the loop. If it does not move there either, the problem is upstream of PX4
   entirely.

</details>

**Done when:** the controller, unchanged from the one that flew the Gazebo baseline, reaches
all four waypoints here — and the lockstep question is answered with a measurement, not an
inference.

**Blocks:** `SIM-07` (a flight gate needs a flight), and therefore `SIM-05`.

---

## SIM-10 — Make the EKF-origin ordering deterministic

**Status:** 🟡 **reopened 2026-08-12 — the claim was too strong.** Closed on 2026-08-09 on the strength of "ten cold bring-ups, ten sane origins, zero VOIDs". That is true of the OUTCOME and false about the mechanism: a 40-seed run shows the origin comes up **stale on 40 of 40 bring-ups** and is repaired every time by `sim_up.sh` restarting PX4. Zero VOIDs measures the repair, not the ordering. **"Deterministically repaired" is earned; "made deterministic" is not.** The systematic offset behind it is now `SIM-28`.
Evidence: [`worklog/2026-08-01-c10-deterministic-bringup.md`](worklog/2026-08-01-c10-deterministic-bringup.md)

`scripts/sim_up.sh` cold-starts the stack in 83 s unattended and `scripts/check_ekf_origin.py`
asserts the origin before anything flies. On its first honest cold start the check **caught a real
stale origin at 9.069 m** — not a replay of `SIM-09`'s 35.167 m but a fresh race at a different
magnitude — restarted PX4, re-verified at 0.000 m apart, and the stack then flew **4/4**
(errors 0.772 / 0.786 / 0.773 / 0.773).

**Two things recorded against the obvious write-up:**

- **The settle-wait alone was NOT sufficient** — the origin still came up 9 m stale. What saves
  the run is the verify-then-restart loop. The honest description is *"verify and repair"*, not
  *"order it correctly"*; deleting the retry loop as redundant would break it.
- **The check reported `OK` on a `NaN`.** `abs(nan - x)` is `nan` and `nan > tol` is False, so it
  green-lit the one state it existed to catch — PX4 publishes `ref_alt` as NaN until the EKF has
  any origin. Guarded, regression-tested, and `UNKNOWN` now differs from `STALE` in the exit code.
  This repo already had `test_nan_error_must_not_pass` for the same class; the lesson was not
  applied to new code.

**Gate integration landed 2026-08-01.** `run_gate.py` now asserts the EKF origin before each
run. A void run is **excluded from the success rate** (it never measured the flight code) and
**separately blocks the criterion** — excluding without blocking would let a gate where 9 of 10
runs were void report 100%. Scoring moved into a pure `score()` so the semantics are unit-tested:
all-void is not a pass, an empty run list is not a pass, and a real failure is still a failure.
The pre-existing `--reuse` caveat survives the rework. `--no-origin-check` exists as an escape
hatch for stacks without `/fmu/out/vehicle_gps_position`.

**One bug caught before it shipped:** the first version ran the checker with `sys.executable` on
the gate host — where `ros2` does not exist — which would have made **every** run void and left
the gate permanently INCONCLUSIVE. A check that fails closed on its own plumbing disables a gate
as surely as one that fails open. It now execs into the `ros2` service the same way
`run_scenario.py` does, piped over stdin rather than assuming a mount path, and an AST test pins
the call site.

**Still open:**

- ~~The live gate run on the Gazebo baseline is UNVERIFIED.~~ **Verified 2026-08-01.** I had
  written the port collision up as if it blocked this; it did not. The two stacks only conflicted
  when run *simultaneously*, and running them one at a time is the same sequencing already used to
  capture the `SIM-03` parity diff. Tore this stack down, freed all five ports, ran the baseline
  gate: seed 1 **PASS, worst 0.375 m, `void: false`** — the origin check exec'd into the `ros2`
  service and correctly did **not** void a healthy run, which is the exact regression that
  mattered. Report carries `valid_total`, `voids: 0`, and the updated criterion string.
  **Full 10-seed gate then re-run under the new code: 10/10, SR 100%, `met: true`,
  `voids: 0`, worst error 0.555 m across all seeds, 1350 s wall.** So the origin check added a
  per-run assertion without disturbing the baseline result.

  **Lesson: "blocked by a resource conflict" deserves one second of thought about whether the
  conflict is concurrent or absolute.** It was concurrent, and the work was twenty minutes away.
- Run the cold start N times; the 5-reads-at-0.05 m settle heuristic was chosen, not derived.

`SIM-09` proved the vehicle only flies when PX4 initialises its EKF origin **after** the sim
vehicle has settled. Before this task that was achieved by restarting `sim-px4` by hand once the
sim was up — a diagnosis, not a fix. Left as is, the simulator flies or does not depending on
container start order, which is exactly the intermittency `SIM-03` could not pin down.

**Do:**

1. **Enforce the ordering in the bring-up** rather than relying on luck or a manual restart —
   PX4 waits until AirSim reports the vehicle settled before connecting.
2. **Assert it in the gate.** A run must not count unless `ref_alt` agrees with
   `vehicle_gps_position.altitude_msl_m` to within a metre at start. The failure mode is silent
   and looks like a control bug, so it needs a check that names it. It is the same
   void-versus-real-run distinction the Gazebo gate had to make, applied to a different failure.

**Done when:** cold-starting the whole stack from nothing produces a flyable vehicle N times in
a row with no manual intervention, and a deliberately mis-ordered start is *failed by the gate*
rather than scored.

**Blocks:** `SIM-07` — a flight gate that can silently score a mis-ordered stack is worse than none.

### Review fixes verified live — 2026-08-02

`/review` on both stacked PRs found three defects; all fixed, and the Gazebo-baseline gate
re-run to prove the gate change did not regress:

```
10/10  SR 100%  voids 0  met true  worst 0.565 m   1220 s
```

**Faster than before the fix** (1220 s vs 1350 s; 124 s/seed vs 135 s) — the barrier returns
immediately when the origin is already sane, so it costs nothing on a healthy stack and only
spends time when it is actually preventing a bad run. Worth measuring rather than assuming: a
per-seed wait is exactly the kind of change that quietly triples a gate.

- **The gate had no barrier before the origin check.** `restart_stack()` returns on *container
  health*, not on the EKF establishing an origin, so the check raced the estimator. Any void
  blocks the criterion, so one slow start would have turned the whole gate INCONCLUSIVE. It
  passed 10/10 before the fix **by timing coincidence, not by construction.** Now waits up to
  90 s on `VOID_UNKNOWN` and voids immediately on `VOID_STALE` — the first actual use of a
  distinction those exit codes always carried.
- **The depth assertion could not fail.** `max(pos) > 0.5` passes on a frame where every pixel
  is the 16312 m no-return sentinel. Replaced with `depth_is_usable()`, requiring bounded
  returns.
- **`versions.lock` contradicted itself** — `status: LOCKED` alongside `why_not_LOCKED_yet`.
  Fixed on both branches, and `check_versions_conflicts.py` now fails CI on the whole class.

56 tests, each new one verified by breaking the code it guards.

---

## SIM-04 — Camera/depth/LiDAR into the existing ROS 2 graph

**Status:** ✅ **`done` (2026-08-02)** — **sensor data is properly published to ROS 2, verified
by value.** Closed on the owner's criterion: the acceptance is that the modalities reach the
ROS 2 graph usably, which they do.

```
RGB     31.2 Hz  640x480 rgb8     Depth   29.6 Hz  32FC1, metric, real geometry
LiDAR   17.4 Hz  8192 points      IMU    366 Hz published / 311 Hz distinct
GPS / magnetometer / odometry  365 Hz    camera_info resolves in TF    /clock advancing
```

Verified with `scripts/verify_sensors.py`, which asserts **values** rather than topic
presence — IMU reads 9.807 m/s² at rest, depth contains bounded returns, LiDAR points are not
all at the origin, RGB is not a blank frame.

**Carried forward rather than blocking** (all recorded in
[`vendor/cosys-airsim.md`](vendor/cosys-airsim.md)): the IMU is a polled snapshot with
~15% duplicate timestamps; frames are NWU with a tested conversion in `control/frames.py` that
nothing calls yet; and the unexplained 7.342° yaw residual. None of these stop the data being
published and usable — they are `SIM-05`'s problem, and `SIM-05` is deprioritised.

### Where it actually stands

`airsim_node` builds (both packages, 1 min 22 s — matching `SIM-06`), connects to AirSim, logs
`Connected!` and `AirsimROSWrapper Initialized!` — **then dies before publishing anything:**

```
terminate called after throwing an instance of 'eprosima::fastcdr::exception::BadParamException'
  what():  The string contains null characters
[ros2run]: Aborted          ->  0 /airsim_node/* topics
```

A Fast-CDR serialisation fault: a string field carrying embedded NULs.

**Localised by backtrace (gdb, in-container), not by guessing:**

```
#9  geometry_msgs::msg::TransformStamped cdr_serialize
#10 tf2_msgs::msg::TFMessage cdr_serialize
#16 tf2_ros::TransformBroadcaster::sendTransform
#18 AirsimROSWrapper::publish_odom_tf(nav_msgs::msg::Odometry const&)   <- HERE
#19 AirsimROSWrapper::publish_vehicle_state()
#20 AirsimROSWrapper::drone_state_timer_cb()
```

So it is the **odometry TF** — `header.frame_id` or `child_frame_id` in `publish_odom_tf`
(`airsim_ros_wrapper.cpp:1232`) — not an image, sensor or segmentation topic.

**Three candidate sources ruled out empirically:**

| Hypothesis | Checked | Result |
|---|---|---|
| Segmentation object names carry NULs | `simListInstanceSegmentationObjects` | **clean** — 255 names, 0 NULs, 0 empties |
| The RPC settings string carries NULs | `getSettingsString` | **clean** — 4827 chars, 0 NULs |
| The frame-id constants are malformed | header `AIRSIM_ODOM_FRAME_ID` / `AIRSIM_FRAME_ID` | **clean** — plain `"odom_local"` / `"world"` |

`listVehicles` returns `['PX4']`, so `vehicle_name_` — which feeds `child_frame_id` at `:1452`
— looks clean from the outside too.

### ROOT CAUSE — a data race, not a bad string. FIXED and verified.

Instrumenting `publish_odom_tf` to hex-dump both frame ids killed the fourth hypothesis too:

```
ODOMTF frame_id=[PX4/odom_local] size=14 hex=50 58 34 2f 6f 64 6f 6d 5f 6c 6f 63 61 6c
ODOMTF child=[PX4]               size=3  hex=50 58 34
862 prints, ZERO containing a 00 byte  ->  and it still aborted
```

**Clean strings that still serialise as containing NULs means the value changes between the
copy and the write** — a race. The log timestamps proved it directly: **30% of consecutive
`publish_odom_tf` prints were out of order**, i.e. the callback was executing concurrently on
several threads for a single vehicle.

```
airsim_node.cpp:22   create_callback_group(rclcpp::CallbackGroupType::Reentrant)
airsim_node.cpp:25   rclcpp::executors::MultiThreadedExecutor
```

**`Reentrant` + `MultiThreadedExecutor` lets `drone_state_timer_cb` re-enter concurrently**,
so threads race on the shared per-vehicle `curr_odom_`. Copying a `std::string` while another
thread reassigns it is a torn read, and Fast-CDR sees the result as embedded NULs. That explains
every observation at once: the strings log clean, 862 publishes succeed, then one aborts, and it
is non-deterministic.

**Fix — one word:** `Reentrant` → `MutuallyExclusive` at `airsim_node.cpp:22`.

```
node alive: yes    crashes: 0    /airsim_node topics: 14    odom_local flowing
/airsim_node/PX4/{imu/imu, gps/gps, magnetometer/magnetometer, altimeter/barometer,
                  odom_local, environment, global_gps}  + segmentation, object_transforms
```

**Method note worth keeping:** three guesses at "which string has a NUL" all died, and the
answer was that no string ever did. The backtrace narrowed the site; the hex dump refuted the
whole *class* of hypothesis and forced the race explanation. **Measuring the thing I was sure
about is what broke the deadlock** — the same lesson as `ref_alt` in `SIM-09`.

### The fix is NOT yet in the tree — this is vendored C++

Applied to a container-local copy only; `vendor/Cosys-AirSim` is untouched and pristine. Per
least-destructive-vendor-edits it must land as a **recorded patch plus vendoring notes**, not an
in-place edit:

1. Write the one-line change as a patch file and apply it in the build, not by editing `vendor/`.
2. Start `docs/vendor/cosys-airsim.md` (still missing) and record this as deviation #1 — it is
   an upstream defect, worth reporting to Cosys-Lab.
3. **Clean the 163 MB of build artifacts out of `vendor/Cosys-AirSim/ros2/`** and keep builds
   out-of-tree, so the tree stays diffable against upstream.
4. ~~Re-check the trap list against a running node~~ — **done 2026-08-02**, three of four
   confirmed. Evidence:
   [`worklog/2026-08-02-c04-trap-list-measured.md`](worklog/2026-08-02-c04-trap-list-measured.md)

   | # | Trap | Verdict |
   |---|---|---|
   | 1 | Frames NWU not ENU | **CONFIRMED** — `convert_tf_msg_to_enu()` has 0 call sites; measured yaw missed ENU by 97.3° and NWU by 7.3° |
   | 2 | `/clock` wrong topic | **CONFIRMED, double defect** — `publish_clock` is never *declared*, and it publishes to `~/clock`. Fix: `-r /airsim_node/clock:=/clock`, in the launch |
   | 3 | Polled IMU | **CONFIRMED, quantified** — 1501 Hz published, 6630 distinct, **77.9% duplicates**, real rate ~333 Hz, gaps to 3× base |
   | 4 | `camera_info` frame_id | **CONFIRMED and FIXED** — `camera_info` said `front_center_optical` while TF and the image said `PX4/front_center_optical`. Patch `0002`; verified |

   **Cameras and GPU-LiDAR are now in the graph** — `sim/ue5/settings.json` gained a `Cameras`
   block (RGB + `DepthPlanar`, 640×480) and a GPU-LiDAR (`SensorType: 8`). **19 topics, up from
   14**, carrying real data: 640×480 rgb8 and an 8192-point cloud. Parsing semantics were checked
   *before* editing — `loadCameraSettings` clears but defaults to an empty map (additive), while
   per-vehicle `Sensors` is iterated by key (so the LiDAR was added alongside the existing four,
   with an assertion that all five survive).

   **The build is also no longer ephemeral:** `patches/cosys-airsim/*.patch` +
   `scripts/build_airsim_wrapper.sh` reproduce it in ~2 min with `vendor/` pristine. The script
   applies every patch in numbered order and asserts each one's artifact.

   **Trap 2 is now fixed properly** — `ros2_ws/src/bringup/launch/perception.launch.py`
   sets `publish_clock:=true` and remaps `/airsim_node/clock` → `/clock` unconditionally.
   `ros2 launch bringup perception.launch.py` with **no flags** gives a ticking `/clock`.

   **Trap 1 now has a conversion, in the frozen place.** `nwu_to_enu` / `enu_to_nwu` /
   `yaw_nwu_to_enu` / `yaw_enu_to_nwu` were added to `control/frames.py` — the single conversion
   point `conventions.md` §3 mandates — not to a simulator-specific node. **Unlike `enu_to_ned`, this pair is
   NOT an involution** (90° rotation, so twice = 180°), which breaks the intuition the rest of
   that module earns; pinned by a dedicated test. 7 new tests, 15 in the file, verified by
   breaking the implementation. *Nothing consumes it yet* — that is `SIM-05`'s job.

   **Navigation-readiness verified 2026-08-02** — `scripts/verify_sensors.py` checks
   sensor **values**, not topic presence, and all required checks pass:

   | | before | after |
   |---|---|---|
   | RGB | 1.1 Hz | **31.2 Hz** |
   | Depth | 1.1 Hz | **29.6 Hz** |
   | GPU-LiDAR | 1.6 Hz | **17.4 Hz** |
   | IMU | 1328 Hz, 77.3% dup | **366 Hz, 311 Hz distinct, 14.6% dup** |
   | GPS / mag / odom | 1330 Hz (dup) | **365 Hz** |

   The gap was **five uninitialized `double` timer periods** in the wrapper — `get_parameter`
   returns false for an undeclared name and leaves the value untouched, so every sensor rate was
   stack garbage. Fixed in the launch (with `value_type=float` forced, or it silently stays
   uninitialized). **That also re-explains trap 3:** the IMU duplicates were never inherent to
   the polled design, just a garbage poll period. Patch `0003` then removed the serialisation
   that patch `0001` had introduced.

   **Artifacts delivered (filed retroactively — these were built before being written down,
   which the plan-first rule says should not happen):** `scripts/verify_sensors.py`,
   `scripts/build_airsim_wrapper.sh`, `patches/cosys-airsim/000{1,2,3}`,
   `ros2_ws/src/bringup/launch/perception.launch.py`, and
   [`vendor/cosys-airsim.md`](vendor/cosys-airsim.md).

   **Still open on `SIM-04`:**
   - the unexplained 7.342° yaw residual;
   - **the simulator segfaulted once after ~57 minutes** — `Array index out of bounds: 18823
     into an array of size 0`, preceded by a MAVLink `hil` EPIPE. **Soaked 2026-08-03 and NOT
     reproduced**: 90 minutes of the full stack plus a concurrent RPC load, 74,253 captures,
     zero anomalies. Both the count hypothesis (upstream's "every 2000 or so calls") and the
     time hypothesis (~57 min) are refuted. Still `n = 1` with no stack trace, so this is
     *unreproduced*, not fixed.

**Blocked by:** nothing — the crash is fixed; the work is now the trap list.

**What.** Bring Cosys-AirSim's sensors up on the ROS 2 C++ wrapper: RGB, depth,
GPU-LiDAR, and the annotation/segmentation cameras.

**Why.** This is the whole reason for a photoreal renderer. Cosys-AirSim's sensor set is the
richest of the living AirSim forks — GPU-LiDAR with tunable noise and ground-truth labels,
echo/radar sensors, event cameras, camera distortion (`01_sim_stack_report.md:31`).

**The topics are a new surface, not a renamed one.** The wrapper publishes under
`/airsim_node/<vehicle>/…` with `airsim_interfaces/*` custom message types. The Gazebo
baseline had no equivalent — "only the transport is swapped" was always a claim about the
**controller** (`/fmu/*`, `SIM-03`), never about perception. Budget for genuinely new
integration here.

**Traps — four of these are documented wrong upstream, so read carefully.**

- **FRAMES ARE NWU, NOT ENU — AND THE DOCS SAY OTHERWISE.** `docs/ros2.md` claims *"the
  right-handed coordinate frame of the ROS standard and not in NED"*. The code negates only
  y and z, which is **NED→NWU** (and FRD→FLU). `convert_tf_msg_to_enu()` exists at
  `airsim_ros_wrapper.cpp:1600` and is **never called** — every path calls
  `convert_tf_msg_to_ros()` instead. **Anything written against REP-103 or `px4_ros_com`'s
  ENU assumption will be yaw-rotated 90°.** Verify empirically against a known heading
  before trusting a single pose. This is exactly the silent-frame-error class
  [`conventions.md`](conventions.md) exists to prevent, and the frozen
  convention (ENU/FLU outside, NED inside, converted in one tested place) still governs —
  the simulator does not get to invent a second convention, but it does have to *reach* the
  first one from NWU.
- **`/clock` IS PUBLISHED ON THE WRONG TOPIC.** `publish_clock` publishes to `~/clock`,
  which resolves to `/airsim_node/clock` on a node named `airsim_node` — **not** `/clock` —
  and it defaults to `False` in the launch file. **This project already paid for that exact
  failure shape once on the Gazebo baseline:** `use_sim_time: true` with nothing publishing
  `/clock` freezes every node's timers at zero and looks precisely like a deadlocked
  controller. Remap it.
- **IMU IS A POLLED SNAPSHOT, NOT A STREAM.** `publish_vehicle_state()` calls `getImuData()`
  over RPC once per `drone_state_timer` tick (default 0.01 s) and publishes only the latest
  sample — intermediate samples are dropped and spacing is set by RPC/executor jitter, not
  the sensor. cuVSLAM and any preintegrating VIO expect a dense, evenly-spaced stream.
  **Measure the actual arrival distribution.** IMU messages also ship with zero covariances
  (`// todo covariances` in the source).
- **`camera_info.header.frame_id` does not match the TF tree** — it is `<camera>_optical`
  while the image and the static TF use `<vehicle>/<camera>_optical`, so `image_proc`,
  `depth_image_proc` and any TF-aware perception node cannot resolve it. Trivial patch, but
  it bites on first integration.
- **Sensor cadence versus lockstep.** `04`'s own decision threshold: if UE5 lockstep cannot
  sustain sensor cadence without PX4 timeouts, split the work across GPUs or hosts. (`04` also
  offered "move physics to Isaac/Pegasus" as the other escape hatch; that option is gone with
  Isaac Sim, so splitting is the one that remains.) Note this interacts with `SIM-03`'s
  defect 2 — confirm lockstep is genuinely engaged before concluding anything about cadence.
- **`odom_local` is sim ground truth, not an estimate.** It comes from
  `getMultirotorState()`/`kinematics_estimated` — the physics engine's truth, not PX4's
  EKF2. On the real Pixhawk 6C the equivalent `/fmu/out/vehicle_odometry` is a *noisy
  estimate*. **Tuning or training against noiseless odometry is a sim-to-real gap that will
  not surface until the real flight.** Prefer `/fmu/out/vehicle_odometry` wherever both
  exist.

**Acceptance.** Depth and LiDAR topics at stable rates, with **measured** timestamp jitter
and IMU inter-arrival distribution recorded — not asserted — and a heading check proving
which frame convention the poses actually arrive in.

---

## SIM-07 — The flight gate

**Status:** ✅ **done 2026-08-07 — 10/10, 100%, zero VOID.** See the `SIM-07` entry above for
the run, the two defects that had to be fixed to get there, and what the number does and does
not cover. This section is the original PLAN and is kept for its design rationale; it is no
longer the status.

> The line below said "wired, never run to a success rate" until 2026-08-07. It was true for
> longer than it should have been, and this file carried **two** `SIM-07` headings, so updating
> one left the other lying. Worth remembering when adding an entry: grep the ID first.

**What.** The same 4-waypoint square the Gazebo baseline used, run across N seeded runs,
scored the same way, with an MCAP per run.

**Why it is necessary.** Without its own gate the simulator has no acceptance criterion, and
every later result rests on an unmeasured foundation. **The Gazebo baseline's SR 10/10 does
not transfer** — it was evidence about Gazebo, and that stack is retired.

**Reuse, do not rewrite — and this is already done.** `run_gate.py` re-derives pass/fail from
the numbers rather than trusting the controller's `outcome` field, and rejects non-finite
errors — a check missing from its first version that caught a real NaN-laundering bug. Its
scoring semantics are unchanged and unit-tested: **VOID is distinct from FAIL**, a void run is
excluded from the success rate *and* separately blocks the criterion, all-void is not a pass,
and an empty run list is not a pass. What changed is the stack it brings up.

> **A seed currently controls the SPAWN POSE ONLY.** The retired Gazebo harness seeded wind
> and vehicle mass through a generated world overlay; there is no equivalent here. Getting one
> means driving Cosys-AirSim's wind API (`simSetWind`, recorded under `SIM-08`) from the
> harness. **Until that exists, do not describe a gate run as covering varied conditions** —
> it covers varied starting positions, which is a much weaker claim.

**Acceptance.** SR reported over N seeded runs, with the per-seed table and MCAP paths. Each
run's EKF origin is asserted before it counts, and voids are reported separately from
failures rather than folded in.

**Traps.**
- **Budget.** The Gazebo gate took ~19 min and already missed the 10-minute CI budget; a UE5
  stack starts slower, not faster. Decide the seed count with evidence, and **do not fit a
  budget by quietly weakening the gate.**
- **The gate needs a barrier, not just a check.** `restart_stack()` returns on *container
  health*, not on the EKF establishing an origin, so a check placed straight after it races
  the estimator — and since any void blocks the criterion, one slow start turns the whole gate
  INCONCLUSIVE. `SIM-10` fixed this by waiting up to 90 s on `VOID_UNKNOWN` and voiding
  immediately on `VOID_STALE`; do not remove the wait as redundant.

---

## SIM-05 — Isaac ROS perception on the simulator's imagery

**Status:** ⏸️ **deprioritised 2026-08-02 by the owner** in favour of `SIM-11` (photorealistic
scene + dynamic actors). **Unblocked, not abandoned** — `SIM-04` is done and the imagery is ready
whenever this resumes.

**What it will inherit when it does**, so the next person does not rediscover it: cuVSLAM
preintegrates IMU between frames and wants a dense, evenly-spaced stream, and the wrapper's IMU
carries ~15% duplicate timestamps by upstream design. Starting **visual-only** and adding
inertial afterwards is the lower-risk order. Frames are also NWU, and `control/frames.py` has a
tested conversion that nothing calls yet.

**Originally:** `todo` · **Blocked by:** `SIM-04`

**What.** Run `isaac_ros_visual_slam` (cuVSLAM) and `isaac_ros_nvblox` against the simulator's
camera/depth topics.

**Why — worth stating clearly:** **Isaac ROS is not Isaac Sim.** cuVSLAM and nvblox are
ROS 2 **Jazzy** packages that consume image and depth topics from *any* source. Dropping Isaac
Sim cost the project a renderer, **not** the GPU perception stack — which is why this task
survived the pivot unchanged.

**This is also a second, independent argument for the Jazzy decision** (`SIM-06`): these
packages are Jazzy, and moving the project to Humble to satisfy a documentation preference
would put the perception stack on the wrong side of the split.

**Acceptance.** cuVSLAM produces odometry from the simulator's imagery; nvblox produces a
costmap.

---

## SIM-11 — Load the user's own world (bring-your-own `.uproject`)

**Status:** 🟡 **half done — actors are the remaining work and the current focus.**
Photorealism landed 2026-08-03 (PR 33): `simGetImages` matches Unreal's own render of the
same camera actor to **1.15 of 255** across six scenes, via three `settings.json` keys on a
**stock** plugin. `SIM-13` gives deliberate vehicle placement, `SIM-15` confirms the command
interface, `SIM-16` provides a recorded mission to demonstrate against. **What the world still
lacks is people, vehicles and moving obstacles** — nothing to navigate *around*.
Filed 2026-08-02; **rescoped 2026-08-03** after the
owner corrected the goal.

**The goal is a MECHANISM, not a scene.** The user builds or buys a photorealistic world
wherever they like — Fab on a Windows box, their own Unreal work, a colleague — and tells this
simulator to load it. Picking one world for them is not the deliverable; **the pipeline that
accepts theirs is.**

**Corrections that produced this rescope** — the first survey answered a narrower question and
got several constraints wrong:

- **Authenticating on a non-Linux machine is acceptable.** The "Fab needs the Epic Games
  Launcher, which has no Linux build" finding is therefore *not* disqualifying. Users can fetch
  on Windows/macOS and copy the project across; upstream's own docs say exactly this.
- **The reproducible-as-Docker rule was applied too strictly.** The project already carries a
  documented amendment — *"from the repo alone, plus one documented credential step"* (see the
  project goals above). A Cesium ion token or an Epic account fits that precedent. Cesium's
  real cost is that tiles **stream at runtime** (a run needs network), not a licence
  conflict.
- **The NoAI/`isAiForbidden` clause was over-read.** It targets training generative models on
  the assets. Running SLAM, optical flow or 3D mapping over rendered frames is not that. Worth
  a second look only before *fine-tuning* a model on rendered frames.
- **The simulator is not a VLM project.** It is drone simulation with a photorealistic world,
  and what people do with the imagery — 3D mapping, optical flow, visual SLAM, language-driven
  navigation — is theirs to choose. The earlier emphasis on per-object segmentation reflected a
  narrower reading of who the world is for.
- **"Fused mesh hurts perception" was overstated.** VSLAM consumes images and cannot see mesh
  topology; optical flow likewise; for 3D mapping a fused mesh is a natural ground-truth
  reference. Fused geometry also still has *collision* — you simply cannot move or delete an
  individual building. It costs per-object semantic labels, and nothing else on that list.

### There is no upstream world to adopt — verified

Cosys-AirSim ships **exactly one environment: `Blocks`** (1.0 GB of untextured grey boxes).
Every upstream release from 5.2 to 5.8 publishes `Blocks_packaged_*` / `Blocks_editor_project_*`
and **nothing else, ever**. `DynamicObjects` (19 MB) is a *library*, not a world. The classic
Neighborhood / Landscape Mountains / Africa environments belong to Microsoft AirSim, are
**UE4.27 cooked binaries with no `.uproject` or `Content/`**, and cannot take a UE5.8 plugin.

### The mechanism: inject AirSim into the user's project

Upstream documents this manually; **all of it is text**, and one step that the docs present as
a GUI action is avoidable:

1. copy the prebuilt `Plugins/AirSim` folder into their project
2. add `AirSim` + `ChaosVehiclesPlugin` to the `"Plugins"` array of their `.uproject`
3. `Config/DefaultEngine.ini` → `GlobalDefaultGameMode=/Script/AirSim.AirSimGameMode` and
   `GameDefaultMap=<their map>`
4. `Config/DefaultGame.ini` → the `+DirectoriesToAlwaysCook` entries for AirSim content

**Step 3 is the finding that makes this scriptable at all.** Upstream's step 9 says to set
`GameMode Override` in `Window/World Settings` — a GUI operation. But `AAirSimGameMode` is a
**plugin** class (`AIRSIM_API`, `Plugins/AirSim/Source/AirSimGameMode.h`), so it can be named
directly in config and applied globally. `Blocks` proves the pattern works, using its own
project class: `GlobalDefaultGameMode=/Script/Blocks.BlocksGameMode`.

### Two tiers, and the sequencing matters

| | what it is | cost |
|---|---|---|
| **A1** | user's project is **content/Blueprint-only** | pure text edits + a folder copy. No compile, no GUI. Most Marketplace environment projects. |
| **A2** | user's project has its own **`Source/` C++** | UnrealBuildTool must compile *their* module against UE5.8, inheriting their engine-version assumptions. |

**Do A1 first.** It is the common case, fully scriptable, and testable today. A2 and
engine-version conversion carry the unknowns, and they are better discovered against a working
A1 pipeline than treated as a prerequisite.

### ✅ A1 IS BUILT AND PROVEN END TO END — 2026-08-03

`scripts/inject_airsim.py` takes a user's `.uproject` and injects AirSim with **no compile, no
editor, no GUI, no display**. Verified against a project that was never ours:

```
server version: 4              vehicles: ['PX4']
position: x=0.00 y=0.00 z=2.29 scene objects: 32
from OUR level: ['PlayerStart_0']
sim log: "Waiting for mavlink vehicle..."
         WeatherActor_C /Game/Maps/TheirMap.TheirMap:PersistentLevel.WeatherActor_C_0
```

The second log line is the load-bearing one: **the AirSim plugin spawned its own actors into
the user's map**, and the PX4 vehicle from *our* `settings.json` appeared in *their* project.

**What the script does** — four text edits and a folder copy:
1. copies the **built** plugin (`Blocks/Plugins/AirSim`, 506 MB, has `Binaries/Linux/*.so`)
2. enables `AirSim` + `ChaosVehiclesPlugin` in their `.uproject`
3. `DefaultEngine.ini` → `GlobalDefaultGameMode=/Script/AirSim.AirSimGameMode` (+ optional map)
4. `DefaultGame.ini` → 9 cook directives

**Design decisions worth keeping:**

- **It refuses the source-only plugin copy.** `Unreal/Plugins/AirSim` (330 MB) has no
  `Binaries/`, so injecting it would silently force a UnrealBuildTool compile — turning A1 into
  A2, which is the entire distinction this path exists to remove. The script hard-fails with
  that explanation rather than producing a project that mysteriously wants to build.
- **It refuses to inject into anything inside this repo**, so `vendor/` cannot be dirtied.
- **Idempotent**, verified by running twice: one `GlobalDefaultGameMode`, one `AirSim` entry,
  8 cook directives, and the user's own settings (`RendererSettings`, their existing plugins)
  **preserved**.
- **Hand-rolled ini editing rather than `configparser`**, which mangles Unreal's `+Key=` repeat
  syntax and `[/Script/Foo.Bar]` section names on write. Losing a user's settings while "adding"
  ours would be a bad trade.
- **Asserts its artifacts** — plugin descriptor, `.so` present, plugins enabled, and exactly
  **one** `GlobalDefaultGameMode` (two would mean a later one wins silently).
- Warns, but continues, when `EngineAssociation` is not 5.8 or when `Source/` exists (A2).

### The engine-version question, answered — 2026-08-03

**A project declaring an older engine opens in UE5.8 headless and unattended. No conversion
step is required to launch it.** Measured: a project with `EngineAssociation: "5.2"`, injected
and launched with `-game -RenderOffScreen -unattended`, loaded its map and initialised AirSim:

```
Waiting for mavlink vehicle...
WeatherActor_C /Game/Maps/TheirMap.TheirMap:PersistentLevel.WeatherActor_C_0
```

No conversion dialog, no refusal, no prompt. This was flagged as the likely dealbreaker for
bring-your-own-world — the concern being that UE's "this project was made with an older
version" dialog would block automation. It does not, under `-unattended`.

**What this does NOT prove, stated precisely:** the test project's assets were authored *by
5.8*; only the version *declaration* was changed. So the `EngineAssociation` mismatch is proven
harmless, but genuinely 5.2-era `.uasset` files loading in 5.8 is **not** proven. Those are
different claims and the second still needs a real old project. UE reads older package versions
by design (backward compatibility is the supported direction; *forward* is what breaks), so it
is likely — but "likely" is not "measured".

**Practical consequence:** a user downloads whatever version Fab offers and copies it across.
An editor pass on Windows/macOS is **optional**, and worth doing only to absorb first-run shader
compilation (the City Park seller quotes ~2.5 h) rather than because conversion is required.

**The one case that still needs Windows:** a project shipping its own `Source/` C++ is A2, and
that C++ must compile against UE5.8. `inject_airsim.py` detects this and warns rather than
pretending it is A1.

### Tested against a REAL Fab project — 2026-08-03. Both open threads closed.

**City Park Environment Collection** (SilverTm, free on Fab, 3.5 GB zip / 4.1 GB extracted),
downloaded on a non-Linux machine and copied across. It is **A1** — 2,364 zip entries and
**zero C++ source files** — so the no-compile path applies.

**1. The engine-version question is answered, and far more strongly than the synthetic test
managed. City Park declares `EngineAssociation: "4.24"` — a UE4 project from 2019.** It loaded
in UE5.8 headless with no conversion, no dialog, and no loader errors:

```
server version : 4        vehicles: ['PX4']
scene objects  : 856      park geometry: Landscape_0, TennisBenchHISMA, Bench03HISMA, ...
```

856 objects against 32 in the synthetic test, and camera frames show real trees, foliage and a
stone stairway. **A UE4→UE5 major-version jump loaded fine, so no Windows editor pass is needed
for conversion.** (The earlier synthetic test only changed a version *declaration*; this loaded
genuinely 7-year-old assets.)

**2. A gap in the mechanism, and it will affect every user world: THE DRONE SPAWNED
UNDERGROUND.** Reported `z = +8.25` in NED — positive is *down*, so 8.25 m below origin. The
first camera frame was the underside of the terrain with light bleeding through.

Cause: **the Showcase level contains no `PlayerStart` and no `TargetPoint`** — verified via
`simListSceneObjects`. AirSim therefore spawns at world origin, and City Park's ground sits
*above* origin. Lifting the vehicle with `simSetVehiclePose` confirmed it — the park rendered
correctly for the moment it was above ground, then gravity pulled it back under.

**This is not a City Park quirk; it is intrinsic to bring-your-own-world.** An arbitrary user
world has no obligation to put its ground at the origin or to ship a `PlayerStart`. Spawn
placement therefore belongs in the mechanism, not left to the world.

**Next on this thread:** give `inject_airsim.py` a spawn-position option that writes the
per-vehicle `X`/`Y`/`Z` into `settings.json` (AirSim supports it), and work out how to *find* a
sane spawn automatically — the landscape bounds are available over RPC. Requiring users to edit
their level to add a `PlayerStart` would defeat the point of the path.

### 3. "No conversion needed" needs qualifying — it LOADS correctly, it does not RENDER correctly

Frames captured from altitude show the park is really there — plaza, steps, mature trees, a
road, a pond — but **everything is hazy and blown out** (mean pixel 156–191 where ~110–140 is
normal exposure), with a cyan cast.

**A wrong hypothesis, recorded because the measurement is the useful part.** Upstream's
`unreal_custenv.md` step 7 warns of a "camera scene rendering bug" on UE5.3+, fixed by copying
`DefaultScalability.ini` (`r.DetailMode=2` at every quality level). `Blocks` ships one; City
Park did not; **`inject_airsim.py` was not copying it.** That was a genuine missing step and is
now fixed — but it did **not** fix the washout: re-measured means came back
156.4 / 182.9 / 176.1 / 191.1 against 156.5 / 182.8 / 175.9 / 191.0. Identical to three
significant figures. The step is still correct to apply; it just is not this bug.

**The likely actual cause, from the level's own actor list:**

```
Fog        : AtmosphericFog_1, ExponentialHeightFog_1
Atmosphere : 0   <- no SkyAtmosphere
Light      : 18  PostProcess: 4
```

**`AtmosphericFog` is the UE4 fog actor, deprecated in UE5 and superseded by `SkyAtmosphere`.**
This map carries the deprecated one with no replacement, and its four `PostProcessVolume`s hold
UE4-era settings. That is a very plausible source of a hazy, over-bright sky.

**So the earlier conclusion is right but incomplete, and the distinction matters:**

| claim | verdict |
|---|---|
| A UE4.24 project **loads and runs** in UE5.8 headless, no conversion | **true, proven** — 856 objects, AirSim up, world navigable |
| It **renders correctly** without conversion | **false for this project** — deprecated fog, UE4 post-process |

For a project whose whole point is *photorealism*, "loads" is not the bar. **An editor pass on
Windows/macOS is worth doing after all** — not to make it load, but to let UE replace deprecated
actors and rebuild lighting. That is a much smaller claim than "conversion is required to run",
and it is the one supported by evidence.

**Also worth saying plainly: City Park is a park, not a cityscape.** Paths, trees, playgrounds,
benches, a pond. There are no street canyons or building interiors. Fine for low-altitude
obstacle avoidance and visual SLAM over natural clutter; wrong if the goal is urban navigation.

### Why it does not look photorealistic — two real config gaps found, cause still open

Chasing the washed-out render turned up **two genuine gaps in `inject_airsim.py`**, both worth
having regardless of whether they explain the look:

1. **`DefaultScalability.ini` was not being copied** — upstream's step 7 fix for the UE5.3+
   "scene camera bug" (`r.DetailMode=2` at every quality level). Blocks ships one; a user
   project will not.
2. **`+TargetedRHIs=SF_VULKAN_SM6` was not being set, and this one is significant.** UE5's
   photorealism *is* Lumen and Nanite, and **both require Shader Model 6**. On Linux/Vulkan the
   engine falls back to SM5 unless the project asks for SM6. Measured: Blocks sets it and runs
   `rhifeaturelevel="SM6"`; City Park had no such line and came up `VULKAN_SM5` with *"Vulkan
   RayTracing disabled because SM6 shader platform is required."* Blocks also **removes** SM5
   (`-TargetedRHIs=SF_VULKAN_SM5`) — adding SM6 alone is not enough. Both lines now injected.

   **Consequence for earlier results:** Blocks has been SM6 all along, so `SIM-04`'s sensor-rate
   numbers were measured on the full renderer and remain valid.

**Neither fixed the appearance, and the measurements say so.** Frame means across four vantage
points, before → after scalability → after SM6:

```
156.5 / 182.8 / 175.9 / 191.0     (original)
156.4 / 182.9 / 176.1 / 191.1     (+ DefaultScalability.ini)
156.5 / 182.7 / 176.2 / 191.3     (+ SM6)
```

Identical to three significant figures. Both fixes are correct to keep; neither is this bug.

**Ruled out by measurement, not assumption:** the scalability fix; SM5-vs-SM6; a missing
`ExtendDefaultLuminanceRange` (neither project sets it); and missing baked lighting —
`Showcase_BuiltData.uasset` (8.4 MB) *is* shipped with the map.

**Still open.** Geometry and textures render correctly — trees, plaza steps, road and pond are
all clearly visible — so this is not a loading or asset problem. It is a **lighting/tonemapping**
problem. The remaining suspects, none confirmed: the map's **four `PostProcessVolume`s carrying
UE4-era settings**, the deprecated **`AtmosphericFog`** actor (UE5 replaced it with
`SkyAtmosphere`, and the level has no `SkyAtmosphere`), or baked lighting that is present but
version-stale for UE5.

### PROVED BY A SIDE-BY-SIDE: the world renders beautifully, AirSim's capture does not

The decisive test was to bypass AirSim entirely and take **Unreal's own** screenshot of the same
scene, from the same viewpoint, in the same process — triggered over RPC with
`simRunConsoleCommand("HighResShot 1920x1080")`, which goes through UE's normal render path
including tonemapping.

```
UE native capture : mean 172.9   std 41.4   min 28   max 255
AirSim capture    : mean ~176-191, washed out, cyan cast, flat
```

**The native screenshot is photorealistic**: green grass with cast shadows, a turquoise lake
with visible depth, a terracotta paved plaza and steps, trees with correct shadowing, the drone
hovering over the water. Saved as `out/citypark_UE_native.png`.

Same scene, same frame, same GPU, same process. **The only difference is which capture path
produced the pixels.** The environment was never the problem, and neither was the UE4 origin of
the assets — a conclusion that took three wrong hypotheses to reach and one direct comparison to
prove.

### ROOT CAUSE — it is the AirSim capture source, not the world

`Unreal/Plugins/AirSim/Source/PIPCamera.cpp:178`:

```cpp
if (image_type == Scene || image_type == Lighting)
    captures_[image_type]->CaptureSource = SCS_FinalToneCurveHDR;   // <-- HDR
else
    captures_[image_type]->CaptureSource = SCS_FinalColorLDR;
```

**The Scene camera captures `FinalToneCurveHDR`** — values after the tone curve but *before*
the final LDR/sRGB encode — and AirSim packs that into 8-bit RGB. That is a gamma-encoding
mismatch, not an exposure fault.

**It explains every observation, including the ones that refuted my earlier hypotheses:**

- **Why nothing in the world mattered.** Six interventions — `DefaultScalability.ini`, SM5→SM6,
  the UE4→UE5 package conversion, and replacing `AtmosphericFog` with `SkyAtmosphere` — all
  landed *upstream* of an encoding fault that happens afterward. Frame means stayed within
  ±0.7 across all six.
- **Why Blocks looks fine.** Grey boxes are low-dynamic-range, so the mis-encode barely shows.
  A bright outdoor HDR scene makes it glaring.
- **The histogram:** `min=13 max=251`, **0% saturated**. Nothing is clipped — the range is
  simply distributed wrongly, which is a gamma signature, not an overexposure one.

### The plan to fix it, and an honest correction to the confidence above

**Written as `patches/cosys-airsim/0004-scene-capture-ldr.patch` but NOT yet validated.**

| # | step | status |
|---|---|---|
| 1 | Characterise the fault quantitatively | **abandoned — kept getting confounded** |
| 2 | Write the one-line patch (`SCS_FinalToneCurveHDR` → `SCS_FinalColorLDR`) | done |
| 3 | Rebuild the plugin inside `Blocks`, re-inject, capture, compare visually | **plugin BUILT and running; comparison BLOCKED** |
| 4 | Decide the HDR-vs-LDR policy and record it | after 3 |

**Step 1 was abandoned deliberately, and that is worth recording.** Four attempts to build a
controlled A/B each acquired a new confound: comparing different viewpoints (onboard camera vs
chase camera); the vehicle falling between the two captures because `simSetVehiclePose` does
not hold it; `ViewMode: Fpv` not matching `front_center`; and the native screenshot being
letterboxed, which skews every percentile. Even with `simPause` freezing the frame to 0.000 m
drift, correlation between the two paths was 0.35 — i.e. still not the same view.

Two post-hoc corrections also failed: applying an sRGB **encode** made contrast worse
(std 39.9 → 11.4), and a **decode** overshot (std → 57.0 against a 36.8 reference). Neither is
evidence about the true cause, because the images being compared were not the same frame.

**So the earlier claim that this is "a gamma mis-encode with a one-line fix" is not established.**
What *is* established: AirSim's Scene capture of this world looks visibly worse than Unreal's own
render of the same world, and six world-side interventions changed the AirSim output not at all —
which places the fault downstream of the world. The capture-source asymmetry at `:178` is the
obvious candidate, and building it is a cheaper way to find out than more measurement gymnastics.

**It is also a decision, not purely a fix.** HDR capture is arguably right for perception work
that wants dynamic range. What is not defensible is packing an HDR buffer into 8 bits, which
both discards range and mis-encodes it — if HDR is wanted, the right form is float output
(`pixels_as_float`), not `uint8`.

**The one-line change** — use `SCS_FinalColorLDR` for `Scene` as every other image type already
does.

### Step 3 result: the patch builds and runs; evaluating it is blocked on spawn placement

`Blocks` was copied to a writable location (**`vendor/` verified pristine, 0 modifications**),
patched, and rebuilt with UnrealBuildTool:

```
[79/81] Link libUnrealEditor-AirSim.so
Result: Succeeded          70.28 s
```

The rebuilt plugin was injected into City Park via `inject_airsim.py --plugin ... --force`
(which correctly moved the previous one aside to `AirSim.bak.<ts>`), and the sim came up with
AirSim serving. **So the patch is real and deployable.**

**What could not be done: a clean before/after image.** Repeated attempts produced frames of
the underside of the terrain, because of the spawn problem already recorded above — City Park's
ground sits above world origin, its height varies across the map, and `simSetVehiclePose` does
not hold the vehicle against gravity. Freezing with `simPause` fixes the falling but not the
placement: z = −9 m was still below the surface at that location.

### The LDR patch is DEPLOYED and does NOT fix the washout — hypothesis refuted

The rebuilt plugin is confirmed in use: the injected `.so` md5 matches the LDR rebuild
(`1599713e…`) and differs from the unpatched vendor build (`2122e037…`).

With it running, a clean capture of the treeline — no `simPause`, vehicle held above terrain by
re-asserting its pose — still reads **mean 188.8**, indistinguishable from the pre-patch
captures. **`SCS_FinalToneCurveHDR` → `SCS_FinalColorLDR` is not the cause.**

That is a clean negative result, and it retires the hypothesis this whole thread was built on.
The capture-source asymmetry at `PIPCamera.cpp:178` is real but is not what makes AirSim's
imagery look worse than Unreal's own render.

**What survives:** the AirSim capture path still differs visibly from UE's native render of the
same world, which the side-by-side established. The mechanism is now **unknown**, and the
candidates that remain are the ones a capture source does not cover — the `SceneCaptureComponent2D`
having its own `PostProcessSettings` and `ShowFlags` independent of the world's post-process
volumes, its own exposure state, and a render target whose format/sRGB flag may not match what
AirSim assumes when packing bytes.

**Do not chase these without fixing spawn placement first.** Three separate investigations here
were confounded by the camera being buried in terrain, and a fourth by `simPause` returning
stale frames.

### The "pavement border" in the captures — explained, and a methodology bug found

Several captures showed a concrete-block border framing a blurred centre, as if the image were
matted. Two separate causes, and neither is a rendering defect:

**1. The camera was inside geometry.** The blocks are the material of whatever surface the
camera is embedded in, seen at point-blank range with depth-of-field blur. Confirmed by
elimination: at 250 m in open air the border is **completely absent**; every frame that showed
it was taken at an altitude below City Park's terrain surface. It is the spawn problem again,
wearing a different disguise.

**2. `simPause` makes `simGetImages` return a STALE FRAME.** Proven accidentally: three captures
at 300 m, 120 m and 9 m altitude returned border/centre means of 137.4/206.7, 102.6/206.7 and
102.6/206.7 — **byte-identical for the last two at completely different positions**. Pausing
stops the scene capture re-rendering, so the RPC hands back the previous frame.

**This invalidates part of the earlier investigation.** The `simPause`-based A/B that produced a
0.35 correlation was comparing a fresh native screenshot against a stale AirSim frame, so that
number means nothing. `simPause` was introduced to stop the vehicle falling between captures;
it solves that and silently breaks the capture instead.

**Rule for any future capture work here: never `simPause` before `simGetImages`.** Hold the
vehicle another way — or better, fix the spawn so it does not need holding.

**So the honest dependency is the other way round from how this was sequenced.** The capture
fix cannot be evaluated until the drone can be *reliably placed somewhere with a view* — which
is the spawn-position work already filed above as the next A1 task. Measurements taken before
that are comparing whatever the camera happened to be buried in.

**Numbers gathered, and why they are not yet conclusive:** the LDR capture read mean 76.5 /
std 43.6 / max 229 against the HDR path's 176.0 / 39.9 / 255 — consistent with less clipping and
a darker, more contrasty image, which is the expected direction. But the two frames show
different content, so this is a hint, not a result. It is a vendored C++ change, so it needs a recorded patch plus a plugin rebuild, and it is
**a decision rather than an obvious win**: HDR capture is arguably the *right* choice for some
perception work (tone-mapped LDR discards dynamic range that HDR-aware pipelines may want).
What is not defensible is the current state, where the HDR buffer is silently packed into 8 bits.

**Everything below remains true and worth keeping** — the conversion, SM6 and scalability fixes
are all correct — they simply were not this bug.

**Practical position:** all three of those are exactly what an editor conversion pass fixes —
UE offers to replace deprecated actors and rebuild lighting on open. So the earlier
qualification stands and is now better evidenced: **a UE4 project loads and runs headless without conversion.** Converting it is
still worth doing for correctness — and **it can be done entirely on Linux**, headless, with the
engine already in the `drone-sim/unreal:ue5.8` image:
`UnrealEditor-Cmd -run=ResavePackages -IGNORECHANGELIST`
upgraded all 11 packages from UE version 518 (UE4.24) to 1018 (UE5.8) in ~2 minutes, and a
Python commandlet swapped the deprecated fog actor. **No Windows machine is required for any of
it.** The `-IGNORECHANGELIST` flag is essential: `dev-slim` reports `BuiltFromCL: 0`, so the
commandlet's default filter considers every package newer than the editor and skips them all.

**Housekeeping:** the 3.5 GB zip landed in `assets/`, which was **not gitignored** — a stray
`git add -A` would have tried to commit it. `/assets/` is ignored now, and the extracted world
lives on the 7 TB drive under the mirrored project path per the repo's storage rule.

**Why not the alternative** — having the user drop a *level* into our `Blocks` project — even
though it looks simpler: a `.umap` carries path-encoded references to its materials, meshes and
blueprints, so moving one between projects means UE's editor **Migrate** dependency walk. That
is a GUI operation on the user's machine, and getting it wrong yields a map that loads with
everything silently missing. It does not remove the hard part; it relocates it onto the user
with worse tools. Note that this option is a *subset* of A — building A gets it nearly free.

### Actors work in the user's project. Three paths, one caveat

| path | needs project C++? | provides |
|---|---|---|
| **Plugin RPC API** | **no** — works in any project | `simSpawnObject`, `simDestroyObject`, `simSetObjectPose`, `simSetObjectScale`, `simGetObjectPose`, `simListSceneObjects` |
| **`DynamicObjects` Blueprints** | mostly no | `GroupedAI` (human_ai, controller, spawner, target points, animations), spline animations, conveyor belts |
| **`DynamicObjects` C++** (4 files) | **yes** | `-startSeed` / `-spawnAI` / `-isStatic` / `-startPoint`, random prop spawning |

**Caveat, measured rather than assumed:** `strings` across the `DynamicObjects` uassets finds
`RandomPropSpawner` **0** times but `LaunchParameterHelper` **2** times (control:
`GroupedAIController` 14, `Character` 114 — the method works). So at least one Blueprint *does*
depend on the C++. An A1 project either copies in those four small files — which means adding a
`Source/` module and becoming A2 — or accepts one broken asset reference. **The seeded
determinism sits on the C++ side of that line**, which matters because the gate wants it.

### Acceptance

1. A user-supplied `.uproject` (A1) is loaded by `sim_up.sh` **without editing the repo** —
   pointed at by path/parameter — and the drone flies in it.
2. ✅ **DONE 2026-08-19 — passes against CitySample, and the rates are the finding.**
   Every check passed on values rather than topic presence: RGB carries 221 distinct byte
   values (real imagery, not a blank frame), depth is 91% bounded over 0.26–725 m, 1499/1500
   sampled LiDAR points are non-zero, IMU reads **9.807 m/s²** at rest, `camera_info`'s
   frame_id resolves in `tf_static`, and `/clock` advanced 14.92 s over 15 s wall.

   **Perception rates drop by about two thirds under real scene load**, which is exactly why
   this criterion says *re-measured* — every rate this project quotes came from an empty grey
   box:

   | sensor | Blocks | CitySample |
   |---|---|---|
   | RGB | 31.2 Hz | **10.6 Hz** |
   | Depth | 29.6 Hz | **10.5 Hz** |
   | GPU-LiDAR | 17.4 Hz | **5.5 Hz** |
   | IMU | 366 Hz / 311 distinct | 333 Hz / ~307 distinct |

   Still well above the 2 Hz streaming floor `docs/conventions.md` cares about, but anyone
   planning vision work at 30 Hz should be told 10 Hz. IMU is unaffected.
3. Actors are present and moving, and the cameras see them.
4. ⏸️ **PARKED 2026-08-19 by the owner.** A bundled **example world** so the simulator is
   useful out of the box (see below). Independent of the mechanism this ticket is about --
   the pipeline accepts a user's world today -- and nobody has started it. Re-open when the
   out-of-the-box experience matters; until then Blocks is the bundled world.
5. The steps a user must perform on a non-Linux machine are **documented**, not folklore.

### The bundled example world

The CC0 route from the first survey stays — **demoted from "the answer" to "the default"**, so
the thing works with no downloads or accounts. Poly Haven (**521 CC0 models**) + ambientCG
(**2,876 CC0 assets**), both plain HTTPS with no auth, and headless glTF import was verified in
the pinned image: `Success - 0 error(s)`, 5 uassets on disk from a 4.79 MB source. It yields a
natural/cluttered-outdoor scene, not a city — acceptable for a default.

### Still unknown, and each wants an experiment rather than a document

- ~~**Can a UE 5.3-era project be converted to 5.8 headlessly?**~~ ✅ **Answered above** —
  `UnrealEditor-Cmd -run=ResavePackages -IGNORECHANGELIST` upgraded all 11 of City Park's
  packages from UE version 518 (UE4.24) to 1018 (UE5.8) in ~2 minutes, on Linux. No editor pass
  on the user's machine is required.
- ~~**Does the prebuilt plugin drop cleanly into a foreign project**, or does UBT insist on
  rebuilding?~~ ✅ **Answered above** — it drops in, for an A1 project. `inject_airsim.py`
  refuses the source-only copy precisely so that a silent UBT rebuild cannot happen.
- **Rendering cost is entirely unmeasured.** Re-measure per world; a heavy user world may not
  hold it.
  **Partly answered 2026-08-03** — the image-quality settings were priced on the real ROS 2
  graph (two cameras + GPU-LiDAR, Blocks, `scripts/measure_sensor_rates.sh`):

  | config | RGB | depth | LiDAR | IMU |
  |---|---|---|---|---|
  | stock settings | 18.7 Hz | 18.1 Hz | 10.0 Hz | 333 Hz |
  | + Lumen GI/reflections | 17.3 Hz | 16.8 Hz | 9.9 Hz | 333 Hz |
  | + `ForceUpdate` | 17.1 Hz | 16.6 Hz | 9.0 Hz | 333 Hz |

  Lumen costs ~7% of RGB; `ForceUpdate` costs ~1% more on RGB but ~9% on LiDAR. Total ~8.6%
  RGB and ~10% LiDAR for the image quality — an acceptable trade, and **the frame rate is
  capped by the launch file, not by these settings**: `perception.launch.py` pins
  `update_airsim_img_response_every_n_sec = 0.05` (20 Hz) and `update_gpulidar_every_n_sec
  = 0.1` (10 Hz), so 18.7 Hz is 94% of its ceiling and the LiDAR sits exactly on target.

- **CORRECTION — the "31 Hz RGB / 29.6 Hz depth / 17.4 Hz LiDAR" figure is retired.** It does
  not reproduce: stock settings on the same grey-box world now measure 18.7 / 18.1 / 10.0 Hz.
  It predates `perception.launch.py`, i.e. it was the free-running rate before the five
  timer periods were pinned — and that same launch file records the measured Scene+Depth RPC
  ceiling as **~21.7 Hz**, so 31 Hz was never a sustainable Scene+Depth rate. The LiDAR figure
  is the clearest tell: 17.4 Hz from a sensor configured `RotationsPerSecond: 10` was reporting
  poll rate, not data rate. Nothing regressed; the old number was measuring the wrong thing.
- **The ~57-minute segfault** is uncharacterised. **Corrected 2026-08-03:** an earlier version
  of this line claimed it "gets more likely with more actors". That claim has no measurement
  behind it and is withdrawn — it was observed **once**, before any actor work existed.

**Blocks:** `SIM-07` — a flight gate is worth more against a real world than against grey boxes.

### `SIM-12` — the capture is noisier than Unreal's own render (deferred)

**Status:** `todo` · **Deferred 2026-08-03**, deliberately: the tone problem it was entangled
with is solved and verified, and this residue does not block building the simulator.

AirSim's `simGetImages` carries visibly more high-frequency speckle and colour fringing on
foliage than Unreal's `HighResShot` of the identical view. `"ForceUpdate": true` (now shipped in
`sim/ue5/settings.json`) removes the Lumen-attributable part — measured −13.9% at 1080p, and a
Lumen-off control confirms it is specifically denoising Lumen's stochastic GI sampling.

**What is left is not trustworthy as a number.** A residual of ~17.6 vs native ~7.0 survives
every stock lever, and — the important detail — **is not meaningfully reduced by 2× supersampling**
(−3.5% for 2.3× the frame-rate cost). Genuine geometric edge aliasing would have collapsed under
a box filter. That points at a large part of the gap being **native's TSR softening the
reference** rather than AirSim adding noise: the metric used, `|image − median3|`, cannot
distinguish speckle from sharpness, and the native frame is measurably blurrier.

**So the first task here is a better metric, not a better fix**: match blur before comparing, or
score chroma against a luma-preserving baseline. Only then is "how much noisier" a real question.

Rejected already, with numbers (`out/noise-exp/`, `scripts/noise_experiment.py`):
- `r.AntiAliasingMethod 1` (FXAA) — AirSim's own noise went *up* 2%. Its better-looking *ratio*
  was an artifact of degrading the native reference too (hf 7.04 → 10.36). **Ratios are only
  meaningful when the denominator holds still.**
- 2× supersample + downsample — 2.3× the frame-rate cost for 3.5%.

Untried, and cheap: TSR/TAA cvars (`r.TSR.History.*`, `r.TemporalAACurrentFrameWeight`) over
`simRunConsoleCommand`; a longer settle before capture so accumulation converges further; and
whether the residual even matters to the consumers — feature trackers and VLMs may be entirely
indifferent to it, which would close this as won't-fix rather than as a fix.

**Blocks:** nothing.

### Filed late — the capture measurement harness (`SIM-11`/`SIM-12` tooling)

**This should have been a TODO before it was built, and was not.** Recording it now rather than
leaving it undocumented. Eight artifacts, all reusable, all in the repo:

| artifact | what it is for |
|---|---|
| `docker/airsim-client.Dockerfile` | pinned AirSim RPC client, replacing throwaway `pip install`s |
| `scripts/_capture_client.py` | single capture; encodes *never `simPause`* and *hold pose by re-assertion* |
| `scripts/capture_experiment.py` | settings variants as a factorial, one simulator run per cell |
| `scripts/capture_pose_sweep.py` | many poses in ONE run (pose is free over RPC; settings are not) |
| `scripts/capture_vs_native.py` + `_capture_paired.py` | AirSim vs Unreal `HighResShot`, same actor, same frame |
| `scripts/compare_vs_native.py` | scores the pairs; crops `HighResShot`'s letterbox first |
| `scripts/noise_experiment.py` + `_capture_noise.py` + `noise_compare.py` | prices anti-aliasing levers, measures capture rate |
| `scripts/measure_sensor_rates.sh` | sensor rates across image-quality configs on the real graph |
| `scripts/_check_channel_order.py` | asserts the raw buffer is RGB against AirSim's own PNG encoder |

`docker/airsim-client.Dockerfile` pins `msgpack-rpc-python==0.4.1`, `tornado<5`,
`numpy==1.26.4`, `opencv-python-headless==4.10.0.84` — the first two because msgpack-rpc-python
is unmaintained and tornado ≥ 5 breaks its IOLoop usage.

---

## `SIM-13` — operator-supplied spawn coordinates

**Status:** ✅ **done 2026-08-03**, merged in PR 33 · **Scoped
down deliberately:** automatic derivation is deferred to `SIM-14`. Ship the manual coordinate
first — it unblocks everything `SIM-14` would, at a fraction of the cost, and the operator
already knows where their own world is usable.

**The change.** Let the operator pass a spawn position **when starting the simulator**:

```
scripts/sim_up.sh --spawn X,Y,Z[,YAW]        # or: SPAWN=X,Y,Z ./scripts/sim_up.sh
```

It writes vehicle-level `X`/`Y`/`Z`/`Yaw` (`AirSimSettings.hpp:1061-1062`,
`createVectorSetting`/`createRotationSetting`) into a **run-time copy** of `settings.json`, not
into the committed one — spawn is per-world and per-run, so baking it into a reviewed repo
artifact would be wrong.

**Why this shape.** Two footguns must be handled loudly or the feature is worse than nothing:
- **`Z` is NED — negative is UP.** An operator who types `10` expecting 10 m altitude gets 10 m
  *underground*, which is the exact failure this task exists to fix.
- **Silent no-ops.** A malformed `--spawn` must abort, never fall through to origin.

**Acceptance:**

1. ✅ `--spawn 50,-30,-10,315` places the vehicle at exactly that X/Y —
   `simGetObjectPose("PX4")` returns `(50.0, -30.0, …)`.
2. ✅ **The pose holds without `simSetVehiclePose` re-assertion** — measured **drift 0.000 m
   over 6 s unheld**. This retires the holding-loop workaround, and was the criterion that
   mattered.
3. ✅ Malformed input fails with a message naming the problem and the stack does not start —
   `1,2` / `a,b,c` / `1,2,nan` / positive `Z` unacknowledged all exit 1 with no container
   created.
4. ✅ The committed `sim/ue5/settings.json` is byte-identical after a spawn run (md5 checked).
5. ✅ 25 off-target unit tests (`tests/test_apply_spawn.py`).
6. ⚠️ **Dropped as written.** The original criterion was "`min(depth) > 1.0 m` at spawn". It
   cannot distinguish *buried in terrain* from *legitimately landed on grass* — a landed
   drone's forward camera always sees near ground. Replaced by the judgement in `SIM-14`, which
   is where automatic siting belongs.

**Status: the mechanism is done and verified; picking a good coordinate is the operator's job
(and `SIM-14`'s).**

### Two findings from verifying it

**1. AirSim's NED frame is anchored at the SPAWN point, not at world origin.** So
`simGetVehiclePose` after a spawn reads *displacement since spawn*, not world position — it
returned `(0, 0, 25.9)` while the vehicle was demonstrably at world `(50, -30, 15.9)`. Use
**`simGetObjectPose("PX4")` for world coordinates**; reading the wrong one makes a working
spawn look like it was ignored, which is exactly how the first verification run was misread.

**2. A spawn Z is a RELEASE height, not a resting height.** The vehicle falls to whatever is
below. At City Park `(50, -30)` the terrain surface is world **Z ≈ +15.9**, so releasing from
`-10` drops it 25.9 m — and it lands in dense undergrowth (32% of the depth frame under 0.5 m;
releasing from just above ground instead gave 100% under 0.5 m, i.e. fully embedded). The
coordinate is bad, not the mechanism: that XY is scrub on a slope. This is the concrete
argument for `SIM-14`.

**Not a bug — a fuse-overlayfs constraint worth remembering.** The generated settings file
cannot live in `/tmp`: it is on the container's fuse-overlayfs and a read-only bind mount from
there is refused (`remount-ro …: operation not permitted`). It is written to
`sim/ue5/.settings.run.json` (gitignored) instead, beside the source, which is a host bind
mount and mounts identically.

**Blocks:** the rest of `SIM-11` (dynamic actors, `-startSeed`) — unblocked for any world where
the operator knows a good coordinate.

---

## `SIM-14` — automatic spawn derivation (deferred)

**Status:** `backlog` · **Deferred 2026-08-03** in favour of `SIM-13`'s manual coordinate.

**The change.** Derive a sane spawn from the world's own geometry so a user pointing the
simulator at an unfamiliar world needs no coordinates at all.

**`SIM-13` handed this a working probe, for free.** Verifying the manual spawn established that
**spawn-and-settle IS a ground-height measurement**: release the vehicle high at some `(X, Y)`,
let it fall, and read `simGetObjectPose("PX4")` — the resting Z is the terrain surface at that
XY, to within the vehicle's own height. That worked first time at City Park `(50, -30)` and
returned `Z ≈ +15.9`. It needs **no plugin change and no geometry API** — only settings plus
RPC, which was the open question this task was blocked on.

So the shape of `SIM-14` is now concrete rather than speculative:

1. Probe a coarse grid of `(X, Y)` by spawn-and-settle, recording resting Z per cell.
2. Score each cell for *openness*, not just for ground height — the `SIM-13` run landed exactly
   on its commanded XY and was still useless, because it was scrub on a slope. A depth frame at
   the resting pose gives this directly: `frac(depth < 0.5 m)` was **0.32** in undergrowth and
   **1.00** fully embedded, against a clear view where it should be near zero.
3. Pick the best cell and write it as the spawn.

Cost: one simulator start per probe unless several vehicles can be spawned at once — worth
checking, since `settings.json` supports multiple vehicles and that would turn a serial sweep
into a single run.

**Why.** An arbitrary world has no obligation to put usable ground at the origin or to ship a
`PlayerStart`. City Park has neither, so AirSim falls back to origin and the drone spawns **inside
the terrain**. This is intrinsic to the bring-your-own-world path, not a City Park quirk, and it
is the single most expensive defect this project has hit: **four separate investigations were
confounded by it** — three by the camera being buried, one by the `simPause` workaround adopted
to stop the vehicle falling. Every image measurement taken in a user world is suspect until it is
fixed, and the working altitude currently in use (`z = −10`) was found by sweeping, not derived.

Requiring users to add a `PlayerStart` to their level would defeat the point of the path.

**Acceptance — all four, or it is not done:**

1. `inject_airsim.py --spawn auto` writes a finite `X`/`Y`/`Z` into `settings.json` for a world
   it has never seen, **without** the operator supplying coordinates.
2. On City Park, the vehicle spawns **above** the terrain: a `simGetImages` frame at spawn shows
   no depth-of-field concrete border, and `min(depth) > 1.0 m` (i.e. nothing is point-blank).
3. **The pose is stable without `simSetVehiclePose` re-assertion** — the drone rests on ground
   rather than falling, so captures no longer need a holding loop. This is the acceptance
   criterion that retires the workaround.
4. `scripts/verify_sensors.py` passes against City Park with rates re-measured, and the
   numbers recorded here.

**Verification.** `scripts/capture_pose_sweep.py` against the derived spawn (contrast should be
near its peak, not on the buried-camera shoulder), plus the sensor verifier above. Both already
exist.

**Open question to answer first, cheaply:** what does AirSim actually expose over RPC for world
geometry? `simListSceneObjects` is known to return the landscape; whether bounds/height are
reachable without a plugin change decides between a geometric derivation and a
raycast/probe-based one. **The binary stays stock** — if this cannot be done from settings + RPC,
say so rather than patching the plugin.

**Blocks:** nothing directly — `SIM-13`'s manual coordinate unblocks the work this would have.
Its value is that a user pointing the simulator at an unfamiliar world needs no coordinates at
all.

---

## `SIM-15` — the navigation command interface, confirmed end to end

**Status:** ✅ **done 2026-08-03** — all five capabilities confirmed by measurement, merged in
PR 33 · **SITL only — nothing real is armed or flown.**

**Why this comes before navigation code.** Anything built on this simulator will sit on top of
a command interface that had only ever been exercised in one shape: `TrajectorySetpoint.position`
on a seeded square. Before any client starts issuing commands, each command *kind* must be
shown to move the actual aircraft — because the failure mode is not a crash, it is a client
that emits setpoints PX4 quietly ignores while the flight looks "fine".

**The five capabilities to confirm, each by measurement rather than by topic presence:**

| # | capability | mechanism | state |
|---|---|---|---|
| 1 | local waypoint | `TrajectorySetpoint.position` + `OffboardControlMode.position` | ✅ proven — 4/4 waypoints, max error 0.79 m (`SIM-03`) |
| 2 | **GPS waypoint** | `VehicleCommand` `VEHICLE_CMD_DO_REPOSITION` (192) — lat/lon/alt in params 5/6/7 | ❓ **never exercised** |
| 3 | velocity | `TrajectorySetpoint.velocity` with `position = NaN` + `OffboardControlMode.velocity` | ❓ never exercised |
| 4 | sensors in | camera, depth, GPU-LiDAR, GPS, IMU, mag, odom | ✅ all publish and pass value checks (2026-08-03) |
| 5 | all of it over ROS 2 | `px4_msgs` over uXRCE-DDS + `airsim_node` | ✅ for 1 and 4; 2 and 3 unproven |

**The finding that shapes this: there is NO global setpoint message.** `GotoSetpoint` is local
NED (`position # [m] NED local world frame`) and `VehicleGlobalPosition` is an *estimate output*,
not a command. So a GPS waypoint cannot be streamed the way a local one is — it goes as a
**one-shot `VehicleCommand`**, and PX4 executes it in its own navigation mode rather than in
offboard. **That is an architectural difference, not a detail**: offboard streaming and
`DO_REPOSITION` are different control paths with different failsafes, and a planner cannot mix
them casually. Confirming this is the main point of the task.

**Acceptance — each proven by the vehicle MOVING, not by a publisher existing:**

1. **Local waypoint:** commanded a position, reaches it within 1.0 m and holds.
2. **GPS waypoint:** given a lat/lon ~30 m away, `VehicleGlobalPosition` converges to within
   ~2 m of the commanded point, and the *local* position moves consistently with it.
3. **Velocity:** commanded 2 m/s on one axis, measured velocity matches within 0.5 m/s for
   ≥3 s **and** position integrates in the right direction — velocity alone can be satisfied by
   a stationary vehicle reporting noise, so both are required.
4. **Sensors:** `scripts/verify_sensors.py` passes (already automated).
5. **Every command and reading crosses the ROS 2 graph** — no MAVLink shortcut, no RPC.
   Recorded as an MCAP bag so the evidence is reviewable rather than asserted.

**Verification.** One script, `scripts/verify_nav_interface.py`, run against a `sim_up.sh`
stack; each capability isolated so a failure names which one. Rejections and timeouts are
failures, not warnings.

**Known risk to check while doing it:** mode transitions. `DO_REPOSITION` requires PX4 to be in
a nav mode that accepts it, while offboard streaming requires `OFFBOARD` — so the script must
leave the vehicle in a defined mode between checks or the second check inherits the first's
state and fails for the wrong reason.

**Blocks:** everything anyone builds on this simulator — a planner, a language-driven client,
the eval harness — all of it emits through this interface.


---

## `SIM-16` — an example mission: fly a circuit of the park over ROS 2, recorded

**Status:** ✅ **done 2026-08-03** — waypoint + smooth-orbit modes, recorded to the gate's
artifact layout with video and ground-track plot, merged in PR 33 · **SITL only.**

**The change.** A runnable example that flies the drone a closed circuit of a world using
**only** the ROS 2 interface, and records the run in the **same artifact layout the flight
gate writes**, so a demo run and a gate run are directly comparable.

**Why.** `SIM-15` confirmed the command interface one capability at a time, in isolation. Nothing
yet shows the interface driving a *whole mission* — takeoff, a multi-leg route, yaw control,
return, land — with the perception graph running alongside and the whole thing captured. That is
also the first artifact that makes the simulator demonstrable to someone who is not reading
logs.

**Deliberately an example, not a planner.** It flies a fixed geometric circuit. No obstacle
avoidance, no perception in the loop — those are `SIM-11` actors and the planner work. Its job is
to be the reference for *how you drive this vehicle from ROS 2*, short enough to read in one sitting.

**Artifact layout — matches `run_gate.py`, which writes `out/<name>-seed<N>/`:**

```
out/park-tour-<UTC timestamp>/
  park-tour_0.mcap     all /fmu/* + /airsim_node/* + /tf + /clock
  metadata.yaml        ros2 bag's own
  summary.json         waypoints, per-leg error, verdict, versions
  mission.log          the node's stdout
```

**Acceptance:**

1. Completes a closed circuit and lands, **using only ROS 2** — no RPC, no MAVLink.
2. Every leg reaches its waypoint within tolerance; worst-case error recorded, not just the mean.
3. The MCAP contains imagery **and** `/fmu/*` for the whole run — replayable evidence.
4. `summary.json` carries a machine-readable verdict, matching the gate's shape.
5. **Verified in Blocks first**, then run in City Park. Blocks is the known-good control: if the
   park run fails, that ordering says whether it is the mission or the world.

**Known risk.** City Park's ground at the surveyed spawn is scrub on a slope, and the vehicle
rests embedded there (`SIM-13`). Whether PX4 will arm from that pose is **unverified** — if it does
not, the mission is fine and the spawn needs `SIM-14`. Test in Blocks first precisely so that
distinction stays visible.

**Extended 2026-08-03 — a smooth orbit, and the path visualised.** The first implementation flew
discrete corners and *stopped* at each (arrival required speed < 0.7 m/s), which is correct for a
waypoint test and looks terrible as a demo: accelerate, brake, rotate, repeat. Added a
**`mode:=circle`** that streams a continuously moving setpoint around a parametric circle with
**velocity feed-forward**, so PX4 tracks a smooth arc instead of chasing a stationary target.

Note this uses position **and** velocity together, which is *not* the same as the pure-velocity
case: with both finite and both flags set, velocity is a feed-forward term. The "position must be
NaN" rule applies only when commanding velocity alone.

Also produces, from the bag rather than live:
- `path.png` — the flown ground track against the commanded circle, plus altitude and speed traces
- `rosgraph.png` — the ROS 2 node/topic graph (headless, via graphviz — `rqt_graph` needs a GUI)


---

## `SIM-17` — 1080p60 video via Pixel Streaming (NVENC), off the perception path

**Status:** 🚫 `blocked` · **Planned and blocked the same day, 2026-08-04**

> **BLOCKED — NVENC cannot open an encode session on driver 610.43.03.** UE 5.8's only
> NVIDIA encoder backend is NVENC, so PixelStreaming2 would fall back to *software* VP8,
> which is CPU-bound **and** needs frames in system memory — reintroducing the readback
> this task exists to remove. Evidence, ruled-out causes and options:
> [`nvenc-driver-blocker.md`](nvenc-driver-blocker.md). Resolving it is an **owner
> decision** (host driver rebase).
>
> **Interim:** 960×540 at ~14 Hz — measured, works today, ~3× smoother than 1080p's 4.69 Hz.

**The problem, measured.** Every capture route AirSim offers goes through
`RenderRequest::getScreenshot`, which waits for the next rendered frame and then does a
**blocking GPU→CPU readback**. Measured cost is ~**71 ms fixed** plus ~5 ms/MB:

| capture | data | time | rate |
|---|---|---|---|
| 960×540 | 1.56 MB | 71.1 ms | 14.1 Hz |
| 1920×1080 | 6.22 MB | 96.9 ms | 10.3 Hz |

4× the data costs only 26 ms more, so this is **latency-bound, not bandwidth-bound** — the
ceiling is ~13–14 Hz at *any* resolution. Through the ROS 2 wrapper and rosbag it fell to
**4.69 Hz**. Real-time factor stayed 1.0 throughout, so the engine is not the limit; the round
trip is.

**AirSim's built-in `startRecording()` does not help** — `FRecordingThread::Run()`
(`Recording/RecordingThread.cpp:124`) calls the same `getImages()` path. It removes the RPC and
rosbag hops, not the stall. Checked before testing, which saved the experiment.

**The change.** Use **`PixelStreaming2`** (present in this engine build) to encode the viewport
with **NVENC on the 3080**. Frames never cross PCIe uncompressed, so the readback disappears and
60 fps becomes reachable.

**The trick that makes the chase view streamable:** Pixel Streaming encodes the *viewport*, not
an arbitrary `PIPCamera`. But `SimModeBase.cpp:2120` attaches the viewport to the camera named
**`"fpv"`** — so naming the chase camera `fpv` and setting `ViewMode: "Fpv"` puts the chase view
on the viewport, which is what gets encoded. Same discovery that made the vs-native comparison
possible in `SIM-11`.

**This keeps the two paths separate, which is the real point.** Perception keeps 640×480 raw in
ROS 2 at ~20 Hz, undisturbed and in the bag. Video becomes a GPU-side concern that never touches
DDS. Pushing a presentation artifact down a perception path is what cost the frame rate.

**Acceptance:**

1. The simulator starts headless (`-RenderOffScreen`) with PixelStreaming2 loaded and **NVENC
   initialised** — confirmed in the log, not assumed.
2. A recorded file at **1920×1080, ≥30 fps sustained** (60 preferred), of the chase view.
3. **Perception is unaffected**: `verify_sensors.py` still passes and RGB still measures
   ~17–20 Hz *while streaming*. If video costs perception, the design has failed.
4. Output is **H.264 yuv420p +faststart** — playable on a phone. (`mp4v` from `cv2` is MPEG-4
   Part 2 and renders black on most phones; this cost a delivery already.)
5. Reproducible from a script, not a sequence of manual steps.

**Risks, stated up front:**

- **Headless viewport.** Pixel Streaming is designed for headless cloud rendering, so this
  *should* work with `-RenderOffScreen`, but it is unverified here.
- **Consuming the stream is the hard part.** WebRTC needs a signalling server and a client. A
  browser is not available headless; the candidates are the bundled signalling server plus a
  gstreamer/`webrtcbin` sink, or `PixelStreamingPlayer`.
- **New dependency.** A signalling server is Node.js infrastructure the stack does not currently
  carry, which works against the "reproducible as Docker" goal. It must end up in a Dockerfile,
  not in someone's shell history.

**Go/no-go spike first:** get the plugin to load headless and NVENC to initialise. If that
fails, the remaining honest options are 960×540 at 14 Hz, or interpolating frames and labelling
them as synthesised.

## `SIM-18` — collapse the project onto one simulator

**Status:** ✅ **`done` (2026-08-04)** — **filed retroactively.** The plan-first rule says a
non-trivial change is written down before it is built; this one was requested and executed
in a single session, so the entry is the record rather than the plan. Saying so is the point:
an undocumented exception silently becomes the norm.
Evidence: [`../worklog/2026-08-04-one-simulator.md`](worklog/2026-08-04-one-simulator.md)
([HTML](worklog/html/2026-08-04-one-simulator.html))

**What.** The repo carried three parallel stacks — a Gazebo baseline, a deferred Isaac Sim
path, and this one. It now carries one, and that one has no qualifier in front of it: it is
*the simulator*.

**Why.** Two of the three were dead weight with an ongoing cost. The Isaac path had never
run on this machine's driver. The Gazebo baseline still worked, but its only remaining job
was to be a comparison for a stack that had since outgrown it — while its compose file, its
smoke test, its world-overlay generator and its seeded-wind harness all had to keep building,
keep passing CI, and keep being read by anyone trying to understand which of two flight gates
was the real one. The pivot removes a fork in every doc and every script.

**What landed:**

| | |
|---|---|
| Deleted | the compose stack, the container smoke test, the Gazebo world/wind overlay generator and its tests, the demo recorder, the `vlm/` and `vlm_client` placeholders, the Gazebo and Isaac asset stubs |
| Renamed | `sim_up.sh`, `verify_sensors.py`, `measure_sensor_rates.sh`, `record_flight.py`, `perception.launch.py`; images `drone-sim/px4`, `drone-sim/unreal`, `drone-sim/video`; containers `sim-*`; volume `sim-ddc` |
| Rebuilt | `docker/px4.Dockerfile` with `--no-sim-tools` — **11.6 GB → 11.0 GB measured**, with a build-time assertion that Gazebo is absent. NuttX kept: real Pixhawk 6C firmware is flashed from that tree |
| Rewired | `run_scenario.py` drives `sim_up.sh` instead of compose; `run_gate.py` keeps its VOID/FAIL scoring and becomes this simulator's gate |
| Archived | the Gazebo and Isaac backlogs and the four research reports, under `history/`, banner-stamped as frozen |
| Renumbered | `C-NN` → `SIM-NN`, with the mapping in [`history/id-map.md`](history/id-map.md) so old commit messages stay traceable |

**Two things were deliberately NOT done, and both are decisions rather than omissions:**

- **`docs/worklog/` is frozen.** The worklogs keep their original wording and filenames,
  including the retired terminology. They are dated records of what was actually done; a
  worklog edited to match a later decision is no longer evidence. The one consequence to
  know: `docker/px4.Dockerfile` cites a worklog whose *filename* still carries the old
  scheme, and that link is correct.
- **Wind and mass are no longer seeded.** They came from a Gazebo world overlay that is
  gone, so a seed now moves the spawn pose and nothing else. `run_scenario.py` says so at
  the top rather than reporting a wind speed nothing applies — the previous gate printed one
  for every run while every run flew in still air. Restoring real environmental diversity
  needs Cosys-AirSim's wind API, and belongs to `SIM-07`.

**Two defects the pivot exposed, both real and both fixed:**

1. **`versions.lock` never recorded the Unreal image.** It had been built and flown for days
   without an entry under `images:`. Found by `scripts/check_image_refs.py` on its first
   run — a new tier-1 check, written to replace the `docker compose config` step that went
   with the compose file. It asserts every `drone-sim/...` reference names an image the lock
   declares, which is the same class of defect the old step caught.
2. **The bring-up could not survive a cold shader cache.** Renaming the derived-data volume
   orphaned the warm cache, and the next cold start took **199 s** to initialise the engine
   against a 120 s telemetry budget — so `sim_up.sh` declared a perfectly healthy stack dead,
   80 s before it came up. That is precisely the fresh-machine case the reproducibility goal
   exists for, and it had been invisible because every previous run inherited a warm cache.
   Fixed with a separate `wait_for_sim_link` that waits for the *event* (PX4 reporting
   `Simulator connected on TCP port 4560`) with a 900 s budget and progress output, ahead of
   the origin wait. **Migrating an existing cache is one command:**
   `docker run --rm -v <old>:/from -v sim-ddc:/to alpine cp -a /from/. /to/`.

**Verified by running it**, not by a clean build: cold start to `origin verified` with the
repair loop firing on a genuinely stale origin (9.116 m → 0.000 m), then the example mission
flown end to end over ROS 2 with its MCAP kept.

---

## `SIM-19` — review the Dockerfiles properly

**Status:** `done` — **slices 1 and 2 both done and verified 2026-08-06/07**, the second with
collision detection on (`SIM-22`), which the first round did not have.

**Slice 2 result — every image off `ubuntu:24.04`, none deriving from another:**

| Image | Original | Slice 1 | **Slice 2** |
|---|---|---|---|
| `px4` | 11.0 GB | 4.73 GB | **466 MB** |
| `ros2` | 11.1 GB | 4.78 GB | **4.39 GB** |
| `qgc` | 12.1 GB | 5.75 GB | **1.43 GB** |
| `video` | 11.1 GB | 4.80 GB | **530 MB** |

`px4` is **23x** smaller than it started. It carries no ROS at all, which became possible only
once `PR 35` moved the uXRCE-DDS agent into `sim-ros2`; the audit found the dependency had been
vestigial ever since. `ros2` absorbed ROS, the agent and `px4_msgs` — the inheritance inverted
rather than a shared base being added, because after the agent moved the two share nothing.

`px4-entrypoint.sh` had to stop sourcing ROS unconditionally: it runs under `set -e`, so a
missing `setup.bash` would have killed the container outright.

**Both slices re-verified at 20 m with the collision witness**, since their original acceptance
evidence predates `SIM-22` and every earlier park-tour PASS at 8 m is suspect:

```
slice 1   verdict PASS  worst 1.350 m  0 collisions  exit 0
slice 2   verdict PASS  worst 1.331 m  0 collisions  exit 0
          + three bring-up barriers, nav interface 5/5, wrapper build
```

---

**Superseded status line, kept for the record:** `in progress` — slice 1 done and verified
2026-08-06 (PX4 image 11.0 -> 4.73 GB,
all four images rebuilt, stack flies). Slice 2 not started, blocked on the naming decision.
An illustrated version of this entry is at [`sim19-docker-images.html`](sim19-docker-images.html).

Originally filed by the owner right
after `SIM-18` merged; the measurement pass below was run the same day and **corrected the
first lead this entry originally carried.** Nothing is broken: all six images build and the
stack flies on them. This is about what they contain.

### Measured, inside the images

```
drone-sim/px4:v1.16.0      11.0 GB   FROM ubuntu:24.04
drone-sim/ros2:v1.16.0     11.1 GB   FROM drone-sim/px4       (+ wrapper deps, ros-profile)
drone-sim/qgc:v1.16.0      12.1 GB   FROM drone-sim/px4       (+ Xvfb, Qt xcb deps, AppImage)
drone-sim/video:v1.16.0    11.1 GB   FROM drone-sim/px4       (+ ffmpeg)
drone-sim/unreal:ue5.8     57.5 GB   FROM ghcr.io/epicgames/unreal-engine (credential-gated)
drone-sim/airsim-client:1   0.4 GB   FROM python:3.11-slim    (already independent, already lean)
```

Docker counts a shared layer once **per image** in that listing, so the four derived images do
not cost 46 GB of disk — `docker system df` reports ~80 GB total, dominated by the engine. The
cost that is real is **pull and build time on a fresh machine**, which is the reproducibility
goal's exact scenario.

Where the 11.0 GB actually sits:

| | |
|---|---|
| `/usr` | **7.3 GB** — and `/usr/lib/arm-none-eabi` alone is 2.4 GB |
| `/opt/px4` | 2.9 GB — `.git` **1.5 GB**, `docs` 312 MB, `Tools` 383 MB, `platforms` 239 MB |
| `/opt/ros/jazzy` | **236 MB** |
| `/opt/xrce` | 106 MB |

Largest packages: `libstdc++-arm-none-eabi-newlib` **2014 MB**, `gcc-arm-none-eabi` 493 MB,
`libnewlib-arm-none-eabi` 417 MB, `openjdk-21-jre-headless` 194 MB, `openjdk-21-jdk-headless`
92 MB.

### Correction to this entry's original first lead

**It said `ros-jazzy-desktop` was "almost certainly the wrong metapackage" and probably the
biggest win. That was wrong, and it was written from a guess.** `/opt/ros/jazzy` is 236 MB, and
the wrapper genuinely needs perception-side packages that `ros-base` does not carry —
`cv_bridge`, `image_transport`, `pcl`, `pcl_conversions` are all declared by
`vendor/Cosys-AirSim/ros2/src/airsim_ros_pkgs/package.xml`. Dropping to `ros-base` means adding
them back explicitly, and `pcl` is not small. What genuinely has no consumer is the **rviz-only
system deps** — VTK (105 MB), `python3-vtk9` (47 MB), `libqt5webkit5` (46 MB) — a few hundred
MB, not gigabytes.

### The three real wins, in order, all verified

1. **The NuttX / ARM toolchain: ~2.9 GB in every running container.** It exists so real Pixhawk
   6C firmware can be flashed from the same tree — a capability worth keeping, and the reason
   `--no-nuttx` was deliberately not passed. But no simulator container ever flashes anything.
   `apt-cache rdepends` confirms the three packages are leaves.
2. **The PX4 source tree: 2.5 GB, and SITL does not need it.** Verified by running it: with
   `.git`, `docs`, `Tools`, `src`, `platforms` and `boards` deleted, `./bin/px4 -s
   etc/init.d-posix/rcS` still starts, runs its preflight checks and exits normally.
   `/opt/px4` goes 2.9 GB -> **386 MB**. The build needs the tree; the runtime does not.
3. **`openjdk-21` (jre + jdk headless): ~286 MB**, installed by PX4's setup script, with no
   reverse dependency outside its own family and nothing in this project invoking it.

Together **~5.7 GB of 11.0 GB**, with nothing that runs losing anything.

### Slice 1 — DONE 2026-08-06: strip the PX4 image

Split `docker/px4.Dockerfile` into stages. `firmware` clones the full PX4 tree, installs the
NuttX/ARM toolchain and builds SITL; `runtime` returns to `base` and copies **only**
`/opt/px4/build`. A stage split rather than a delete, because **`apt purge` in a later layer
reclaims nothing** — the bytes stay in the earlier layer.

The flashing capability is kept, not dropped: `docker build --target firmware` still produces an
image with the full tree and toolchain. It is simply not inside every container that flies.

**Measured, all four images rebuilt:**

| Image | Before | After |
|---|---|---|
| `drone-sim/px4` | 11.0 GB | **4.73 GB** |
| `drone-sim/ros2` | 11.1 GB | **4.78 GB** |
| `drone-sim/qgc` | 12.1 GB | **5.75 GB** |
| `drone-sim/video` | 11.1 GB | **4.8 GB** |

`/opt/px4` goes 2.9 GB -> **377 MB**; the ARM toolchain, `arm-none-eabi-gcc`, the source tree and
`.git` are all asserted absent in the runtime stage so the strip cannot silently regress.

**What this buys is PULL time and disk, not BUILD time.** The `firmware` stage still clones
`--recursive` and compiles the whole tree, so a cold `docker build` costs what it always did. Both
this entry and the original framing said "pull and build time"; only half of that is true, and the
build half is unchanged by any stage split -- it would need a different intervention entirely.

**Acceptance met in full** — not just a size: the wrapper builds, the stack passes all three
bring-up barriers, and `verify_nav_interface.py` passes telemetry / takeoff / waypoint / velocity /
gps_waypoint.

**Two corrections this slice produced.**

1. **openjdk is NOT PX4's, and is NOT part of the win.** This entry listed 286 MB of openjdk as
   installed by `Tools/setup/ubuntu.sh`. It is present in the **base stage, before PX4 is cloned** —
   it arrives via ROS (`default-jre-headless` <- `default-jdk-headless`). A stage split cannot
   remove it. That is the second time this entry's stated cause was wrong; the first was
   `ros-jazzy-desktop`, also killed by measurement.
2. **`build_airsim_wrapper.sh` was broken by patch `0005`, and this caught it.** That script applies
   *every* patch in `patches/cosys-airsim/`, but `0005` is an **Unreal plugin** patch and the
   wrapper build root has no `Unreal/` tree — so `patch` prompted on stdin and the build died. It
   now skips Unreal-side patches (`convert_world.sh` applies those) and passes `--batch` so a
   mismatch fails instead of hanging. **This was a live regression on `main`**, shipped in the
   `SIM-21` work and found only by running the wrapper build.

---

### Dependency audit — 2026-08-06, and slice 2 re-scoped

Run before building slice 2, because the entry's remaining leads were guesses. Two of them died.

**`apt-get autoremove` finds ZERO orphans, and it was right.** Nothing in the image is unreferenced.
That was the first command run and the correct answer; the rest of this audit was spent
disbelieving it.

**The weight is one required chain, not bloat:**

```
ros-jazzy-desktop -> ros-jazzy-pcl-conversions -> libpcl-dev -> { VTK, Boost-dev, LLVM x3 }
```

`/usr/lib` is 2.8 GB and its largest items are four LLVM runtimes (~485 MB), `libboost1.83-dev`
(154 MB), `libvtk9.1t64` (105 MB) and openjdk twice (286 MB). All of it arrives through
`libpcl-dev`, which `pcl_conversions` depends on — and the AirSim wrapper genuinely declares
`pcl_conversions`.

**DEAD LEAD (the third): swapping the metapackage does not help.** Measured by simulating both
installs:

| | Packages |
|---|---|
| `ros-base` + `cv_bridge` + `image_transport` + `pcl_conversions` + `tf2_*` | **1103** |
| `ros-jazzy-desktop` | **1301** |

198 packages of difference, and the `ros-base` variant **still pulls** `libpcl-dev`, `libvtk9`,
`libboost1`, `libllvm15`, `libllvm17`, `libllvm20`. The weight is structural. This is the third
lead in this entry killed by measurement, after `ros-jazzy-desktop` itself and openjdk.

**`libllvm17t64` is NOT an orphan**, though it looks exactly like one: marked `auto`, and
`apt-cache rdepends` reports no installed dependents. `apt-get -s remove libllvm17t64` shows the
truth — it cascades **54 packages including `ros-jazzy-desktop` and `libpcl-dev`**. Use a simulated
removal, not `rdepends`, which is incomplete here.

### The one big win the audit DID find — measured, not estimated

**The px4 image does not need ROS at all**, and has not since the uXRCE-DDS agent moved into
`sim-ros2`. Nothing ever `docker exec`s into `sim-px4`; the container is start-and-forget, and
`ldd` on the SITL binary resolves to `libc`, `libstdc++`, `libgcc` and `libm` alone.

Built as a probe — `ubuntu:24.04` + `libstdc++6` + the copied `build/` tree:

```
px4 with ROS (today)     4.73 GB
px4 without ROS          466 MB      <- 10x, and it BOOTS:
                                        "simulator_mavlink: Waiting for simulator ... TCP 4560"
```

### Slice 2, re-scoped

1. **`px4` drops ROS entirely — 4.73 GB -> 466 MB.** Prerequisites: move the XRCE agent build from
   `px4.Dockerfile` into `ros2.Dockerfile` (the agent runs in `sim-ros2`, not `sim-px4`), and make
   `docker/px4-entrypoint.sh` stop sourcing ROS unconditionally — it runs under `set -e`, so a
   missing `/opt/ros/jazzy/setup.bash` would kill the container.
2. **`qgc` and `video` off the PX4 base.** Both use nothing from it. `qgc` must re-add `curl`,
   `ca-certificates` and `/etc/drone-sim-versions`, which it currently inherits.
3. **No shared base image and no new name.** The `base` in this entry's original sketch was
   predicated on `px4` and `ros2` sharing ROS. They do not.

**Still true, and worth repeating:** what any of this buys is **pull time and disk, not build
time**. The firmware stage still compiles the whole tree.

---

### The structural question — what should actually be separate

`qgc` and `video` inherit the PX4 base and use **nothing** from it. QGroundControl needs Xvfb,
Qt xcb libraries and its AppImage; the video image needs `ffmpeg`. Neither touches PX4, NuttX,
ROS or `px4_msgs`. `ros2` and `px4` genuinely do share ROS 2 and the branch-matched `px4_msgs`,
so a shared base is right for those two and only those two.

Proposed shape, to be confirmed by building it:

(names below are PROPOSED, not built — deliberately written without the `drone-sim/` prefix,
because `scripts/check_image_refs.py` correctly fails on a reference to an image the repo does
not build, and it caught exactly that when this entry was first written)

```
ubuntu:24.04
 |- base      ROS 2 Jazzy + px4_msgs + px4_ros_com            (shared, and genuinely so)
 |   |- px4     + PX4 SITL BUILD OUTPUT only + XRCE agent
 |   \- ros2    + wrapper deps + ros-profile.sh
 |- qgc       Xvfb + Qt xcb deps + QGC AppImage               (independent of PX4)
 \- video     ffmpeg                                          (independent of PX4)

 firmware    the full PX4 tree + NuttX toolchain, as a multi-stage `--target` rather than a
             separate file — the flashing capability kept, but out of every container that
             flies.
```

**Estimated** px4 ~5 GB (from 11.0), qgc ~1 GB (from 12.1), video ~0.2 GB (from 11.1). Those
are arithmetic on the measurements above, **not** a built result — a multi-stage rewrite can
surprise you, and the numbers are worth nothing until an image exists.

### One item that is not about size

**`docker/unreal.Dockerfile:76-98` bakes a host assumption into an image.** The Vulkan ICD
symlink (`/usr/lib64/libGLX_nvidia.so.0`) exists because this host is Bazzite/Fedora-family and
its CDI spec injects an ICD naming a Fedora path absent from an Ubuntu container — without it
UE's renderer cannot start at all. Documented, load-bearing, and verified with `vulkaninfo`. But
a Debian-family host would not need it and a different driver injection might need something
else, which is exactly what the reproducible-as-Docker goal exists to remove. Decide whether it
belongs in the image, in the run command, or behind a detection step.

### Acceptance

Unchanged by any of this: the wrapper builds, the stack comes up through all three barriers,
and the example mission flies. **A smaller image that does not fly is a regression, and image
size has never been this project's constraint** — pull time on a fresh machine is the thing
being bought, and it should be stated as such rather than dressed up as disk.

---

## SIM-08 — Cesium georeferenced terrain

**Status:** `todo` · **Rescoped 2026-08-02** — the photoreal-scene and dynamic-actor work
moved to `SIM-11`, which is the near-term need. What stays here is georeferencing.

**What.** Cesium for Unreal georeferenced terrain and OSM/StreetMap as the low-altitude
alternative. **Wind, time-of-day and weather are also available over the AirSim RPC**
(`simSetWind`, `simSetTimeOfDay`, `simEnableWeather`) — recorded here because that is where
the RPC surface was first written down, and because `SIM-07` needs `simSetWind` before a gate
run can honestly claim varied conditions.

**Why it is deliberately last.** Cluttered scenes for obstacle avoidance are the near-term
need and they belong to `SIM-11`; **georeferenced real-world terrain is a different
capability**, wanted by anyone reproducing a published benchmark rather than by the simulator
itself. Building Cesium terrain before the stack flew would have been scene work on an
unproven simulator.

**Traps.**
- **The Omniverse FSD-vs-PhysX exclusion does NOT automatically apply here.** That is a
  Cesium-for-*Omniverse* constraint; Cesium for Unreal is a different plugin. Whether UE5
  gives georeferenced terrain *with* physics is **open — verify, do not inherit the answer**
  (`versions.lock` records this as a scope correction).
- **Google 3D Tiles go black at drone altitude.** Documented at 10–500 ft AGL in both
  plugins. `04`'s decision threshold: if tiles render black below ~150 ft AGL for an AOI,
  switch that scenario to OSM+PCG or photogrammetry meshes.
- **Coordinate reconciliation bites here.** AirSim NED origin vs `CesiumGeoreference` vs UE
  centimetres. Set PX4 `LPE_LAT`/`LPE_LON` and AirSim `OriginGeopoint` to the same lat/lon.
- **Licensing:** Google 3D Tiles need a Cesium ion token and fall under Google Maps Platform
  terms; OSM data is ODbL; the City Sample building generator needs a SideFX licence.

---

## Open questions

The first four were the ones this stack was built to answer, and all four are now closed.
They are kept with their answers because the *reasoning* was the expensive part.

1. ~~**Does Cesium for Unreal support UE5.8?**~~ ✅ **ANSWERED 2026-07-31 — yes.** Cesium for
   Unreal v2.28.0 adds UE5.8, with a downloadable UE5.8 binary. The Epic image tag
   `dev-slim-5.8.0` also exists, and UE5.8 is a released engine. **Consequence beyond the
   answer:** Cesium v2.29.0 drops UE5.5, so the UE5.5 fallback inverted from *safe* to
   *worst* — UE5.8 is the only forward-supported path. (`SIM-01`)
2. ~~**Does the ROS 2 wrapper build on Jazzy / Ubuntu 24.04?**~~ ✅ **ANSWERED 2026-08-01 —
   yes**, in 1m21s with warnings only. Upstream *documents* it and never *tests* it — its CI
   has never once invoked `colcon` — so this had to be run, not read. (`SIM-06`)
3. ~~**Can the simulator use PX4 v1.16.0?**~~ ✅ **ANSWERED 2026-08-01 — yes.** The `/fmu/*`
   parity diff and the 4/4 flight were both taken against v1.16.0. **The two-PX4-tree
   architecture — the development plan's dominant risk — collapses to one tree**, and it is
   the tree the real Pixhawk 6C is flashed from. (`SIM-03`)
4. ~~**Is lockstep actually engaged?**~~ ✅ **ANSWERED 2026-08-01 — no, and it cannot be.**
   `resetState()` clears the flag `initialize()` sets, twice, and nothing sets it again, so the
   guard can never pass. **Every timing number from this simulator is free-running.**
   (`SIM-03`, `SIM-09`)

Still open:

5. **Is 10 GB VRAM enough** for a heavy user-supplied world at useful resolution? The hardware
   assessment says 10 GB is workable for modest scenes but stutters on large Cesium terrain,
   and rendering cost has to be re-measured per world in any case. Note the render card is the
   **3080**, and the 5060 Ti's 16 GB is reserved for inference — swapping them is forbidden.
6. **Does Cesium-in-UE5 give georeferenced terrain *with* physics?** The FSD/PhysX exclusion
   is Omniverse-specific — verify rather than inherit the answer. Distinct from question 1:
   that one is "does it build at all". (`SIM-08`)
7. ~~**What does a flight gate cost in wall-clock,** and does a UE5 stack restart make a 10-seed
   gate impractical?~~ ✅ **ANSWERED 2026-08-07 — no, it is entirely practical.** A 10-seed gate
   with a full stack restart per seed took **1944 s (32 min)**, at **193–195 s per seed** with
   remarkably little spread. The restart dominates but does not disqualify: this is a
   coffee-break gate, not an overnight one. (`SIM-07`)

---

## `SIM-20` — reach the graph across a link with no multicast

**Status:** `done` — **2026-08-05.** `DISCOVERY_SERVER=<ip>:<port>` in `sim_up.sh`, verified
against a second host.

`NET_MODE=host` answered how another machine subscribes to this simulator, but only where the
path forwards UDP multicast. A VPN or routed subnet does not: `mc_forwarding=0` on every
interface here and no mroute daemon, so the SPDP announcements that introduce peers never arrive.

`DISCOVERY_SERVER` makes every DDS participant in `sim-ros2` a discovery client of a server they
can both reach, announcing over plain unicast. `ROS_SUPER_CLIENT=true` is set alongside it and is
**not optional** — see the trap below.

### Verified, 2026-08-05 — second host, with a control

Subscriber on `carbonite-noble`, a separate machine on the NetBird overlay: no shared namespaces,
no shared `/dev/shm`, reachable only over a routed link with no multicast. Every run paired with
the same probe **without** the server:

```
                     with discovery server      control: multicast only
topics visible       total=53  fmu=51  (x3)     total=2  fmu=0  (x3)
/fmu/out delivery    pos=1936  imu=1936         pos=0    imu=0
                     ref_alt 123.282 m -- matches the stack's verified EKF origin
```

`fmu=51` equals the stack's own local view. The control's `total=2` is the probe's own
`/parameter_events` and `/rosout` — a correctly isolated node that found nothing. The server is
unambiguously what carried the graph.

### How this was got wrong three times — worth reading before re-testing

The feature was built, rejected, un-rejected, re-doubted and only then proven. Every wrong turn
came from **testing a different topology than the one being claimed**, and the fix each time was
a control experiment that was never run.

1. **"Tested and rejected — takes /fmu offline."** Both containers shared `--network host` but
   not `/dev/shm`, which is the discovery-without-delivery trap `attach.sh` exists to teach.
   `count_publishers` returned 1 throughout: discovery had worked, delivery had not. A delivery
   failure was read as a discovery failure. Compounding it, `wait_for_fmu` runs `ros2 topic echo`,
   which without `ROS_SUPER_CLIENT` fails on type resolution — so the bring-up reported
   `no finite EKF origin` and blamed the EKF for a graph-introspection problem.
2. **"It works" — but the subscriber ran with `--network host` against a stack in `NET_MODE=host`,
   i.e. the SAME network namespace**, where multicast works over loopback and could have carried
   everything. The numbers were real; they proved nothing about the server.
3. **"Unproven / doesn't work off-host"** — from a docker-bridge container to the host netns,
   which returned 0 with and without the server. That is a **false negative**: bridge NAT breaks
   the locator exchange in a way a routable peer does not. Do not use the docker bridge as a
   stand-in for a remote host.

The only valid test is a genuinely separate host with a routable address — and it must be run
alongside a no-server control, or a pass proves nothing.

### Notes for whoever touches this next

- `ros2 node list` is **0** for `/fmu/*` in every mode, multicast included — the agent creates raw
  DDS participants with no ROS 2 node metadata. Not a symptom.
- The server is a **rendezvous, not a relay**: data still flows peer-to-peer, so the two machines
  need direct routable reachability. It removes the multicast requirement, not the routing one.
- The verified link was NetBird **relayed** (~27 ms RTT, MTU 1280). Good enough to prove discovery
  and delivery; useless for throughput claims, and large samples fragment at that MTU.
- `/fmu/out/*` is BEST_EFFORT + TRANSIENT_LOCAL. A default RELIABLE subscription matches nothing
  and reads as silence on a healthy stack.
- The reusable test rig is staged at `vendor/ros-portable/` (gitignored): a relocatable ROS 2
  Jazzy tree, `px4_msgs`, and `probe.py` / `deliver.py`. `/home/deck` is shared between the hosts,
  so no copying is needed.

---

## `SIM-21` — fly CitySample: World Partition streams nothing without a streaming source

**Status:** `done` — **2026-08-05.** Diagnosed, patched and flown, **but the fix is only 2-in-3
reliable**: a startup race remains (see below). Two follow-ups.

Epic's **CitySample** (`Small_City_LVL`) now flies.

### Two independent problems, both fixed

**1 — It would not build.** CitySample is an **A2** project (ships `Source/`, no Linux binaries),
so it had to compile against UE5.8 first. Two fixes, both in `Source/CitySampleEditor.Target.cs`
(backups `.pre-airsim` alongside):

- UE5.8's newer clang promotes `-Wunreachable-code-break` and `-Wunreachable-code-loop-increment`
  to errors under `-Werror`; 14 files trip it across Epic's RuleProcessor/Traffic plugins **and**
  Cosys-AirSim. Downgraded exactly those two rather than patching upstream source.
- UBT then refused per-target compiler args because the target shares build products with
  `UnrealEditor`. Fixed with `bOverrideBuildEnvironment = true`; the documented alternative,
  `TargetBuildEnvironment.Unique`, forces a **full engine rebuild** for two warnings.

Result: **396/396, exit 0.**

**2 — It had no ground.** World Partition activates cells around a registered **streaming
source**, normally the player pawn. AirSim spawns its vehicle without one, so no cell ever loaded
and the vehicle fell forever. Fixed by `patches/cosys-airsim/0005-worldpartition-streaming-source.patch`,
which adds a `UWorldPartitionStreamingSourceComponent` to `AFlyingPawn`. Full evidence in
[`vendor/cosys-airsim.md`](vendor/cosys-airsim.md).

### Before and after — resting `z`, NED, +z is DOWN

| Spawn | Before | After |
|---|---|---|
| `0,0,0` | +332 m | — |
| `0,0,-150` | +139.5 m | **-8.4e-05 m** |
| `0,0,-150` + `wp.Runtime.EnableStreaming=0` | +1481 m | — |

Releasing higher only bought more fall, so this was never a spawn-height problem. The cvar
workaround does not work and was reverted.

```
EKF origin  ref_alt 123.322 m vs GPS 123.322 m = 0.000 m apart
flight      telemetry / takeoff / waypoint / velocity / gps_waypoint -- ALL PASS
              waypoint  commanded (10.0, -0.0)  reached (9.27, -0.69)  error 1.00 m
              velocity  commanded +2.0 m/s      measured +1.89 m/s over 808 samples
              gps       commanded +30 m north   moved +27.0 m, remaining 3.00 m
```

### Traps this cost time to learn

- **`cell load lines` is a bad proxy.** UE does not log per-cell activation at default verbosity,
  so the count stayed 0 even after the fix worked. Judge it by **resting `z`**, not by log greps.
- **AirSim spawns a Blueprint subclass** (`BP_FlyingPawn_C`), not the C++ class. A rebuild that
  never reached it looks identical from outside. A temporary runtime probe confirmed it did:
  `AIRSIM_WP_PROBE class=BP_FlyingPawn_C comp=yes enabled=1 partition=1`.
- **`GlobalDefaultGameMode` was `BP_CitySampleGameMode`** — the silent-never-loads trap. Set by
  `inject_airsim.py --map /Game/Map/Small_City_LVL`.

### The fix is necessary but NOT sufficient — a startup race remains

Cell streaming takes seconds (`GenerateStreaming` measured 7-22 s) while the vehicle falls
immediately. If it passes the ground plane before the cells beneath it activate, the run is lost
exactly as before. Measured on identical builds, same spawn `0,0,-150`:

| Run | Resting `z` | Result |
|---|---|---|
| 1 | -8.4e-05 m | flew, 5/5 nav checks |
| 2 | **+1697 m** | fell through |
| 3 | -1.0e-03 m | flew, 4/4 waypoints, worst 0.855 m, recorded to video |

**2 of 3.** I first reported this as working off run 1 alone — the same one-sample mistake as
`SIM-20`. A proper fix must hold the vehicle until streaming around it completes rather than
racing it; candidates are `UWorldPartitionSubsystem::IsStreamingCompleted()` gating, or freezing
physics until the first cells activate. Unsolved.

Until then: **retry on failure, and judge a run by resting `z`**, never by whether the level
appeared to load.

### Follow-up — the patch does not reach users yet

`inject_airsim.py` copies the **built** plugin from Blocks, so `0005` only propagates once Blocks'
plugin is rebuilt with it applied. Verified here by patching the injected copy and rebuilding the
project. Wiring the Unreal-plugin patches into a build step is genuinely unsolved: the existing
`build_airsim_wrapper.sh` patch flow covers the **ROS 2 wrapper** only, not the UE plugin.

Also untouched: `CarPawn` has the same gap. Left alone because nothing here drives a car.

Worth knowing before going further: the render GPU is the **3080 at 10 GB**, so `Big_City_LVL`
is likely out of reach even now; `Small_City_LVL` is the verified world.

---

## `SIM-22` — the harness could not detect a collision

**Status:** `done` — **2026-08-06.** Raised by the owner, who suspected the intermittent park-tour
failures were impacts the scoring could not see. They were.

### What was wrong

**Nothing in the harness detected collisions.** Leg scoring measures distance-to-waypoint and
arrival speed; neither notices an impact, because after one the vehicle merely looks *badly
tracked*. The two are indistinguishable in the summary — a 48 m miss over 92 s is equally
consistent with a crash and with poor control.

Measured at the default 8 m altitude in Blocks, with a witness attached for the first time:

```
verdict: PASS   worst 1.906 m   mean 1.489 m   landed=True
collisions: 8-9 sustained contacts vs TemplateCube_Rounded_7 and _49
```

The vehicle flew into two buildings and the run scored **PASS on every leg**. So every prior
park-tour PASS at 8 m is suspect — including the runs used as acceptance evidence for `SIM-19`
slices 1 and 2, which now need re-earning at a safe altitude.

It also gives the FAIL/PASS/PASS flakiness seen during `SIM-19` a likely physical cause. It was
attributed to free-running non-determinism (lockstep is dead, so nothing is repeatable). It was
probably geometry.

### What was built

`scripts/watch_collisions.py` — an **independent** witness polling `simGetCollisionInfo` at 20 Hz.
Separate from the mission node on purpose: a node reporting on its own crash is not a witness. It
writes `collisions.json` continuously, so a run killed mid-flight still leaves evidence.

`run_park_tour.sh` brackets the flight with it, folds `collisions.json` into the run directory,
and **a collision now fails the verdict and forces a non-zero exit** regardless of leg scoring.

Default altitude raised **8 m -> 20 m**. At 20 m the legs are also visibly cleaner: uniform
14-15 s and 1.0-1.35 m, against a ragged 9-92 s and 0.98-1.91 m at 8 m.

### Two traps worth keeping

1. **`has_collided` alone is useless.** It reports *current* contact, and a parked drone is in
   contact with the floor: `has_collided=True, object_name=Ground` before it has even armed.
   Ground is separated by `object_name`, and the name list is world-specific — an unrecognised
   name is reported as a collision rather than ignored, because a visible false positive beats a
   silent false negative.
2. **`time_stamp` is the wrong de-duplication key.** It looks right and is not: it keeps
   advancing while the vehicle *drags* along a surface, so keying on it logged one scrape as
   **56** collisions. Keying on contact continuity — an event ends when a poll sees no collision
   or a different object — gives 8-9, with durations.

### Verified both directions

```
8 m   verdict: FAIL (COLLISION)   8 contacts    exit 1
20 m  verdict: PASS               0 collisions  exit 0   (3 ground contacts, takeoff + landing)
```

### An intermittent leg TIMEOUT, separate from collisions — found 2026-08-07

Raising the altitude removed the collisions and did **not** remove the intermittent failure. With
the witness reporting **zero** collisions, a 20 m run still failed:

```
leg 1: ok    1.25 m  13.7s      leg 1: ok  1.25 m  13.7s
leg 2: ok    1.01 m  14.9s      leg 2: ok  1.01 m  14.9s
leg 3: ok    1.09 m  14.8s      leg 3: ok  1.09 m  14.8s
leg 4: ok    1.00 m  14.7s      leg 4: ok  1.00 m  14.7s
leg 5: MISS 25.16 m  92.0s      leg 5: ok  1.34 m  14.4s
verdict FAIL, landed=False      verdict PASS
```

Two things stand out. **92.0 s is exactly the leg timeout**, so the vehicle did not drift — it
stopped making progress and ran out the clock, then never landed. And **legs 1-4 are near
identical between runs** (times within 0.1 s, errors within 0.01 m), so the divergence is
specific to the final leg rather than accumulated noise.

The same 92.0 s signature appeared in the 8 m runs, where it coincided with collisions. It is now
clear these are **two separate failure modes**, and altitude only fixed one. Attributing the
flakiness wholly to geometry was premature.

Belongs to `SIM-07`: the gate cannot report an honest success rate while a leg can time out for
an unexplained reason. Start from the MCAP of a failing run — the bag brackets the flight, so the
setpoint stream and `/fmu/out` during that 92 s are already recorded.

### Follow-ups

- **`run_gate.py` does not use this yet.** The gate scores VOID/PASS/FAIL over N seeds and is
  still blind to impacts; a colliding seed will inflate its success rate.
- `ros2_ws/src/evaluation/README.md` lists "collision count / CR" as a planned metric — the data
  now exists to populate it.
- **Re-verify `SIM-19` slices 1 and 2** at 20 m with the witness on, since their acceptance
  evidence predates it.

---

## `SIM-23` — the renderer dies mid-flight on an empty GPU-LiDAR readback

**Status:** ✅ **done** — **2026-08-08.** Raised by the owner ("lets chase the render issue now")
after the renderer was seen crashing during runs.

### What is wrong

`vendor/Cosys-AirSim/Unreal/Environments/Blocks/Saved/Crashes/` holds 18 reports. **13 of them,
from 2026-08-02 to 2026-08-07 and still occurring, are one bug** — always on AirSim's physics
thread, never the game thread:

```
Assertion failed: (Index >= 0) & (Index < ArrayNum)  [Array.h] [Line: 1339]
Array index out of bounds: 42257 into an array of size 0

ALidarCamera::ProcessCapturedBuffers
ALidarCamera::UpdateAsync             LidarCamera.cpp:371
UnrealGPULidarSensor::getPointCloud   UnrealGPULidarSensor.cpp:49
GPULidarSimple::updateOutput -> World::worldUpdatorAsync
```

**`into an array of size 0` is the diagnosis.** All eleven distinct recorded indices (2948 …
147705) are legal offsets into `resolution_²`, so the `h_pixel`/`v_pixel` guard is working. The
buffer it guards is empty.

`ServiceAsyncCapture` discards the `bool` that `ReadPixels` returns
(`UnrealClient.h:113`) and sets `async_capture_ready_ = true` unconditionally. A readback that
failed and left the array empty is therefore advertised to the physics thread as a good frame.
Nothing in `LidarCamera.cpp` ever calls `Num()` on these three buffers.

Not a data race over the buffer: a mid-loop reallocation would report varied nonzero sizes;
all eleven say `0`.

The path is not optional. `GPULidarSimpleParams.hpp:62` sets
`async_capture_mode = (simmode_name == kSimModeTypeMultirotor)` **before** the JSON is parsed,
so it is hardcoded on for every multirotor and there is no settings key to disable it. Our
`sim/ue5/settings.json` runs a multirotor with `SensorType 8` enabled.

Likely the same root cause as the `rpc::timeout … getGPULidarData` failures seen during
`SIM-20`.

### The fix

`patches/cosys-airsim/0006-gpulidar-empty-readback.patch` — gate `async_capture_ready_` on
every `ReadPixels` result *and* the resulting `Num()`, and refuse to enter
`ProcessCapturedBuffers` unless each buffer the loop will index holds `resolution_²` pixels. A
frame that could not be read becomes a dropped scan and a `Warning` naming the size, instead of
a dead process.

### How it was verified

Waiting on a 1–5-a-day fault is not evidence, so the fault was injected — one
`async_buffer_2D_depth_.Empty()` — and built both ways:

| build | response | renderer |
|---|---|---|
| upstream + fault | `Array index out of bounds: 260098 into an array of size 0` | **dead in 20 ms** |
| 0006 + fault | `GPU-LiDAR readback incomplete (depth 0 px, need 262144), dropping frame` | **alive** |

The unpatched arm reproduced the production signature exactly. Then a real flight on the shipping
artifact: park tour **PASS**, worst 1.335 m, no collisions, 0 assertions, 18 crash dirs (baseline
18), `getGPULidarData` returning full 8192-point clouds.

Then a **90-minute soak** (`soak_full_stack.sh`, extended with a GPU-LiDAR arm and a continuous
flight loop — the old harness only drove the image path, which is why its 2026-08-03 run could
not reproduce this):

```
survived 5405 s · 45/45 flights, every leg ok, all landed
worst 1.996 m (0 over the 2.0 m tolerance) · 4,991,456 LiDAR calls, 0 errors, 0 short
readback drops 0 · assertions 0 · crash dirs 18 (baseline 18)
```

**This is absence evidence and is labelled as such.** 90 minutes past the historical ~57-minute
failure point, on a stack that produced 1–5 crashes a day, is strong evidence the crash is gone —
but no fault occurred naturally, so the fix catching one is proven *only* by injection.

### It also closed an older investigation

`docs/vendor/cosys-airsim.md` carried a "known upstream instability, **uncharacterised**" — a
segfault recorded as `n = 1` after 57 minutes, with index `18823`. That index is one of these
thirteen, and its report's stack is `ProcessCapturedBuffers`, with **no `RenderRequest` frame at
all**. The 2026-08-03 analysis reasoned from the message *shape* to a similar defect in the image
path and correctly refuted itself by soak — the soak exercised the wrong path. Two call sites,
one assertion text; the stack distinguished them all along.

### And it exposed a missing build route

Patching Blocks by hand fixes one machine. Quickstart 0.2 builds the plugin from **pristine**
vendor source and nothing applies `patches/cosys-airsim/*` to it; `convert_world.sh` only serves
*user* worlds. So Blocks — the default world and the gate world — never received an Unreal-side
patch. **`scripts/build_blocks.sh`** (new) closes it, and running it showed **0005 had also been
missing from Blocks for five days**, exactly as that patch's own "not yet wired into the build"
note had warned.

---

## `SIM-24` — a dropped GPU-LiDAR scan is invisible to every normal run

**Status:** ✅ **done** — **2026-08-09.** Raised 2026-08-08 by the review of `SIM-23` and
deferred out of that PR because it changes the gate's output.

`SIM-23` traded a crash for a dropped scan. That is the right trade — but it moved the failure
from *loud* to *silent*, and nothing in the normal flight path is listening.

When a readback comes back empty the simulator now logs:

```
GPU-LiDAR readback incomplete (depth 0 px, need 262144), dropping frame
```

The **only** thing that greps for that line is `soak_full_stack.sh`. Neither `run_gate.py` nor
`run_park_tour.sh` looks at it, and neither writes it into `summary.json`. So a stack that began
dropping scans regularly would keep scoring **PASS** on waypoint error while its LiDAR data
quietly thinned, and the first sign would be a perception result nobody could explain.

This is the same shape as `SIM-22`: the harness could not see the thing that was actually going
wrong, so it reported the run clean. The fix there was an independent witness; here the signal
already exists and is simply not collected.

### What was built

`run_gate.py` and `run_park_tour.sh` both count the drops and record them in their summary JSON
next to the collision count, so a bag can be re-scored later rather than only a log read live.

Counted as a **delta around each flight**, not a whole-log total. A fresh stack makes those
identical, but `--reuse` keeps one renderer for every seed and a cumulative count would charge
each seed with all the earlier ones. The fault-injection run below measured exactly this: 8
warnings in the renderer log, **5** attributed to the flight, the other 3 from bring-up.

Unreadable is `-1`, never `0` — same rule as the collision witness. `_drops_total()` sums only
real counts and reports unknown runs separately, so a gate that measured nothing cannot print a
clean total.

### The scoring decision: reported, NOT scored

The entry above guessed VOID would be right. On reflection it is not, and neither is FAIL.

This gate's criterion is **flight control**. A lost LiDAR scan does not make waypoint tracking
wrong, so failing a run over one scores a dimension the criterion does not claim; VOID is wrong
for the same reason, because the run *did* measure what it says it measured.

More decisively: **any threshold would be invented rather than measured.** The condition has
never been observed occurring naturally — zero drops across a 90-minute soak of 45 flights — so
there is no evidence for where "a few" ends and "the sensor is dead" begins. Printing the number
is what the evidence supports. Revisit once a natural drop has actually been seen.

### Verified by causing real drops

A recurring fault was compiled into the plugin (empty the depth buffer every 200th capture,
placed *between* the read and the size check) and a gate seed flown against it:

```
lidar: 5 GPU-LiDAR readback drop(s) during square-10m-seed94
[ 1/1] seed 94  PASS  worst 0.781 m  272s  lidar-drops 5
lidar drops  : 5 across 1 run(s) — scans were LOST. Not scored ...
report total: 5 | per-run: [5]
```

The run still PASSED, which is the intended behaviour. Plugin restored afterwards and rebuilt to
the shipping artifact (`20f5430c1a61`), with the fault absent from the `.so` and 0006 present.

The drop count also remains the one number `SIM-23` never obtained — how often the readback
actually fails.

---

## `SIM-25` — one implementation of the Unreal-side patch routing rule, not three

**Status:** ✅ **done 2026-08-18.** `scripts/vendor_patches.sh` owns the rule: `vp_is_unreal_side`
(the predicate), `vp_apply_unreal` (the apply/already/die loop, with the remedy sentence as a
parameter — the only real difference between the two copies) and `vp_list` (so no caller
re-globs, since a second glob is a second copy of "which patches exist").

**Verified by building.** Both paths exercised — `already` when present, `applied` when reversed
out — and the resulting `libUnrealEditor-AirSim.so` is md5 `20f5430c1a61`, **byte-identical to
the pre-refactor build**. The non-recursive glob that keeps `experimental/` parked now has a
test, because making it recursive would ship `0007` and kill bring-up.

**The build caught what review would have had to reason about:** `$applied` became unbound after
the extraction, and `convert_world.sh` used it in two more places than the one I had seen.
Counts are published as `VP_APPLIED`/`VP_ALREADY`. Worklog:
`docs/worklog/2026-08-18-sim25-one-owner-for-the-patch-router.md`.

**Original status:** 🟡 open — raised **2026-08-08** by the review of `SIM-23`.

The rule deciding whether a patch under `patches/cosys-airsim/` belongs to the Unreal plugin or
the ROS 2 wrapper now exists in **three** scripts:

| script | routing predicate | apply / already / die |
|---|---|---|
| `build_airsim_wrapper.sh` | `grep -qE '^\+\+\+ b/Unreal/'` | skips Unreal-side patches |
| `convert_world.sh` | same | full three-way block |
| `build_blocks.sh` | same | full three-way block, copy-pasted |

**This repo has already paid for this exact mistake.** `collision_witness.py` exists because the
"an absent witness is UNKNOWN" rule was written twice — and the two copies disagreed within one
commit, one scoring a run PASS that the other failed.

The routing rule is more load-bearing than that one. Misroute `0005` and a vehicle falls through
a World Partition world forever; misroute `0006` and the renderer dies mid-flight. Both scripts
already carry a `die` for the drift case precisely because silence here is dangerous — which is
the argument for the rule having one owner rather than three.

### What to do

- Extract it to one place both callers use — a small `scripts/apply_vendor_patches.sh` taking a
  target directory and a side, or a Python helper if the shell gets awkward.
- **Unit-test the predicate.** It is a pure function of a patch file's header and needs no
  simulator; `tests/` already covers `inject_airsim` and `apply_spawn` the same way. A silently
  misrouted patch is the failure with the worst consequence in this repo and currently has zero
  test coverage.
- Do it as its own change — it touches the world-conversion path, so it wants its own
  verification run rather than riding along with something else.

---

## `SIM-26` — gate artifacts land root-owned, so the operator cannot delete their own runs

**Status:** ✅ **done** — **2026-08-08.** Found while pruning `out/`, not by anything that was
looking for it.

`sim-ros2` runs as root, so everything written through the `/out` bind mount is root-owned on the
host. `run_park_tour.sh` has always handed ownership back:

```bash
chown -R $(id -u):$(id -g) /out/park-tour-$STAMP     # run_park_tour.sh:189
```

`run_scenario.py` — the path the **flight gate** uses — never did. So the two writers of the same
directory, from the same container, through the same mount, behaved differently:

```
drwxr-xr-x. 2 root root   out/square-10m-seed5          <- gate
drwxr-xr-x. 2 deck ubuntu out/park-tour-20260808T0231…  <- park tour
```

The operator can read those but not remove them. Pruning old runs fails with `Permission denied`
partway through a `rm -rf`, leaving a half-deleted directory, and the only ways out are sudo on an
immutable host or a throwaway container — which is how the leftover 3 GB `.mcap` from that prune
finally had to go.

Minor as a bug and worth recording as a pattern: the same rule implemented in one of two callers,
diverging silently, is the third instance in a week — see `SIM-25`, and the collision-witness rule
that drifted twice before it got a test.

**Fix:** `run_scenario.py` chowns the bag, result JSON and mp4 back to the caller after recording
stops, best-effort so a run that flew is never failed over file ownership.

**Not fixed:** existing root-owned artifacts under `out/`. They are readable, and rewriting history
on the evidence drive is not worth it; new runs are correct.

---

## `SIM-27` — a landing that never terminates, and physics that disagrees with the render

**Status:** 🔵 **CAUSE FOUND 2026-08-31 — it is OUR collision witness, not the simulator.**
Worklog: `docs/worklog/2026-08-31-sim27-the-witness-was-the-bug.md`.

`watch_collisions.py` polls `simGetCollisionInfo` at 20 Hz on every gate run. **That RPC is
read-and-reset** — the flag is one-shot and the first reader clears it — so the witness consumes
the touchdown before `FastPhysicsEngine:102` can use it. No collision response, no ground lock,
and the integrator descends through the world while the actor stays on the surface.

| configuration | runs | pose splits | takeoff timeouts |
|---|---|---|---|
| witness ON | 12 | **10** | 0 |
| witness OFF | 7 | **0** | **2** |

Measured directly: with the witness on, `gate=F-HIT` shows Unreal firing contacts continuously
with a textbook ground normal while `gate=G-TICK` reports `collided=0` and the body sinks past
2 m. With nothing polling, the same fixture logs `collided=1`, `C-GROUND-LOCK ENGAGED`, and lands.
**It also explains the rate** — 1.7% on Blocks vs 70–90% on CitySample: Blocks re-fires contacts
densely enough that physics usually catches one between polls.

⚠️ **"Turn the witness off" is NOT the fix.** Without any reader the flag is never cleared, the
engine re-responds to a contact that keeps being re-reported, and the vehicle is pinned to the
ground: 2 takeoff timeouts in 7 runs, against 0 in 12. The theft was masking a second defect —
see `SIM-43`. The fix needs a read that observes WITHOUT consuming, leaving the engine the sole
owner of the reset.

### ✅ THE FIX, BUILT AND VERIFIED (2026-08-31)

`patches/cosys-airsim/0012-collision-flag-consumed-by-physics-not-observers.patch` — applied by
the build (top level, inside the `*.patch` glob). Two lines, both in **plugin** sources:
`PawnSimApi::getCollisionInfoAndReset()` stops resetting (name kept, so AirLib's RPC binding is
unchanged and becomes read-only), and a new `PawnSimApi::clearCollisionFlag()` is called from
`MultirotorPawnSimApi::updateRenderedState` right after the contact is handed to the physics body.
`watch_collisions.py` now scores on the monotonic `collision_count` instead of the one-shot flag.

**Verified on `citysample-gate1`, 3 seeds, witness ON** — the configuration that split 10 of 12:

| | before | after |
|---|---|---|
| pose splits | 10 of 12 | **0 of 3** |
| worst split | 24.75 m | **0.665 m** |
| `G-TICK collided=1` | 14 of 3,598 ticks | **715** |

**A first attempt cost a whole gate and did nothing:** it edited the RPC binding in
`AirLib/src/api/RpcLibServerBase.cpp`, and AirLib ships as a **prebuilt static library**
(`AirSim.Build.cs:53`), so UnrealBuildTool never compiles it. Headers are compiled; `AirLib/src`
is not. Worklog: `docs/worklog/2026-08-31-sim27-the-fix-and-what-it-uncovered.md`.

**NOT COMMITTED YET** — see `SIM-44`. Seed 2 of the verification gate failed
`timeout in state takeoff`, and the cause is not the fix: the aircraft was stuck 4.88 m up in
continuous contact with `FastGeoSurrogateActor_0`. That is a real collision it used to fly
straight through, because the witness was consuming nearly every contact on this world.

### The proposed fix (2026-08-31) — needs sign-off before any code

**Every writer of the flag, grepped:** `PawnSimApi.cpp:289` sets `has_collided = true` on a hit;
`PawnSimApi.cpp:510` (`getCollisionInfoAndReset`) sets it false. **Nothing else clears it**, and
that function is called from exactly one place — the `simGetCollisionInfo` RPC binding
(`RpcLibServerBase.cpp:435`). So upstream's design makes an *external observer* responsible for
clearing a flag the *physics engine* depends on. That is the whole defect; `SIM-27` and `SIM-43`
are its two faces.

**Part 1 — move the reset from the RPC to the physics handoff.** `MultirotorPawnSimApi::
updateRenderedState` already copies the contact into the body (`setCollisionInfo`). Clear
`has_collided` immediately after that copy, and drop the reset from `getCollisionInfoAndReset`.
The engine then receives every contact exactly once, no observer can steal one, and nothing
depends on an external reader — which fixes both faces at once.

**Part 2 — the witness stops needing the one-shot flag.** With Part 1, `has_collided` is true for
at most one render tick, so a 20 Hz poller would miss almost everything. `CollisionInfo` already
carries `collision_count`, which is **monotonic and never reset**. Rewrite `watch_collisions.py`
to score on increments of that counter instead. It can then poll as often as it likes, and the
gate's collision verdict stops being coupled to physics timing at all.

**Why not the alternatives:**
- *A second, non-consuming RPC* (`simGetCollisionInfoNoReset`): leaves the engine still dependent
  on someone calling the consuming one, so `SIM-43` survives. Rejected.
- *Reading contacts from the renderer log* (as `lidar_drops.py` does): no vendor patch, and the
  lines exist — but it also leaves nobody clearing the flag, so `SIM-43` survives. Rejected for
  the same reason.
- *Polling more slowly*: reduces the race without removing it, and the failure is already
  70–90% per seed on CitySample. Rejected.

**Verification when it lands:** `citysample-gate1`, 3 seeds, witness ON — the configuration that
split 10 of 12. Plus a Blocks seed for regression, and specifically watching for takeoff timeouts,
which is what `SIM-43` predicts if Part 1 is got wrong.

**Cost:** a real divergence in a vendored tree (two files), carried in `patches/cosys-airsim/` and
re-applied on every plugin build. Worth it — the alternative is a harness that cannot observe
collisions without breaking flight.

**Everything below this line predates the finding.** The gate-A/B/C analysis, the "it is gate B"
conclusion and the `0009` downward-trace patch were all aimed at a cause that was not the cause;
`0009` is reverted from the deployed plugin. Kept, not deleted, because the wrong turns are
recorded in the worklog and are the instructive part.

**Previous status:** 🟢 **UN-PARKED 2026-08-28 by the owner** — *"lets clear your context and start on
sim-27."* Active work. It was PARKED 2026-08-18 together with `SIM-32`; that parking is
superseded. `SIM-32` stays parked.
**Step 2 of the plan below is DONE (2026-08-28)** — the split now ends the run in ~1 s and VOIDs
the seed with a named fault instead of a 240 s `timeout in state land`. Steps 1 and 3 are open,
and both need the simulator: step 1 is one throttled log plus one seeded flight, and it decides
what step 3 should be.

### START HERE — 2026-08-28

Read this section first; the rest of the entry is the history it rests on.

**Why it came back:** the symptom recurred on its own during `SIM-38` — `citysample-sensors-seed1`
(2026-08-27) failed `timeout in state land` with a **107.9 m** split. That run is the freshest
evidence and its artifacts are on disk:

```
out/citysample-sensors-seed1-landing.jsonl     1189 probe samples, 237.7 s
out/citysample-sensors-seed1-chase.mp4         chase video, 233.2 s
out/citysample-sensors-seed1.json              outcome + failure_reason
```

> ⚠️ **THOSE ARTIFACTS WERE OVERWRITTEN ON 2026-08-29** by re-flying the same scenario and seed
> for step 1. `run_scenario.py` clears its artifacts up-front by design — a stale file reported as
> this run's evidence is worse than none — and the tag is `<scenario>-seed<N>`, so a re-run of the
> same seed lands on the same paths. The trace, result JSON, chase video and MCAP bag are gone.
>
> **What survives:** `out/sim27-evidence/2026-08-27-citysample-sensors-seed1-landing.PARTIAL.jsonl`
> — 427 samples, `t=0.02..85.06 s`, up to and including the fault record at `dz = 1.71 m`, salvaged
> from a replay run while building the step-2 detector. The ~760 samples carrying the split out to
> 107.9 m are lost. Every NUMBER quoted in this entry and in
> `docs/worklog/2026-08-28-sim27-naming-the-split.md` predates the loss and still stands; it is the
> raw artifact that is gone, not a conclusion.
>
> **Rule earned:** archive before re-flying a seed whose artifacts a ticket cites, or fly it under a
> distinct scenario tag. See `SIM-41`.

| | Blocks (same day, same probe) | CitySample |
|---|---|---|
| max \|phys_z − pose_z\| | **0.114 m** | **107.949 m** |
| final `pose_z` / `phys_z` | 0.702 / 0.702 | 0.757 / **108.706** |
| verdict | PASS 0.784 m | `timeout in state land` |

**NEW EVIDENCE — the ticket's own open question, partly answered.** Below, this entry says the
surrogate hypothesis needs *"per-contact timestamps showing the collisions clustering inside the
descent window — not yet checked."* The chase video's burned-in UE log shows the counter at
`Collision#147` (t≈95 s) and `Collision#1240` (t≈225 s), **each line naming
`FastGeoSurrogateActor_0`**, against a descent window of 83.5–237.7 s. That is ~1100 contacts with
the named actor inside the window, ~8/s, sustained. **Caveat:** two readings of a running counter
off a video, not a per-contact log with identity per contact — the right class of evidence,
pointing hard the right way, but not yet "proven".

**READ FROM SOURCE (2026-08-27), not observed — this is the thing to measure first.**
`AirLib/include/physics/FastPhysicsEngine.hpp`. Only one branch stops a descent: the ground lock at
**:228**, which zeroes velocity, snaps to the contact point and calls `body.setGrounded(true)`.
Reaching it needs both of:

```cpp
// :141  -- early return, no collision response at all
if (collision_info.normal.dot(next.twist.linear) >= 0.0f) return false;
// :156  -- kAxisTolerance = 0.25f  (:466)
const bool is_ground_normal = Utils::isApproximatelyEqual(std::abs(normal_body.z()), 1.0f, kAxisTolerance);
// :163
if (is_ground_normal && is_landing) { ... ground_collision = is_ground_normal; }
```

So *"is this the ground?"* is answered **entirely from the collision normal**. `EnableGroundLock`
defaults **true** (`SimModeWorldBase.cpp:70`), so it is on — there is no switch to flip.
A coarse HLOD proxy plausibly supplies an off-axis normal; Blocks' flat plane does not, which is
why Blocks cannot express this fault at all. **Which of the two gates actually aborts is UNMEASURED.**

### The plan

1. ⚠️ **PARTLY ANSWERED — and the 2026-08-29 conclusion below is CORRECTED (2026-08-30).**
   Gate B is **one** mechanism, not **the** mechanism. Across six instrumented splits: **one**
   seed rejected on the normal (`abs_nz` 0.0000–0.0009, 295 times, no lock), and **five** passed
   gate B with `abs_nz = 1.00000`, **engaged the ground lock**, and split anyway. So the dominant
   failure is DOWNSTREAM of the lock: it engages at touchdown and is then lost, while the actor
   stays blocked by geometry — which grows a split at exactly `MPC_LAND_SPEED`. The next suspect
   is the release path (`setGrounded(false)`, near `:351`, upstream-commented *"Losing ground lock
   due to body_wrench"*): during AUTO.LAND PX4 still commands thrust, and a wrench test that
   releases the lock every tick fits every observation. **UNMEASURED — instrument it before
   writing another fix.** The original entry, wrong only in how far it generalised, follows.

   ~~ANSWERED 2026-08-29 — it is GATE B, the collision-normal test.~~ Three CitySample seeds
   (`citysample-gate1-seed{1,2,3}`, cold stack per seed), **3 of 3 split**, all caught live by the
   step-2 detector and VOIDed. Seed 3, timestamped: **295 consecutive B-gate failures over 141 s**
   with `abs_nz` between **0.00000 and 0.00086** against `kAxisTolerance = 0.25`, each followed by
   `gate=C-NO-LOCK ground_collision=0 lock_enabled=1`, while the integrator accelerated from
   0.684 to **2.452 m/s**. `abs_nz ≈ 0` is a normal perpendicular to vertical — a **wall**, not a
   floor. Healthy touchdowns in the same session report `abs_nz = 0.99999–1.00000` and
   `C-GROUND-LOCK ENGAGED`, so the populations are **1.00000 vs 0.00027**: there is no tolerance to
   tune, and `kAxisTolerance` must NOT be touched. `lock_enabled` was 1 throughout and gate A never
   rejected the contact, so both are exonerated — **the fix belongs at the `is_ground_normal`
   decision and nowhere else**, which is the shape step 3 already had. Caveat: seeds 1 and 2 were
   captured without timestamps, so only seed 3 is quoted as the measurement; timestamps belong in
   the probe's own output, not in how it is captured.
   Previously: 🟡 **PARTLY MEASURED 2026-08-29 — instrumented, flown once, not yet answered.** Worklog:
   `docs/worklog/2026-08-29-sim27-which-gate-rejects-the-ground.md`. Probe:
   `patches/cosys-airsim/experimental/0008-sim27-groundlock-gate-probe.patch` (logging only,
   applied to the CitySample world's plugin and built in; pristine binary kept at
   `AirSimBackups/sim27-pre-probe/`, md5 `a77bfe1c`).
   **Settled:** 513 `SIM27` lines appeared, so the engine loaded the patched binary — the
   shadowing question the file checks could not answer.
   **Measured, and it cuts against the leading hypothesis:** on a HEALTHY CitySample landing
   gate B reports `abs_nz = 0.99999` against `kAxisTolerance 0.25` — a textbook ground normal,
   `normal_body = (0.002, 0.003, -1.000)`, `is_landing = 1`, `lock_enabled = 1`. A-gate contacts
   are 330 resting-ground (`dot = 0.00000`, `nextvel = 0`) and **180 wall normals**
   `(-1.000, -0.003, 0.000)`, which prevented nothing on this flight.
   **NOT answered:** the split did not reproduce (~1 in 10 per seed), so the FAILING case has
   still never been seen with instrumentation attached — and the first probe could not have
   reported gate C anyway: one throttle timer was shared by every call site, and gate B's line
   (microseconds earlier, same call) always suppressed it. Fixed to per-gate timers and rebuilt.
   **Next: THREE CitySample seeds, under distinct tags.** Agreed with the owner 2026-08-29.
   Three, not ten: the CitySample rate is **~70–90% per seed** (a 10-seed CitySample gate split on
   9 of 10, and 7 of those traces trip the step-2 detector on replay), so three seeds carry ~97%
   odds of catching at least one failure. An earlier note in this session said "~1 in 10" — that
   was the **Blocks** figure (1.7%, where the fault essentially cannot occur) and it was wrong for
   CitySample. Distinct tags because re-flying `citysample-sensors-seed1` is what destroyed the
   evidence above. **Needs a flight → ask the owner first.**
2. ✅ **DONE 2026-08-28 — the split is a named fault.** Worklog:
   `docs/worklog/2026-08-28-sim27-naming-the-split.md`. `SplitWatch` (`probe_landing.py`) trips on
   `dz >= 1.0 m` held `>= 1.0 s` over `>= 3` samples while descending (`vz >= +0.1`, and `dz > 0`
   rather than `|dz|` — the failing trace itself shows −0.279 m of skew while climbing). It writes
   a fault record into the trace; `SplitAbort` (`run_scenario.py`) tails that file **on the host**
   — `/out` is bind-mounted, so no second RPC consumer near the read-and-reset
   `simGetCollisionInfo` — and writes `<tag>-abort.json`, which `offboard_control` polls each tick
   and fails on **before** its state timeout. Through `_fail()`, not a signal: `pkill -INT` raises
   `KeyboardInterrupt` past `_write_result`, and all nine recorded splits flew **4/4 waypoints**
   first, which is the evidence that the aircraft was not at fault. The seed is **VOID**, not FAIL
   (owner's call, same as the stale-origin check); `run_gate.py` prefers that reason over a sensor
   void, since a run stopped mid-mission records nothing on a requested sensor as a *consequence*.
   **Verified without flying:** replayed over the 91 `*-landing.jsonl` traces in `out/` (49,732
   samples, 0.9 s) — trips on **9 of 9** runs recorded as `timeout in state land`, **0 of 82**
   successes, 37–153 s earlier than the timeout; worst descending gap on a non-tripping trace
   0.255 m. 16 new off-target tests, suite 226 pass.
   **FLOWN 2026-08-28 (Blocks, seed 1, owner-approved):** PASS 4/4, `max_pose_split_m` **0.1667 m**,
   no fault, no abort file — the false-positive case, which is the one that would void good runs.
   Blocks cannot produce the fault, so the abort handshake was exercised separately on the live
   stack with a hand-written abort file: the controller failed on its first tick in `wait_for_fcu`,
   before any arm command, and wrote the reason verbatim into its result JSON. Stack torn down and
   verified. A CitySample seed has still never been flown against this code — the true-positive
   path is proven only by replay.
   **`/review high` ran 2026-08-28 and its four findings are fixed:** a non-dict abort file raised
   `AttributeError` out of the timer callback (now `isinstance` first); a malformed one was
   silently ignored, so the run still timed out (bad *content* now stops the flight, only a failed
   *read* retries); the RPC sampling skew is **systematic**, not transient — `dz` carries
   `vz × gap` from two sequential calls, so the probe now records the gap and the detector
   subtracts the worst case it could explain (re-scored: still 9/82); and `_probe_summary` matched
   the substring `"fault"` where the watcher checks the field. Suite 231 pass.
   **Known limitation:** the detector is phase-blind, so a split on a descending waypoint leg is
   still reported as *landing surface rejected* — plumbing controller state into the probe costs
   more than the wording is worth today.
3. **THE ACTUAL FIX: stop inferring ground from a collision normal.** Trace downward from the
   vehicle; blocking geometry within a few cm + slow descent ⇒ ground-lock. World-agnostic, which
   is what *bring your own `.uproject`* requires. Patch in `patches/cosys-airsim/`.
   **ATTEMPTED AND NOT VERIFIED (2026-08-30).**
   `patches/cosys-airsim/0009-ground-lock-from-a-downward-trace.patch` implements shape A (owner's
   choice): `bool is_ground` on `CollisionInfo`, set by a 50 cm downward trace in
   `PawnSimApi::onCollision`, read by the engine as `collision_info.is_ground || <upstream normal
   test>` — additive, so worlds where the normal test works are untouched. It builds and it does
   what it says. **It does not fix the fault:** re-flying `citysample-gate1` at 3 seeds after the
   change split 3 of 3 again, because on those seeds gate B was already passing and the lock was
   already engaging. The patch addresses the minority mechanism only. Keep it, do not present it
   as the fix, and do not commit it as working code until a run passes.
   **UNBLOCKED 2026-08-29 by step 1's measurement, and constrained by it:** the failing contacts
   report `abs_nz ≈ 0.0003` where healthy ones report `1.00000`, so (a) do not widen
   `kAxisTolerance` — no threshold separates those populations usefully; (b) gate A and
   `EnableGroundLock` are exonerated, so the change belongs at `is_ground_normal` (`:156`) alone.
4. **Optional, fits `SIM-36`:** a landing-site precondition — trace down from the planned landing
   point before arming and refuse if it is a proxy or an unloaded cell.

**Explicitly NOT the fix:** raising `LNDMC_Z_VEL_MAX` (PX4 default **0.25 m/s**,
`land_detector_params_mc.c:64`). PX4 is not wrong — it reads 0.697 m/s because the body really is
descending. Note `MPC_LAND_SPEED` 0.7 is deliberately *above* that threshold: PX4 descends faster
than its own "stopped" gate because it expects **the ground** to stop it. Papering over that masks
real failures and splits the sim PX4 from the real Pixhawk, which this repo runs as one tree.

**Trap for step 3 — there are TWO AirLib trees.** `AirLib/` is tracked; 
`Unreal/Plugins/AirSim/Source/AirLib/` is gitignored (`.gitignore:285`) and regenerated by
`build.sh:165` (`rsync -a --delete AirLib Unreal/Plugins/AirSim/Source`). Patch `AirLib/`, then
**re-run the build** and verify the string appears in the plugin copy. Patching and not rebuilding
gives a clean build of code that is not yours.

**Also still true:** `SIM-30`'s pause-and-probe stays the answer for the *other* face of this —
geometry that is real when you land on it and gone a minute later (`SIM-32`, parked).

---

**Previous status:** ⏸️ PARKED 2026-08-18 by the owner, together with `SIM-32` — *"let's park
SIM-27 and SIM-32 for now, don't bring it up again unless the issue happens."* The mechanism is
understood and written up (`docs/worklog/2026-08-17-two-gates-blocks-passes-city-does-not.md`).

**Previously:** 🟡 open — found **2026-08-09** by the 10-seed gate on `main` @ `f153384`.

**RATE CORRECTED 2026-08-17 — it is not ~1.7%.** A 10-seed CitySample gate reproduced the split on
**9 of 10** seeds, eight of them between **27.767 m and 28.682 m**, every one descending at
`vz ≈ 0.694–0.699` against `MPC_LAND_SPEED = 0.7`. Six split for *exactly* 29% of their trace. The
~1.7% figure came from Blocks, where the fault essentially cannot occur — **the sample-size problem
was never the obstacle, the world was.** For contrast, 40 cold Blocks seeds the same day: zero
splits, zero ground repairs, zero stale origins, 40/40 PASS.

**Why ~28 m:** 40 s of descent at 0.7 m/s. That is the state timeout, not a physical floor — the
vehicle never touches down, so the split grows until the harness stops asking. The number is the
timeout looking back at us.

**The actor it rests on is named:** `FastGeoSurrogateActor_0` — the same far-field surrogate that
made `SIM-32`'s streaming gate release 0.4 s early. Leading hypothesis, **not proven**: the surrogate
carries collision the integrator does not honour as ground, so the actor jams on it while physics
keeps integrating downward. That would make `SIM-27` and `SIM-32` one defect with two faces, and it
is a better target than either ticket alone. Confirming it needs per-contact timestamps showing the
collisions clustering inside the descent window — not yet checked.

**Seed 7 is the lever.** The only seed with **no** split (0% of samples) was the only one struck by a
traffic car, `vz = -1.814`, ascending. An external impulse appears to break the stuck state. One
sample, but it is a testable clue rather than a curiosity.

**Caveat, per `SIM-36`:** that run flew a Blocks-declared scenario in CitySample, silently. It does
not affect the split — a landing-physics defect does not care which square was flown — but it does
affect the collision counts quoted alongside it.

**This entry was rewritten the same day.** Its first version asserted "the vehicle lands through
the ground" as established fact and cited the flight video as confirmation. The video does not
confirm it — see *What the imagery actually shows*. The original reading was wrong in two
specific ways, both recorded below, because the mistakes are more instructive than the tidy
version was.

### What is solid

Seed 5 of 10 failed with `timeout in state land`, and the timeout is a **symptom**: the descent
never terminated, so the vehicle never disarmed, so the state ran out its 60 s budget.

- The mission itself was **perfect**: 4/4 waypoints, errors 0.770–0.777 m, the best of all ten.
- **Collisions 0, LiDAR drops 0** — so not an impact and not lost sensor data. That can be said
  positively rather than by elimination, which is what `SIM-22` and `SIM-24` were built for.
- AirSim's physics state reports the vehicle descending at a steady **0.694 m/s** — exactly
  `MPC_LAND_SPEED` — from 20 m to **~30 m below its own takeoff surface**, still descending when
  the recording ended. It took off from solid ground (`dist_bottom` 0.10 m at t=0).

### What the imagery actually shows — and the two claims that were wrong

**The rendered view looks like a normal landing.** At a physics-reported 30.20 m below the
takeoff surface, the front camera shows the Blocks cubes still *resting on the horizon*. Thirty
metres beneath them they would be far overhead. Frame hashes four seconds apart are all
different, so the stream is **live**, not a frozen last-good-frame.

Two things the first write-up got wrong:

1. **"Two independent sources agree."** They are not independent. PX4's EKF is fed by AirSim's
   simulated sensors, which come from AirSim's physics body — the bag and the burned-in ground
   truth trace to **one** source. Their agreement proves far less than was claimed.
2. **"The bottom camera shows blank void."** Seed 1 *landed successfully* and its bottom camera
   is the same uniform cream. That was never evidence of anything.

### So what it is

Not "it fell through the ground" — that is no longer supported. What is supported is that
**AirSim's physics body and the rendered pose disagree**: physics says 30 m down, the render says
landed. Which one the vehicle "really" followed is open.

That is arguably worse than the original diagnosis. If physics and imagery can diverge, then any
perception result gathered during such a run is describing a world the vehicle was not in — and
nothing currently detects it.

### 2026-08-12: PX4 is exonerated, and the finding is worse than a bad estimate

The obvious worry — "PX4 thinks it is falling, that is a bad sign" — was investigated and **PX4
is not at fault.** Its estimator is healthy and self-consistent through the whole descent:

| | |
|---|---|
| reported `vz` | +0.703 m/s |
| measured `dz/dt` | +0.694 m/s |
| EKF `z` / `vz` resets | **0** |
| `z_valid`, `v_z_valid` | `True` throughout |

It reported a descent because every sensor it had said descent. It was lied to, not broken.

**And it could not have known better.** AirSim synthesises every sensor PX4 receives — IMU, GPS,
barometer, magnetometer, distance, LiDAR — from the one physics integrator state. Checked
specifically for the rangefinder, since "add a distance sensor" is the obvious mitigation:

```cpp
// UnrealSensors/UnrealDistanceSensor.cpp — getRayLength()
Vector3r start = pose.position;              // the PHYSICS pose
UAirBlueprintLib::GetObstacle(actor_, ...);  // actor_ only supplies the World
```

The ray starts wherever the integrator thinks the vehicle is. Point that 30 m underground and the
ray starts underground too. **No sensor you could add creates an independent signal**, so the
mitigation does not exist at the sensor level.

**Exactly two things read the Unreal ACTOR instead of the integrator:**

```cpp
FVector PawnSimApi::getUUPosition() const { return params_.pawn->GetActorLocation(); }
```

- the **cameras**, which are components on that actor — which is why the flight video was the
  only place the discrepancy ever surfaced, and why "it looks like it landed" was the
  observation that broke the first diagnosis;
- **`simGetVehiclePose`** → `getPose()` → `getUUPosition()` → `GetActorLocation()`.

So the sharp statement is not "physics and render disagree". It is: **the simulator holds one
source of truth for state and one unrelated source for imagery, with nothing reconciling them.**
A divergence is invisible to the entire flight stack by construction, and detectable only by
comparing those two RPCs or by eye.

That is why `probe_landing.py` is now wired into `run_scenario.py` for **every** run rather than
kept as an investigation tool: the actor-vs-integrator comparison is the only cheap independent
witness the stack has. On a healthy landing the two track within **0.07 m** (measured), so a split
is unambiguous.

### 2026-08-12: an attempt to FORCE the mechanism — negative

The mechanism above is read out of the source, not observed. So rather than wait for a ~6% event,
the condition it needs was commanded directly: arm, climb to 5 m, then hold a setpoint at **+8 m**
— eight metres *below* the floor — for 45 s, with the probe at 10 Hz.

If a swept move can be blocked while the integrator keeps going, this is where it should show.

| | |
|---|---|
| commanded | +8 m below the floor, held 45 s |
| reached | **+0.702 m** — resting ground level, and stopped there |
| max \|phys_z − pose_z\| | **0.0563 m**, transient, during motion |
| deepest `phys_z` / `pose_z` | **+0.702 / +0.702** — identical |

**The two poses never split.** The ground lock held, the integrator did not sink, and 934 samples
produced no divergence at all. The simple form of the mechanism — "push down and the actor blocks
while physics continues" — is **not** how this behaves normally.

What that rules in and out:

- **Ruled out:** a general, easily-provoked decoupling. The normal path is robust under sustained
  downward command.
- **Still possible:** a rare *miss* of the touchdown collision event, after which ground lock never
  engages. That is consistent with `col_ts` being edge-triggered and with only 2 collision events
  appearing across a whole session.
- **Caveat on this test:** a position hold is not AUTO.LAND. PX4's position controller bleeds
  thrust as it settles, whereas the failing run was a constant 0.7 m/s descent. Close, not
  identical, so this weakens the hypothesis rather than killing it.

Net: after 20 reproduction attempts and one deliberate forcing attempt, the mechanism remains
**unobserved**. The probe now runs on every flight precisely because that is the realistic way to
catch it.

### 2026-08-12: a second forcing attempt, and a defect found in the tooling instead

The position-hold test was not AUTO.LAND, so it was redone properly: **40 real
`VEHICLE_CMD_NAV_LAND` touchdowns**, probe at 10 Hz. Short hops on purpose — if the trigger is a
missed touchdown event, what matters is the number of touchdowns, not the height.

| | |
|---|---|
| landings | **40/40 clean**, 13.7–13.9 s, near-zero variance |
| probe samples | 9,787 |
| max \|phys_z − pose_z\| | **0.2104 m** — one sample, at −2.5 m/s, i.e. RPC sampling skew |
| samples > 1.00 m | **0** |
| collision events | **47 across 40 landings** — touchdown fires reliably |

So the split does not occur in normal landings, and contact events are **not** being missed.

**Then a real defect turned up, in the RPC itself:**

```cpp
// RpcLibServerBase.cpp:435
getVehicleSimApi(vehicle_name)->getCollisionInfoAndReset();
// PawnSimApi.cpp:507
state_.collision_info.has_collided = false;      // cleared ON READ
```

`simGetCollisionInfo` is **read-and-reset**, and `FastPhysicsEngine.hpp:102` needs that same
one-shot flag to apply its collision response. A poller can therefore steal the touchdown flag
from the physics. That looked like the answer — so it was tested by polling at **100 Hz** during
**36 more landings**. All clean. The engine's `body.isGrounded()` alternative and Unreal's
re-firing of hit events during sustained contact evidently repair a stolen flag, so this is not
the cause either.

**But it is still a live hazard, and it caught this ticket's own tooling.** `probe_landing.py`
was about to be wired into every run while also calling `simGetCollisionInfo` — a *second*
consumer racing `watch_collisions.py` (20 Hz), which is what decides gate PASS/FAIL. That would
have let the probe silently eat impacts the witness needed, reintroducing exactly the blindness
`SIM-22` exists to prevent. The call was removed before it shipped, and `watch_collisions.py` is
now documented as the sole owner of that RPC.

### 2026-08-12: 40 cold gate seeds in the exact failing configuration

The previous attempts were criticised, correctly, for volume in the wrong configuration: 88 of
them were persistent-stack short hops with no video, no witness and no waypoint mission. Only 18
runs had ever matched the conditions that produced the failure. So 40 more were run that did —
cold stack per seed, 20 m, four waypoints, video and witness both on, probe capturing throughout.

```
seeds 40   passed 40   SR 100.0%   voids 0   met=True
wall clock 130 min   lidar drops 0   worst error 0.775-0.831 m
probe: 20,750 samples, max |phys_z - pose_z| = 0.1122 m
        (that sample taken at -3.12 m/s -- RPC skew between two calls, not a split)
```

**Not reproduced, and the actor/integrator divergence has still never been observed.**

The rate estimate drops accordingly:

| | |
|---|---|
| cold gate seeds in the failing configuration | **58 total, 1 failure** |
| point estimate | **1.7%** (was 5.6%) |
| P(0 in these 40 \| the old 5.6% estimate) | 0.10 — so 5.6% is now unlikely |
| 95% upper bound over the 48 since | ~6.2% (rule of three) |

Roughly **1 in 60**, consistent with it appearing on the very first 10-seed run and never again
in 48 attempts. Forcing it is no longer a sensible use of hardware time; the always-on probe and
the recorded `vehicle_land_detected` are the plan.

### Where the root cause stands

Unresolved, and now well bounded. Across **~100 landings** in four experiments — 12 full missions,
8 cold gate seeds, 40 AUTO.LAND cycles, 36 more under 100 Hz flag-stealing — the failure has
**never recurred** and the actor/integrator split has **never been observed**. Every cheap
hypothesis has been tried and none survived:

| hypothesis | verdict |
|---|---|
| fell through the ground | refuted by the imagery |
| PX4 estimator fault | refuted — self-consistent, zero resets |
| tight `state_timeout_s` | ruled out — 25 s needed of a 60 s budget |
| swept move blocks actor while physics runs on | not reproducible under deliberate forcing |
| a poller stealing the collision flag | not reproducible at 100 Hz over 36 landings |

The realistic path is no longer forcing it but catching it: the probe now runs on every flight,
and `/fmu/out/vehicle_land_detected` is recorded.

### Quantitative evidence of the divergence

PSNR between two front-camera frames of the failing run, versus a real descent over the same
21 s span (higher = more identical):

| | span | PSNR |
|---|---|---|
| seed 5, across a physics-reported 23 m of descent | 21 s | **26.11 dB** |
| seed 1, a genuine descent | 21 s | **13.17 dB** |

A real descent transforms the view. Seed 5's barely changed while the integrator claimed 23 m of
altitude. Frame hashes 4 s apart all differ, so the stream was live, not a frozen last frame.

### A recording gap, now closed

The bag held `vehicle_local_position` and `vehicle_status_v1` but **not
`/fmu/out/vehicle_land_detected`** — the one topic that states why PX4 did not consider itself
landed. Added to the scenario's `record_topics`.

### A tight timeout exists, and is NOT the cause

`a7a1aae` doubled `takeoff_altitude_m` 10 → 20 and left `state_timeout_s` at the 60.0 it has had
since the first commit, halving the landing margin (~4.8× → ~2.4×). Worth fixing on its own, but
a 20 m AUTO.LAND needs ~25 s of that 60 s — raising it would only buy a longer descent that still
never terminates.

---

## `SIM-28` — the vehicle falls ~80 m during every bring-up, and PX4 latches its origin mid-fall

**Status:** 🟡 **open** — found **2026-08-12** by the 40-seed gate while looking at something
else; mechanism identified **2026-08-13**. Split out of `SIM-10`, whose claim it corrects.

**The headline number changed as this was investigated.** It presented as a systematic 9.13 m
origin offset. That number turned out to be an artifact: the vehicle is *falling* when PX4
samples, so 9.13 m is just where the fall had reached. The entry keeps both readings, in order.

`sim_up.sh` checks the EKF origin after bring-up and restarts PX4 if it is stale. Across 40
consecutive cold bring-ups it fired **40 times out of 40**:

```
VOID: EKF origin is STALE: ref_alt 114.16 m vs GPS 123.28 m = 9.12 m apart (tolerance 1 m)
offset across 40 samples: min 9.111  max 9.168  mean 9.126 m
```

**57 mm of spread over 40 samples** is what first made this look like a fixed geometric offset
rather than a timing problem. It is neither: the vehicle is falling at a repeatable rate from a
repeatable height, so a sample taken at a repeatable moment lands on a repeatable altitude. A
tight distribution can mean "deterministic timing" just as easily as "constant offset", and the
two are only distinguishable by watching the quantity move — see 2026-08-13 below.

### Why it was invisible

The repair works. `sim_up.sh` restarts PX4, the second attempt is sane to 0.000 m, and the gate
reports **zero VOIDs** — so every report looks clean and nothing draws attention to a defect
firing on 100% of bring-ups. It cost `SIM-10` a wrong "done".

### Why it is worth fixing rather than tolerating

- Every bring-up pays a PX4 restart it should not need — measurable wall-clock across a 40-seed
  gate.
- The repair is two attempts deep (`attempt 1/2`). A run that needed a third would VOID, and
  nothing currently reports how close to that margin a run came.
- A stale origin is the documented trap that once read as a control bug for a full day
  (`SIM-09`). Leaving the underlying cause in place keeps that trap loaded.

### 2026-08-12: measured — the floor is NOT at Z=0

Measured on a default spawn: vehicle body at rest NED `+0.582`, contact point with `Ground` at
NED `+0.900` (the 0.32 m between them is landing gear). **The Blocks floor sits 0.9 m BELOW Unreal
`0,0,0`.** So `Z=0` releases the vehicle 0.9 m above the floor rather than on it — worth knowing
on its own, since `sim_up.sh` refuses a positive `Z` without `--allow-below-origin`, which makes
`Z=0` the lowest legal spawn and it is already airborne.

`ref_alt` also tracks the spawn height 1:1 — releasing 10 m higher moved it by +9.96 m:

```
spawn Z=0    : ref_alt 114.172  vs GPS 123.284  =  9.112 m apart   (stale, restart needed)
spawn Z=-10  : ref_alt 124.130  vs GPS 123.299  =  0.831 m apart   (PASSES — no restart)
```

> **An earlier version of this section decomposed the 9.11 m into two "constants" (−7.83 m and
> +1.87 m) and called the first one the real defect. That was wrong** — arithmetic on a moving
> target, as the next section shows. It is recorded here rather than deleted because the mistake
> is the instructive part: three stable-looking numbers across two configurations invited a
> geometric explanation, and the thing they were measuring was not stationary.

### 2026-08-13: what is actually happening — the vehicle FALLS during bring-up

PX4 latches its origin from **GPS, not the barometer**. Measured post-repair: `ref_alt` 123.314
matches `sensor_gps altitude_msl_m` 123.314 exactly, while `vehicle_air_data baro_alt_meter` reads
123.249 — so baro and GPS agree to 65 mm and the barometer cannot be the source of a 9 m error.

A PX4 **restart** always latches correctly: GPS reads the right altitude from its first sample.
The fault only occurs on the **first** boot, during initial bring-up. Sampling `sensor_gps` from
that first boot shows why:

```
gps=118.593 -> 114.261 -> 108.967 -> 103.589 -> 98.372 -> 93.332 -> 88.472
    -> 84.152 -> 79.293 -> 73.717 -> 68.681 -> 63.286 -> ... -> 41.004
    -> 123.288      <- snaps back
ref_alt latched at 114.14   (the SECOND sample of that fall)
```

**The vehicle genuinely falls ~80 m in AirSim's physics during bring-up and is then reset to its
spawn position.** PX4 boots into the middle of that fall and takes its origin from whatever
altitude the vehicle happens to be passing through.

That reframes everything above:

- **9.13 m was never a meaningful quantity.** It is simply where the fall had got to when the EKF
  initialised. The 57 mm spread across 40 runs measures how reproducible the *timing* is, not a
  geometric offset.
- **The "−7.85 m invariant" was an artifact** of the fall being reproducible, and the `Z=−10`
  result likewise — spawning higher only shifts where the fall begins.
- The existing repair works precisely because restarting PX4 *after* the fall has resolved latches
  a settled GPS.

**Same family as `SIM-21`**, where a vehicle with no collision geometry beneath it fell forever.
Here the fall is arrested and reset rather than permanent. Whether it is related to `SIM-27` is
open and should be held loosely — one recovers and one did not — but a stack that drops the
vehicle 80 m during every bring-up is worth understanding before blaming a landing.

### Two things this exposes about the check itself

- **`Z=−10` passes by luck.** The origin is still taken mid-fall there; it just happens to land
  within the 1 m tolerance. A scenario spawning at the right height would report a clean origin
  while doing exactly the wrong thing.
- **The check's reference is GPS, which is only trustworthy once the fall has resolved.** It works
  today because the error is far outside tolerance, not because the comparison is sound.

### Leads, now that the mechanism is known

- **Why does the vehicle fall at all?** It is spawned 0.9 m above the floor, not 80 m. Something
  releases it before the world's collision geometry is present, or before the pawn is placed —
  the `SIM-21` shape. Check whether the fall depth varies with world load time.
- **Why does it snap back?** Something resets the pose after the fall. Finding that reset is
  probably the fastest route to the cause, since it knows when the world became ready.
- **The real fix is ordering, not repair.** PX4 must not initialise its EKF origin until the
  vehicle is settled. `sim_up.sh` currently achieves that by restarting PX4 afterwards, which
  works but pays a restart on every bring-up and is two attempts deep before it VOIDs.
- Worth re-measuring in a different `.uproject`: if the fall depth changes with the world, it is
  load-time dependent, which would localise it immediately.

---

## SIM-29 — Chase-camera video as a scenario artifact

**Post-capture compression landed 2026-08-18.** Capture keeps `-preset ultrafast` because
encoding competes with the renderer and this repo does not accept "two passing flights" as
evidence that capture leaves flight timing alone — so `record_chase.sh stop` re-encodes
afterwards instead. **Measured, and it inverts the usual x264 trade:** `veryfast` is both the
fastest and the smallest (17.5 MB / 43 s) against `slow` (25.2 MB / 78 s), because the source
carries ultrafast's blocking artifacts and slower presets spend bits reproducing them. A 232 s
CitySample capture goes 200 MB → 17.5 MB. The original is never discarded until the re-encode's
duration is verified; `--no-compress` skips it, and the **gate path passes it** — 43 s per seed
is ~29 min across 40 seeds, four times the mpdecimate pass already disabled there.

**`SIM-36` follow-on, same day:** `world:` now expands environment variables, so a scenario for
a user's world can say `${DRONE_SIM_WORLDS}/CitySample/CitySample.uproject` instead of one
machine's absolute path — which would otherwise force `--force-world` and stain the run's
provenance with a "forced mismatch" for the correct world. First such scenario:
`scenarios/citysample-updown-30m.yaml`.

**Status:** 🟢 **first slice LANDED 2026-08-13** — capture works from the repo alone; the
`run_scenario.py` integration is still open. The throwaway probe image is gone: `xvfb`, `ffmpeg`
and `x11-utils` now live in `docker/unreal.Dockerfile` (178 MB on a 57.4 GB base, measured), so
there is **no extra image and no extra container**. `sim_up.sh --display` runs the renderer on an
Xvfb screen; `scripts/record_chase.sh start|stop|status` grabs it.
Evidence: [`worklog/2026-08-13-sim29-chase-camera-via-virtual-display.md`](worklog/2026-08-13-sim29-chase-camera-via-virtual-display.md)

**The problem.** A gate run produces an MCAP bag, a result JSON and metrics — and nothing a human
can watch that shows *the aircraft*. Every camera in the graph is vehicle-mounted, so the one
object you want to see is the one object that can never be in frame. That gap cost real time
during `SIM-27`: the argument over whether a landing "looked correct" could not be settled by
looking, because no recording showed the drone.

AirSim has a chase camera and it is **already running** — `ViewMode` defaults to `FlyWithMe` for
a multirotor. It is unviewable only because `sim_up.sh` launches the engine with
`-RenderOffScreen`, so the view is rendered to nothing. There is no RPC binding for
`AirSimCameraDirector` (`ECameraDirectorMode` is viewport-only), so `simGetImages` cannot reach
it at any resolution.

**What was proven.** Give the engine an Xvfb display instead of `-RenderOffScreen`, and grab the
screen with `ffmpeg -f x11grab`. The chase view records, with the drone in frame. Measured on
`square-10m` seed 1 (`success, 4/4 waypoints`, twice), 1920x1080, distinct frames counted with
`mpdecimate` — because `x11grab` re-emits the last frame when the screen has not changed, so its
nominal rate proves nothing:

| | rate during the 90 s flight window |
|---|---|
| `simGetImages` (existing path) | ~13-14 Hz, resolution-independent |
| x11grab, encoding x264 1080p60 | **30.6 fps** (2756 distinct frames) |
| x11grab, no encoder (control) | **32.0 fps** (2877 distinct frames) |

**The control is the load-bearing measurement.** Encoding costs **1.3 fps, 4.2%** — so ~31 fps is
the engine's own render rate under flight load, not contention with the encoder. Capture is
effectively free. This also means the number will move with GPU load and world complexity; 31 fps
is Blocks on the 3080, not a constant.

Idle windows read 0.1-7.8 fps distinct, which is correct and worth remembering: a parked drone
does not change the screen, so **any average taken across a whole run understates the flight**.

**Why this beats the readback path** — it never touches it. `simGetImages` blocks on a GPU->CPU
readback that stalls the render thread (`SIM-23`); x11grab reads a screen the engine has already
drawn, and costs the simulator nothing.

**What landed:**

- **`docker/unreal.Dockerfile`** — `xvfb`, `ffmpeg`, `x11-utils` added to the existing late
  root-only apt layer, so nothing expensive below it is invalidated. `xdotool` and
  `x11-xserver-utils` were **trimmed** from the probe's set: the capture grabs the whole screen,
  so nothing needs to locate a window, and Xvfb's geometry is fixed at start. The layer asserts
  that **the X server RUNS** — it starts one, connects with `xdpyinfo`, checks the geometry and
  tears it down — not merely that a binary exists.
- **`sim_up.sh --display`** (env `DISPLAY_MODE`, `DISPLAY_NUM`, `DISPLAY_GEOM`). Off by default.
  Waits on `xdpyinfo` rather than sleeping, because Xvfb forks before it accepts clients and
  Unreal dying on an unready DISPLAY gives no usable diagnostic.
- **`scripts/record_chase.sh start|stop|status`** — refuses to record a stack brought up without
  a screen (otherwise it silently captures a black rectangle), SIGINTs rather than kills so the
  mp4 finalises, chowns the artifact back (`SIM-26`), and reports **both** grabbed and distinct
  frame counts.

**Verified end to end**, not by a clean build. Seven `square-10m` flights, all `success, 4/4
waypoints`: four proving the capture itself (106.6 / 106.1 / 105.9 / 105.9 s, last recording 7696
grabbed / 2944 distinct over 128.3 s), then three proving the integration — `SIM_CHASE_VIDEO=1` on
a display stack (seed 7, chase mp4 beside the MCAP), the same stack without the flag (seed 8, no
chase file), and a **headless** stack with the flag set (seed 12, warns and skips, flight
unaffected). The display-mode frame was checked visually against the Blocks world after the
`:99` collision was fixed, not merely counted.

**Second slice LANDED** — `run_scenario.py` integration, plus a bug it exposed:

- **`SIM_CHASE_VIDEO=1`** starts the grab before the flight and stops it in the same
  `try/finally` that owns the bag and the landing probe. The mp4 lands as
  `out/<scenario>-seed<N>-chase.mp4`, beside the MCAP and the existing RPC video, and is
  surfaced as `chase_video` in the run JSON. **Opt-in**, unlike the RPC video: it needs
  `--display`, and at ~63 MB/run a 40-seed gate adds ~2.5 GB.
- **A second video, not a replacement.** `watch_video.py` records what the drone *sees*; this
  records what it *does*. Different questions, both kept.
- **`sim_up.sh --display` now bind-mounts `out/` into the renderer**, so the capture is written
  straight to its final path — no staging in the container overlay, no `docker cp` of a file
  that can be GBs. Headless renderers do not get the mount.
- **The distinct-frame count is skipped in the gate path** (`stop --no-distinct`). The
  `mpdecimate` pass decodes the whole file, ~10 s per capture — ~7 minutes across 40 seeds, for
  a per-seed number nobody reads.

**The bug that integration exposed — the display number was stack-global.** Every container here
shares ONE network namespace, and an X server binds an **abstract** unix socket, which Linux
scopes to the *netns*, not the filesystem. `docker/qgc-entrypoint.sh:9` has owned `:99` since the
Gazebo era, so `DISPLAY=:99` inside the **renderer** resolved to **QGroundControl's** Xvfb. On a
headless stack — where the renderer has no X server at all — the recorder captured QGC's map view
and wrote it out as `<tag>-chase.mp4`. **A plausible-looking artifact of entirely the wrong
thing, which is worse than a black rectangle: a black frame reads as broken, a map reads as
evidence.** Fixed two ways, because either alone would leave the trap armed:

- the renderer moved to **`:77`**, and
- both `record_chase.sh` and `run_scenario.py` now require a **local `Xvfb` process** in the
  renderer, not merely that `xdpyinfo` answers — because on a shared netns, "a display answers"
  never meant "the display is ours".

- **Does display mode change flight behaviour?** Three runs passed 4/4, which is not evidence of
  no effect on timing. Needs a seeded comparison against headless before display mode is used for
  anything the gate's numbers depend on. This is why it is opt-in.
- **Disk — smaller than first stated.** The earlier note framed this as 0 → ~2.5 GB, which was
  wrong: `out/` **already** holds **2.0 GB** of per-seed video from the existing `simGetImages`
  path (~40 MB × ~50 files, measured with `du`). Chase video at ~63 MB per run adds ~2.5 GB on
  top of a 40-seed gate. Still worth a policy, but it is a ~2× increase on a cost the repo
  already pays, not a new class of one.
- **Does it hold in a user's own world?** Measured only in Blocks, which is trivial geometry, and
  the ~31 fps will move with world complexity and GPU load.

---

## SIM-30 — Hold the vehicle until World Partition streaming completes

**Status:** 🟢 **THE OFFICIAL APPROACH for the falling vehicle, as of 2026-08-16 — approach
chosen, success rate NOT re-measured.** Deliberately not ✅: this entry's own bar is *"done means a
success rate, not a success"*, and no N-run campaign has been run since. What happened is that the
owner chose the approach over `SIM-32`'s gate: *"let's use the simPause method as the official solution for now."*
`SIM-32` attempted to prevent the fall rather than repair it, and its release predicate was measured
and ruled out (see that entry); this one ships, and City Sample flies on it. Revisit `SIM-32` later,
most likely after moving worlds onto NVMe.

**Original status:** 🟡 **partly landed 2026-08-13 — and it uncovered something larger.** `sim_up.sh` gains
`ensure_grounded` (env `STREAM_PAUSE_MAX_S`, `STREAM_PROBE_EVERY_S`), which runs **after**
`wait_for_sim_link` and — since PR 56 — **pauses physics** until a probe shows the vehicle
resting, rather than holding it at spawn while it falls. But the headline is not that step:

**THE SETTLE CHECK HAD NEVER RUN — TWO INDEPENDENT FAULTS, BOTH SILENT.**

1. **`docker exec` without `-i` does not attach stdin**, so the heredoc feeding `python3 -` was
   discarded: python read EOF, executed nothing, exited 0. The `|| die` could never fire. This hit
   `wait_for_settled_vehicle` (pre-existing) and the first version of `ensure_grounded` (copied
   from it). The tell was there all along — the script never printed its own `settled at z=…`
   line, and nobody noticed a check that only ever succeeds.
2. **`msgpack` was not installed in the engine image**, so once `-i` was added the check died with
   `ModuleNotFoundError`. It could not have worked even if stdin had been attached.

Fixed: `-i` at both call sites, `python3-msgpack` in `docker/unreal.Dockerfile` with an import
assertion in the layer.

**The consequence reaches `SIM-28` and `SIM-10`.** The settle wait exists to stop PX4 initialising
its EKF origin before the vehicle settles. It never ran. With it running:

| | stale EKF origin |
|---|---|
| `SIM-28`, 40 cold seeds, settle check dead | **40 of 40** |
| Blocks, 3 cold bring-ups, settle check live | **0 of 3** |
| CitySample, cold, settle check live | **0 of 1** (sane first try, no PX4 restart) |

**Three runs is not forty.** This is a strong mechanism plus a small sample, not a closed ticket —
re-run the 40-seed gate before claiming `SIM-28`. But it explains why "the settle-wait alone was
NOT sufficient" was recorded there: it was never *tried*.

**Original evidence for the hold itself:** one successful hand-run; documented baseline 2 of 3.

**This finishes what `patches/cosys-airsim/0005` deliberately left open.** That patch registers the
vehicle pawn as a World Partition streaming source, which is what makes cells load at all — and
its own closing line names the remaining work:

> A proper fix has to hold the vehicle until streaming around it completes rather than racing it.

**The race.** Cell streaming takes seconds (`GenerateStreaming` measured 7–22 s upstream, **15.4 s**
here with WorldPartition init at **28.5 s**, the slow end because the 113 GB world is on the
spinning 7 TB disk). The vehicle begins falling on the first physics tick. If it passes the ground
plane before the cells beneath it activate, the run is lost.

**What is new, and why retrying is not enough.** After **seven minutes** of falling, teleporting the
vehicle back to the origin *still* found no ground. **The streaming source follows the pawn** — a
falling vehicle loads empty cells 1.5 km beneath the city while the origin it needs unloads. So the
race is **unrecoverable once lost**: waiting cannot fix a run, only a fresh bring-up can. Bring-up
attempts on CitySample this session: **3 fell, 0 flew** before intervention.

**Proven by hand:** re-setting the pose to the spawn every 0.2 s for 45 s, then releasing:

```
released -- watching:
  t= 0s  z=  -1.3001  vz=  8.585
  t= 1s  z=   0.7566  vz=  0.000      <- resting on the ground
```

PX4 was then restarted, the origin came up sane (`ref_alt 122.932 vs GPS 122.932`), and
`square-10m` flew **4/4 waypoints** (errors 0.796 / 0.761 / 0.778 / 0.775 m) with the chase camera
recorded.

**Two ways to build it.**

- **The proper fix — gate physics in the plugin.** Extend `0005`: in `AFlyingPawn::BeginPlay`, after
  enabling the streaming source, keep the pawn inert until streaming around it completes, then
  release. UE exposes `UWorldPartitionSubsystem::IsStreamingCompleted()`; **the plugin currently
  calls nothing like it** — grepped, there is no streaming-completion check anywhere in it. This
  removes the race rather than surviving it, and needs no RPC polling or arbitrary dwell. Cost: the
  AirSim plugin must be rebuilt **per world tree** (each `.uproject` carries a real copy, not a
  symlink), and CitySample is a 113 GB A2 project that compiles from `Source/`.
- **SUPERSEDED 2026-08-15 — it is now pause-and-probe, and `simPause` was the right answer
  after all.** The pose-hold below is kept for the record because its failure is the reason.

  **The pose-hold failed in exactly the case it existed for.** When World Partition blocks the
  UE game thread, the holds are never applied: measured on CitySample, three 30 s holds returned
  the **identical** `z` and `vz` thirty seconds apart, because the RPC was serving stale values
  from a frozen simulator. A hold cannot work while the thread that would apply it is stalled.

  **`simPause` was rejected on an assumption that turned out to be true.** The claim was that UE
  keeps streaming while AirSim is paused — reasoning, not measurement, so it was not used. It
  has now been measured: paused 150 s the vehicle still fell on release; paused 420 s it landed
  at `z = 0.756`. The difference is only duration, which is what streaming-while-paused predicts.

  **When to release is not predictable, so it is measured.** Two signals were tried and rejected
  before landing on the third:

  | Signal | Verdict |
  |---|---|
  | `simTestLineOfSightBetweenPoints` | **false positive.** Reports GEOMETRY, not landable ground — World Partition streams HLOD proxies a ray hits and a vehicle falls through. It said "ground"; the vehicle then fell 37 m |
  | `simListSceneObjects(".*")` | enumerating a city exceeds the RPC timeout and poisons the connection |
  | **unpause ~1.2 s and read `vz`** | works. A wrong guess costs a second of falling and is undone by `reset()`, which is what makes it repeatable |

  **The budget is wall clock, not an attempt count** (`STREAM_PAUSE_MAX_S`, default 600 s): a
  stalled game thread makes each RPC take an unpredictable time, so counting attempts would mean
  a different amount of waiting on every machine and world.

  **The simulator is never left paused** — the release is in a `finally`, because a paused sim
  looks exactly like a hung one to everything downstream and PX4 would be fed a frozen sensor
  stream.

  Verified against the shipped code: a vehicle dropped where no cells exist was detected, paused,
  probed four times (three still falling, the fourth on ground) and released at `z = +0.755`,
  with `simIsPaused` False afterwards. Blocks is unaffected and takes a one-read no-op path,
  bring-up 41 s.

- **The superseded interim — the pose-hold, kept for the record.** `ensure_grounded` calls
  `reset()` first (which returns the vehicle to its `BeginPlay` spawn with zero velocity), then
  pins it at *that* pose for the hold duration while cells load, then verifies and retries. Resetting
  first is what makes the hold pose and the final pose the same by construction —
  `PawnSimApi::resetImplementation` teleports to `state_.start_location`, **not** to wherever the
  vehicle was being held, so holding first and resetting last streamed one cell and dropped the
  pawn into another (`review, PR 51`).

**`simPause` was considered and NOT used.** It is bound over RPC (`RpcLibServerBase.cpp:103`) and
would avoid velocity accumulating during the hold, but it rests on an unverified assumption — that
**UE keeps streaming while AirSim is paused**. `simPause` stops AirSim's physics loop rather than
the UE game thread, so it *should*, but that is reasoning and not a measurement. It also runs into
this project's recorded trap that pausing interacts badly with capture (`never simPause before
simGetImages`). The pose-hold needs no such assumption, and `reset()` removes the velocity problem
that made pause attractive.

**Done means a success rate, not a success.** Cold bring-ups on CitySample scored the way the flight
gate scores: N runs, judged by **resting z**, not by whether the level loaded. One hold working is
not a fix.

**Also found while investigating:** `worlds/BlocksBuild` on the 7 TB drive carries a plugin copy
**without** `0005` — a stale per-world build, same family as the plugin-shadowing trap.

---

## SIM-31 — Scenarios that state their world, their pose, and their flight envelope

**Status:** ✅ **all three slices landed — closed 2026-08-14.** Slice three (GPS waypoints) merged with `gps_to_home_enu()` in `run_scenario.py`, `tests/test_gps_waypoints.py`, and the worklog `docs/worklog/2026-08-14-sim31-gps-waypoints.md`; it needed **no controller change**. This status line sat stale at "two of three" until 2026-08-16 — corrected on sight, since a stale plan is a broken rule.

**Original status:** 🟡 two of three slices landed 2026-08-13. Flight envelope and origin/pose are
built and flown; **GPS waypoints are still open**.

| Slice | State |
|---|---|
| Flight envelope (`limits:`) | ✅ `scripts/apply_px4_params.py`, applied before arming, read back, recorded |
| Origin GPS + spawn pose | ✅ `apply_spawn.py` gains `Pitch`/`Roll` and `OriginGeopoint`; `sim_up.sh --origin` |
| GPS waypoints | ✅ converted host-side against PX4's EKF origin — **no controller change needed** |

**All three slices are in.** GPS waypoints turned out not to need the controller at all: PX4 has no
global setpoint message, so a lat/lon has to become a local coordinate somewhere, and doing it in
`run_scenario.py` — once, before the flight — keeps the flight code untouched and puts the
conversion next to the provenance that records it. The maths is PX4's own azimuthal equidistant
projection (`MapProjection::project`) reproduced against its own sphere constant, so the harness
lands on the coordinate the autopilot would compute, not merely a close one.

**Verified by round trip:** a 10 m square expressed as four GPS coordinates converted back to
exactly `[10,0,20] [10,10,20] [0,10,20] [0,0,20]` and flew **4/4 waypoints**, errors 0.801 / 0.769
/ 0.789 / 0.783 m — indistinguishable from the same square declared in ENU. The run JSON records
`waypoints_gps`, `ekf_ref` and `waypoints_enu_flown`, so a result can be re-derived rather than
trusted.

**Known limitation, written down rather than guarded:** the conversion is pinned at one moment. If
PX4 re-initialises its EKF origin mid-flight the converted waypoints are stale, because they were
computed against the old reference. Acceptable for a single sortie, not for a long one.

**Measured, and it settles the frame question.** A scenario declaring
`origin_geopoint: 37.4123, -121.995, 50.0 m` produced a PX4 EKF reference of
`37.4123278, -121.9948484, 51.28 m` — **13.8 m horizontally and 1.28 m vertically away from the
declared origin.** So converting a GPS waypoint against `OriginGeopoint` instead of
`ref_lat`/`ref_lon` would land it ~14 m off, an error shaped exactly like a control bug. The
design asserted this; it is now a measurement. **What the 13.4 m east is made of — level offset
from the world origin, GPS init bias, or both — is not yet explained.**

**Envelope, measured on CitySample, same seed:**

| | waypoint errors (m) | wall |
|---|---|---|
| unlimited (12 m/s) | 0.762 / 0.756 / 0.763 / 0.761 | 112.0 s |
| `velocity_xy_max_mps: 0.5` | **0.060 / 0.062 / 0.066 / 0.061** | 137.4 s |

An order of magnitude tighter — which means the baseline's ~0.76 m is largely approach speed, not
controller quality. It also proved that **the envelope and the time budget are one decision**: at
the baseline's `state_timeout_s: 60` the slow run failed 3/4 with `timeout in state waypoints`
while tracking beautifully, because the budget covers the whole sequence and 40 m at 0.5 m/s needs
~88 s. `scenarios/square-10m-slow.yaml` carries both; the baseline is untouched so its numbers stay
comparable.

Feasibility was checked against the actual build rather than assumed — see "verified before
designing" below.

Today a scenario can say where to fly (`waypoints_enu`) and how tightly to score it. It cannot say
**where on Earth the world is**, **where the vehicle starts**, or **how fast it may fly**. All three
are currently either CLI-only, hard-coded, or absent — so two runs of "the same scenario" can differ
in ways the scenario file does not record.

**Scope, as five capabilities:**

| Capability | Today | Work |
|---|---|---|
| Origin GPS | `OriginGeopoint` is a real `settings.json` key, currently `null` | plumb it — `sim_up.sh` already rewrites a run-time settings copy for `--spawn` |
| GPS waypoints | **no global setpoint exists in PX4's uORB API** | convert lat/lon → local NED in the controller |
| Initial pose | `--spawn X,Y,Z,YAW`, CLI-only, no pitch/roll | move into the scenario, add pitch/roll |
| Acceleration limits | **nothing** — no PX4 parameter is set anywhere in this repo | `MPC_ACC_HOR`, `MPC_JERK_MAX` |
| Velocity limits, linear + angular | **nothing** | `MPC_XY_VEL_MAX`, `MPC_Z_VEL_MAX_UP/DN`, `MPC_YAWRAUTO_MAX`, `MC_YAWRATE_MAX` |

**Verified before designing, against the images that actually run:**

- All six parameter names exist in this PX4 v1.16.0 build
  (`build/px4_sitl_default/src/lib/parameters/px4_parameters.hpp`).
- The **`px4-param` shim is present**, so a running SITL instance can be reconfigured after boot —
  PX4 starts as `./bin/px4 -s etc/init.d-posix/rcS -d`, with no interactive console.
- `OriginGeopoint` is absent from `sim/ue5/settings.json` (reads `null`), and the `PX4` vehicle
  block carries **no** `X`/`Y`/`Z`/`Yaw` keys — the spawn is injected at run time by `sim_up.sh`.

**THE FRAME TRAP, which is the one thing to get right.** `OriginGeopoint` tells *AirSim* where the
world sits on Earth; PX4's simulated GPS derives from it; PX4's **EKF origin** then latches from that
GPS at init. They are linked but **not interchangeable**. A GPS waypoint must be converted using
**PX4's own reference** (`ref_lat`/`ref_lon`/`ref_alt` on `/fmu/out/vehicle_local_position`), never
using `OriginGeopoint` directly — the two differ by whatever the EKF latched, which `SIM-28` has
already shown can be metres off and, before this week's settle-check fix, was wrong on 40 of 40
bring-ups. Converting against the wrong reference produces a waypoint error that looks like a
control problem.

**Proposed scenario schema** — every key optional, absent means today's behaviour:

```yaml
origin_geopoint:            # where the world sits on Earth (AirSim OriginGeopoint)
  latitude: 47.641468
  longitude: -122.140165
  altitude_m: 122.0

spawn:                      # vehicle initial pose. NED metres; Z NEGATIVE is up
  x: 0.0
  y: 0.0
  z: 0.0
  yaw_deg: 0.0
  pitch_deg: 0.0            # new -- --spawn cannot express these
  roll_deg: 0.0

mission:
  waypoints_gps:            # alternative to waypoints_enu, converted via the EKF origin
    - {lat: 47.641500, lon: -122.140100, alt_m: 20.0}

limits:                     # PX4 params, applied after boot and BEFORE arming
  velocity_xy_max_mps:    5.0     # MPC_XY_VEL_MAX
  velocity_up_max_mps:    3.0     # MPC_Z_VEL_MAX_UP
  velocity_down_max_mps:  1.5     # MPC_Z_VEL_MAX_DN
  accel_horizontal_mps2:  3.0     # MPC_ACC_HOR
  jerk_max_mps3:          8.0     # MPC_JERK_MAX
  yaw_rate_max_dps:      45.0     # MPC_YAWRAUTO_MAX and MC_YAWRATE_MAX
```

**Limits belong in PX4, not in our controller.** The controller sends position setpoints and PX4's
position controller enforces the envelope. Clamping our own setpoints instead would be a limit the
autopilot does not know about — it would still plan and accelerate as if unbounded, and the number
in the scenario would describe the harness rather than the aircraft.

**READ BACK EVERY PARAMETER SET.** `px4-param set` on a misspelled name is not an error, and a
scenario that silently failed to apply its envelope would report a flight it never flew. Set, then
`px4-param show`, then fail loudly on mismatch — the same standard `docker/unreal.Dockerfile` uses
for asserting its own layers.

**Provenance, and a defect this fixes.** The run JSON must record what was actually applied: origin,
spawn, limits, and **the world**. Today it records `scenario: square-10m` and nothing else about the
environment — so the City Sample flights of 2026-08-13 produced result files that do not say they
were flown in City Sample, under a scenario whose `world:` key says Blocks and whose description
says "an empty world, no obstacles by design". `resolve_world()`'s own docstring warns about exactly
this ("a run could silently contradict its own scenario and the report would not mention it"), and
`--no-restart` walks straight through the warning: the world is resolved and then never applied.

**Done means:** a scenario declaring all five, flown, with the run JSON showing the applied values;
a deliberately bad parameter name failing the run rather than being ignored; and a measured
difference — a low `velocity_xy_max_mps` must produce a visibly slower flight, or the knob is
decorative.

---

## SIM-36 — A scenario's declared world can be silently overridden

**Status:** ✅ **done 2026-08-18.** `resolve_world()` now compares the scenario's declared
`world:` against `--world` and **exits** on disagreement, naming both and explaining why it
matters (waypoints are chosen for a world and are HOME-relative, so flying them elsewhere
fails silently rather than loudly). `--force-world` overrides and is recorded as
`world_forced` in the gate report, because flying one mission across several worlds is
legitimate — it just has to be said out loud.

Verified against the exact case that went silent on 2026-08-17: `square-10m.yaml` +
`--world CitySample.uproject` now exits 1 with the mismatch message; `--force-world` proceeds;
and a matching world passes silently, including when spelled relative vs absolute. Four tests.

**Review found the other door, and it mattered more than the front one** *(PR 59)*: the guard
only fired when `--world` was passed, but `--no-restart`/`--reuse` never pass it — and that is
the flow the flight-test rule itself prescribes. Closed by asking the container: `sim_up.sh`
bind-mounts the world's directory at `/world`, so `running_world()` recovers it via
`docker inspect`, returning `""` when docker cannot answer so an unknown neither masquerades
as a match nor blocks a run. Also fixed there: `world_forced` reported the flag rather than the
fact (true even with no `--world` at all), `world: default` got a mismatch message whose remedy
was impossible, and the guard and the provenance each had their own copy of "is this the same
world" — now one `same_world()`. Worklog:
`docs/worklog/2026-08-18-sim36-a-scenario-belongs-to-a-world.md`.

**The other half — bring-your-own-world means bring-your-own-scenario — is documented rather
than enforced**, because the harness cannot know where a landing site is in someone's world.
`scenarios/README.md` says what to change when adapting a mission, and `docs/worlds.md` sends
the world-bringer there. The item singled out is the **landing point**: `square-10m.yaml`
returns to its takeoff corner, which is harmless in an empty box and is exactly how a landed
aircraft ends up under a crowd in a city — which is what `SIM-35` was parked into this ticket
for.

**Original status:** 🔵 open, raised 2026-08-17 — and it invalidated part of a gate run the same day.

`resolve_world()` (`scripts/run_scenario.py:391`) is `cli_world or scenario["world"]`. The CLI wins
and **nothing compares the two**. Its own docstring says the baseline scenario is *"an empty world,
no obstacles by design", and its results mean nothing if it is flown somewhere else* — then the code
permits exactly that without a warning. It guards "no world named at all" and not "the world
contradicts the scenario".

**Measured:** the 10-seed CitySample gate on 2026-08-17 ran `scenarios/square-10m.yaml`, which
declares `world: …/Blocks.uproject`, against CitySample via `--world`. **Zero warnings logged.**
A 10 m square at 20 m altitude, *relative to HOME*, landing back on a city street — a mission
designed for an empty box, flown into traffic and crowds. The collision failures in that run are
therefore at least as much a wrong-pairing artefact as a defect in the stack.

Waypoints being HOME-relative is why it is silent: the square is geometrically valid anywhere, so
nothing fails loudly. It simply means nothing about the world it was flown in.

**The work:**

1. **Disagreement is an error**, not an override — with an explicit opt-out (`--force-world`) for
   the deliberate case, which must then be recorded in the run's provenance.
2. **Bring-your-own-world means bring-your-own-scenario — this is now the headline of this ticket**,
   with `SIM-35` parked into it *(2026-08-18)*. The project's stated purpose is flying your own
   `.uproject`; that has to arrive with a scenario declaring that world and **waypoints chosen for
   it** — a route between real buildings, and a landing site that is not a traffic lane. Most of the
   crowd/traffic collisions that looked like a scoring defect were really an empty-box mission flown
   into a city. Fixing the pairing removes them at the source; only what survives that is a genuine
   scoring problem.
3. Consider **world-frame waypoints** as an option. HOME-relative coordinates cannot express "land
   on that roof", which is the first thing a real world wants to say.

---

## SIM-35 — The collision criterion cannot tell a crash from being walked into

**Status:** ⏸️ **PARKED 2026-08-18 by the owner** — *"a world that users provide needs to also be
bundled with a proper waypoint for testing."* The crowd and traffic collisions are a **symptom of
the wrong mission being flown in the world**, not of the scoring being too strict: a 10 m square
landing back on a busy pavement is what put the aircraft under pedestrians in the first place. A
world supplied with waypoints chosen *for that world* — a landing site that is not a traffic lane —
removes most of these contacts without touching the criterion.

**So the work moves to `SIM-36`**, which becomes the ticket that requires a world to arrive with its
own scenario. Re-open this only if collisions with dynamic actors still fail runs *after* worlds ship
with their own waypoints — at that point it is genuinely a scoring problem and not a pairing one.

**Original status:** 🔵 open, raised 2026-08-17 by the 10-seed CitySample gate.

Any contact fails the run. That is right on Blocks, where the only thing to hit is terrain. On a
populated world it means **the gate can never pass**, for reasons unrelated to flight quality.

**Measured, 10 seeds:** seed 3 collided with `BP_CrowdCharacter_C_0`/`_C_4` — pedestrians walking
into a landed aircraft — and seed 7 with `BP_vehCar_vehicle07_Sandbox_C_0`, a traffic car. Both
tracked their waypoints at 0.809–0.814 m, indistinguishable from the 40/40 Blocks runs.

Two categories are being scored identically:

| | example | is it a defect? |
|---|---|---|
| the aircraft hit the world | `FastGeoSurrogateActor_0` during descent | **yes** — this is `SIM-27` |
| the world hit a parked aircraft | crowd, traffic, after landing | **no** |

**The work:** discriminate by actor class *and* by whether the vehicle was still flying at contact
time. Note the confound recorded in `SIM-36`: some of those collisions came from flying an
empty-world scenario in a city, so fixing the scoring without fixing the pairing would paper over
the wrong thing.

---

## SIM-34 — The flight gate cannot record the chase camera

**Status:** ✅ **done 2026-08-18.** The gate records the chase camera, verified by running it:
a 2-seed Blocks gate wrote `square-10m-seed1-chase.mp4` and `-seed2-chase.mp4` (42.7 MB / 43.8 MB,
h264 1920×1080, 6041 and 6054 frames, ~100.7 s, moov intact per `ffprobe`) and populated
`chase_video` in the gate JSON on both seeds. Before the fix that field was `None` on all 40 runs.

**The fix is the coupling, not the flag.** `restart_stack` now derives `--display` from the same
`SIM_CHASE_VIDEO` the recorder reads, so "asked for chase but the renderer has no display" is
unrepresentable. When remembering `--display` was each caller's job, `run_gate.py` forgot — and
reported `video_written: True` while writing the one view hard stop 5 exists to reject. `--no-chase`
opts out and **prints that the run does not satisfy the chase rule**; opting out silently is gone.

**Original status:** 🔵 open, raised 2026-08-17 by the first 40-seed gate run.

**Measured:** a 40-seed run of `scenarios/square-10m.yaml` produced `chase_video: None` on **all
40** runs. `run_gate.py` writes that field into its JSON (line 343) but never sets
`SIM_CHASE_VIDEO` and never brings the stack up with `--display`, so `run_scenario.py`'s
`chase_available()` (line 203) is false every time and the chase recorder never starts. The 40
videos it *does* write are the **vehicle** camera.

**Why that is the whole problem:** hard stop 5 requires the chase camera on every flight test
precisely because *"vehicle cameras can never show the aircraft, and this project has twice been
wrong in a way only the video caught."* So the gate records exactly the view the rule exists to
reject, 40 times, and reports success.

**The work:** `run_gate.py` should bring its stack up with `--display` and set `SIM_CHASE_VIDEO=1`
(or grow a `--chase` flag defaulting on), then populate `chase_video` from the result instead of
recording a field nobody fills. Note the storage: chase videos measured ~270–290 MB each on
CitySample against ~37 MB for the vehicle camera, so 40 seeds is ~11 GB — `--no-video` should
probably grow a middle setting (chase only), and `out/` is already **74 GB** on the internal NVMe,
against the rule that archival recordings belong on the 7 TB drive.

**Until it is fixed, every gate run must say plainly that no chase video exists** rather than let
`video_written: True` imply the rule was met.

---

## `SIM-43` — ~~with nobody consuming the collision flag, the vehicle cannot take off~~ CORRECTED

**Status:** ⚠️ **REFRAMED 2026-08-31 — the original reading was wrong.** The takeoff failures are
not caused by the flag going unconsumed. With `SIM-27`'s fix in place the flag *is* consumed
correctly, and a takeoff still failed — because the aircraft was **actually colliding**, stuck
4.88 m up against `FastGeoSurrogateActor_0` with 1,399 contacts on an oblique face. It is a real
obstacle the vehicle used to pass through while the witness was eating the contacts. See `SIM-44`,
which is the live ticket; this entry stays for the measurements and the wrong turn.

**Original entry, superseded:**

**Status:** 🟡 **open** — found **2026-08-31** while proving `SIM-27`'s cause. Second defect,
masked until now by the first.

`simGetCollisionInfo` is read-and-reset and `has_collided` is a one-shot flag. `SIM-27` is what
happens when the collision witness steals it. **This is what happens when nobody clears it at
all:** 2 of 7 runs flown with no witness failed `timeout in state takeoff`, against 0 of 12 with
the witness running. Measured on the stock binary, so it is not an artifact of any local patch.

```
gate=G-TICK grounded=0 z=0.803 vz=-2.641 collided=1
```

Commanding 2.6 m/s of climb, `collided` still set, and the vehicle does not move. The engine's
guard at `:102` admits the collision path whenever `has_collided` is true and the timestamp
differs from the last response — and while the vehicle sits on the ground Unreal re-reports the
contact continuously, so a fresh timestamp always arrives.

**Why it matters for `SIM-27`'s fix.** The obvious remedy — stop the witness polling — trades a
landing defect for a takeoff one. Any fix has to keep *someone* clearing the flag while stopping
the witness from being that someone. The likely shape: a non-consuming snapshot for observers,
with the physics engine remaining the sole consumer.

**Unmeasured:** whether this also occurs with the witness at a lower poll rate, and whether the
takeoff case has a different root (the two failures are 2 of 7, so the rate is loosely bounded).

---

## `SIM-67` — lockstep can freeze the simulator for good: a race in AirSim's pause timer

**Status:** ✅ **FIXED 2026-12-22**, `patches/cosys-airsim/0012-pause-timer-race.patch`; `LockStep: true`
is the default again. Found by the harness stress test. With the patch, none of the 54 CitySample
bring-ups that reached lockstep froze; one more failed earlier, from `SIM-68`. One flight on the
rebuilt plugin passed (seed 3, 2026-12-23). Worklog `docs/worklog/2026-12-22-sim67-pause-timer-race.md`. **Still to do:** report it
upstream (ask the owner first).

**Symptom.** A bring-up dies with `no finite EKF origin appeared -- /fmu/out silent`. Proven once in
the stress test's 12 bring-ups (the forced-abort fault case). Gate seed 4 failed the same way but kept
no logs, and may have been `SIM-68`, as may SIM-59's original "lockstep stalls bring-up". The fault case kept the logs: PX4 starts healthy (home set,
"Ready for takeoff!" at +4 s), then from **+12 s** logs `simulator_mavlink poll timeout` 150 times,
and its DDS client never creates a topic (a healthy bring-up does at about +13 s). AirSim logged
"Enabling lockstep mode" once and **never** "resetting lock step mode", so its documented 1 s
recovery never ran: the update loop had stopped completely. Evidence
`out/stress-20261222/faults/abort-seed3/{px4,unreal}.log`.

**Cause, from source.** `AirLib/include/common/common_utils/ScheduledExecutor.hpp:54-70`, no lock:

```
pause(bool p)         { paused_ = p;  pause_period_start_ = 0; }          // PX4's reply, mavlink thread
pauseForTime(double s){ pause_period_start_ = nanos(); pause_period_ = s; paused_ = true; }  // physics thread
```

`sendHILSensor` calls `pauseForTime(1)` on the physics thread; PX4's actuator reply calls
`pause(false)` from the MAVLink thread (`MavLinkMultirotorApi.hpp:1628`). If the reply lands between
`pauseForTime`'s first and last store, the result is `paused_ = true` with `pause_period_start_ = 0`,
and the executor only ever unpauses through that timer (`:190`). Physics stops, no sensor message
goes out, PX4 never replies again: a permanent deadlock. Lockstep-only; the window is open on every
step, though bring-up's timing jitter makes it likeliest there.

**A second way in, and a reproduction (2026-12-22).** The timer check reads `pause_period_start_`
twice. If PX4's reply zeroes it between the reads, `nanos() - 0` looks expired and the loop calls
`pause(!isPaused())`, which now means *pause*, with no timer left. That window opens on every loop
pass while waiting. `scripts/lockstep_race_probe.cpp` drives the real header without Unreal or PX4:
the upstream one froze in 3 of 3 runs, within 1,000 steps each; with one small mutex over the pause
state it ran 196,000 steps in 20 s without freezing.

**Fix.** `pause`, `pauseForTime`, `continueForTime` and the timer check share one small mutex. It is
not `mutex_`, which the physics callback already holds when it calls `pauseForTime`. Lockstep was
off by default for part of 2026-12-22, until this was built and proven.

---

## `SIM-68` — AirSim can miss PX4's only heartbeat, and the bring-up never starts

**Status:** ✅ **FIXED 2026-12-22**, `patches/cosys-airsim/0013-listen-before-accept.patch`. Found by
the bring-up soak for `SIM-67`. 40 of 40 bring-ups were clean with both patches; the stronger proof is the
probe below. **Still to do:** report it upstream (ask the owner first).

**Symptom.** The same `no finite EKF origin` as `SIM-67`, from another cause. 1 of 15 bring-ups with
the `SIM-67` patch in place. PX4's *first* sensor read timed out one second after connecting, then
all 181. AirSim logged "Connected to SITL over TCP" but never "received first heartbeat", so it
sent no sensor data and lockstep never started. It can happen with lockstep off as well.

**Cause, reproduced.** PX4 sends one heartbeat on connecting (`SimulatorMavlink::send`). AirSim's
`createMavEthernetConnection` subscribes only after `acceptTcp()` has started the reader, so a
heartbeat in that gap reaches no handler. `scripts/first_heartbeat_probe.cpp`, on the real MavLinkCom
library: upstream's order lost 8 of 1,500; subscribing first lost 0 of 7,500.

**Fix.** Subscribe before `acceptTcp()`. Worklog `docs/worklog/2026-12-22-sim67-pause-timer-race.md`.

---

## `SIM-66` — confirm a scenario's `world_cvars` were actually applied by Unreal

**Status:** 🔵 **OPEN, filed 2026-12-22.** From the PR 72 review.

`world_cvars` reach Unreal as `-ini:Engine:[ConsoleVariables]` overrides, and the runner checks a
reused stack's command line, but nothing confirms Unreal *applied* them: an unknown name is ignored
silently. If CitySample's Traffic plugin renamed `MassTraffic.NumParkedVehiclesScale`, the override
would do nothing and seed 2 would be back against its parked truck, with no clue why.

**Tried in PR 72 and removed:** run each name as a console command over AirSim's
`simRunConsoleCommand`, then read the value Unreal prints from the container log. A live CitySample
bring-up showed **nothing** printed, for known names as for an unknown one: AirSim runs the command
through `APlayerController::ConsoleCommand` (`AirBlueprintLib.cpp`, `RunConsoleCommand`), whose
reply goes to the in-game console, not the log. Candidates: an Unreal command that writes to the
log (for example `DumpConsoleCommands`, or a log category), counting parked-vehicle actors, or a
small plugin-side RPC that reads a console variable.

---

## `SIM-64` — `sim_up.sh --down` called from a wrapper script flags the wrapper itself

**Status:** ✅ **FIXED 2026-12-22, by the harness stress test.** Reproduced: what matched was the
agent's own tool shell, `bash -c "<command mentioning sim_up.sh>"`, which is not an ancestor when
`carb` runs the job outside its process tree. The check now matches the SCRIPT a process runs
(the interpreter's first non-option argument), not any mention, and skips `-c` shells. The same
test found the opposite bug: `/proc/<pid>/exe` resolves to `python3.12`, which the filter did not
accept, so a running `run_gate.py` or `run_scenario.py` had never been detected at all. The scan is
now `find_runners()`, tested against five real processes in `tests/test_teardown_runner_check.py`,
and the report names what it matched.

Seen in six teardowns on 2026-12-21/22.

When a script runs a flight and then calls `./scripts/sim_up.sh --down`, the "detached bring-up /
runner" check reports that script as `STILL RUNNING` and exits 1 ("TEARDOWN INCOMPLETE"), although
every container, process, display and GPU check is clean. In `out/sim63/verify-seed{1,2,3}/down.log`
it is the same PID each time: the wrapper. The check cannot tell its caller from a runaway runner,
so every wrapper's teardown reads as a failure, and a real one would look the same. Fix: exclude
the calling process tree from the check, and test it with a wrapper.

---

## `SIM-65` — the simulated GPS altitude does not follow AirSim's ground truth

**Status:** 🔵 **OPEN, filed 2026-12-22.** From the SIM-63 bag.

When the physics sank the aircraft through the road at seed 2, AirSim's ground truth and PX4's
estimate went to −24 m together, while `/airsim_node/PX4/gps/gps` altitude stayed near +0.4 m
(table in `2026-12-22-sim63-seed2-lands-against-a-parked-truck.md`). The GPS is not derived from the
same position as ground truth. Harmless while the physics is sane; but it means a GPS check cannot
detect this failure, and PX4 fused a GPS that disagreed with every other sensor without flagging
it. Find where Cosys-AirSim computes the GPS altitude.

---

## `SIM-63` — seed 2 never finishes landing: PX4 thinks it is still descending, 25 m underground

**Status:** 🟡 **WORKED AROUND 2026-12-22 — parked vehicles off; CitySample gate seeds 1–3 all 2/2.
The physics fault is NOT fixed** (PR 72 review): AirSim's integrator still sinks through any
contact it does not take as ground. This removes the one obstacle that showed it in the gate; a
hand flight in CitySample (cars kept), another world or another seed can still land against a
vehicle or prop and sink. The cure stays open as `SIM-44`'s downward survey and the SIM-27 family.
It was `SIM-44`'s open half, seen from the bag.
Worklog `2026-12-22-sim63-seed2-lands-against-a-parked-truck.md`.

**PX4's estimate is right; the physics is what sinks.** AirSim's own ground truth
(`/airsim_node/PX4/odom_local`) falls in step with PX4's estimate, to −24.28 m at 230 s and still
going at −1.80 m/s. PX4 follows the physics faithfully. Throughout, AirSim reports continuous
collisions with **`BP_vehTruck_vehicle04_Sandbox_C_0`**, a parked vehicle beside the landing point
(collision #903 → #3154 between two chase frames). The rendered aircraft stops against it, while
the integrator does not accept a vehicle's side as ground and keeps descending: the SIM-27 split,
with a car instead of `FastGeoSurrogateActor`. **Seed 2 has failed `timeout in state land` in
every CitySample gate since 2026-09-01** (sim44-verify, sim45-baseline, sim45-gate, review-gate),
long before 4.0.0, lockstep or traffic-off. SIM-45 already named it: *"the parked car the
handoff names"*, at the same +1.73 m/s. Filing this as new was a miss; the backlog said so.

The original report below described PX4's estimate as drifting. It is not: it tracks the physics.

**Tested 2026-12-22 (owner-approved, SITL): parked vehicles off fixes it.** Seed 2 flown with
`MassTraffic.NumParkedVehiclesScale: 0` added to the gate scenario's `world_cvars` (a scratch copy;
the committed scenarios are unchanged): **2/2, 191.6 s**, the first seed 2 pass in a CitySample
gate since 2026-09-01. The height trace returns to take-off level and stops (−0.20 m), and the
last chase frames show an empty road where the truck stood: it was a Mass parked vehicle. Report:
`out/reports/2026-12-22-sim63-seed2-parked-off.html`.

**Landed as the default, and verified.** All four CitySample scenarios set
`MassTraffic.NumParkedVehiclesScale: 0` beside the moving-traffic setting, and
`tests/test_world_cvars.py` requires both. Flown on the committed scenario: **seed 1 2/2 (188.4 s),
seed 2 2/2 (184.7 s), seed 3 2/2 (183.5 s)**, the first fully green CitySample gate since
2026-09-01. Report `out/reports/2026-12-22-sim63-empty-streets-gate.html`; worklog
`2026-12-22-sim63-parked-vehicles-off.md`. Cost: CitySample's streets are empty during scenario
flights; flying it by hand with `sim_up.sh` keeps both kinds of car.

CitySample gate **seed 2 has failed all three flights today** (SIM-60 A/B lockstep on and off,
SIM-62 with traffic off), always "timeout in state land" after reaching both waypoints. In the
SIM-62 run the chase video shows the aircraft resting on the road between two parked cars. PX4's
own estimate ends at **z = +25.06 m (25 m below the take-off point), still descending at 1.78
m/s**, so the land detector never fires. It gets there in two steps (the altitude trace in
`out/reports/2026-12-21-sim62-traffic-off.html`): after the descent it settles about **3 m below**
take-off for over a minute with no landing declared, and from about 150 s after arming it
**oscillates and drifts** down to −25 m. Then, at 23:24:12, "High Accelerometer Bias". Seed 1
ends at z = +0.21 m and still. A displayed vehicle at rest with an estimate that keeps falling is
the SIM-27 actor/integrator-split family; the run's probe recorded a 0.5 m split, which does not
explain 25 m. Evidence: `out/sim62/seed2/` (bag, chase, PX4 and Unreal logs). First questions:
does AirSim's ground truth fall too (physics through the road, a streaming problem like SIM-30),
or only PX4's estimate (sensors); and what about this spot, between parked cars, makes it
repeatable.

---

## `SIM-62` — CitySample traffic hits the aircraft, and the gate scores it FAIL

**Status:** ✅ **DONE 2026-12-21, flown.** Owner: *"do the #62 fix"*. Moving
traffic is switched off for every CitySample scenario: scenarios declare `world_cvars:`,
`run_scenario.py` passes them to the new `sim_up.sh --cvar NAME=VALUE`, which hands them to Unreal
as `-ini:Engine:[ConsoleVariables]` overrides before the level loads.
`MassTraffic.NumTrafficVehiclesScale` is read once, when traffic spawns
(`Plugins/Traffic/.../MassTrafficVehicleSpawnDataGenerator.cpp:54`), so a console command after
bring-up would be too late. Parked cars were kept at first; `SIM-63` switched them off too.
`tests/test_world_cvars.py`.

**Flown 2026-12-21 (owner-approved, SITL), seeds 1–3 with traffic off:** the argument reached
Unreal's command line in all three. (Parked cars were kept here; `SIM-63` later switched them off
too.) **Seed 1 2/2** (it had failed both A/B flights to a car at
the spawn point), **seed 3 2/2**, **seed 2 failed again at landing**. Seed 2 was **never
traffic**: the A/B write-up blamed it on traffic wrongly. It is now `SIM-63`.

In 8 gate flights, 4 were lost to CitySample's traffic, on both sides of the A/B alike. Seed 1: a
moving car drives into the aircraft at the spawn point, and PX4 logs accelerometer bias, then
"timeout in state takeoff" (also the first SIM-59 attempt). Seed 2: "timeout in state land",
first read as traffic and later shown not to be (`SIM-63`). The chase videos are
in `out/sim60/ab/`. These are the environment, not the stack, yet `run_gate.py` scores them
**FAIL**, which breaks VOID ≠ FAIL. Options: turn the traffic simulation off in the gate's world
configuration (cheapest, and the gate is a flight gate, not a traffic test); move the spawns and
landing points off the roadway; or detect a collision with a moving actor and score it VOID.
Decide which, then re-fly seeds 1–3.

---

## `SIM-61` — is the GPU-LiDAR cheap enough to turn back on?

**Status:** ✅ **ANSWERED 2026-12-21 — no, it stays off.** Measured at the SIM-57 view on
5.8-v4.0.0: frame **97 ms on vs 62 ms off** (Draw 90 vs 20 ms), the same ~+35 ms penalty as on
3.4.1. Dropping the unread captures was not where the cost lay; the depth captures per 60° slice
are. Lowering `RotationsPerSecond` is the lever, if a lighter LiDAR is ever wanted. Worklog
`2026-12-21-sim60-lockstep.md`.

SIM-57 turned the GPU-LiDAR off because it rendered the scene three extra times a frame, two of
them for outputs nobody read; 84 → 54 ms per frame at the same CitySample view. Cosys-AirSim
5.8-v4.0.0 renders the segmentation and intensity captures only when they are enabled, so the
LiDAR should now cost one extra capture per slice, not three. Measure it the same way SIM-57 did
(`stat unit` and `stat scenerendering` at the identical view, perception matched), and decide
from the number. Re-enabling it also exercises the re-cut 0006, which so far has only compiled.

---

## `SIM-60` — make PX4 lockstep work, now that Cosys-AirSim 4.0.0 really enables it

**Status:** ✅ **DONE 2026-12-21 — `LockStep: true` is the default** (worklogs `2026-12-21-sim60-lockstep.md` and `2026-12-22-sim60-lockstep-ab-and-default.md`). The owner chose it after
the A/B below (*"I do want lock step to be on"*). What it gives and does not: AirSim and PX4 on
one clock, with no in-flight resets in any flight; it does not make runs repeatable, because the
controller is wall-clocked. Running the ROS 2 graph on sim time would be a separate ticket.

With `LockStep: true` on 5.8-v4.0.0 the stack stalls at bring-up: AirSim logs "Enabling lockstep
mode", PX4 connects on 4560 and sets its lockstep start time, then logs
`simulator_mavlink poll timeout 0, 25` on every cycle -- no HIL sensor message ever arrives, so
`/fmu/out` stays silent and no EKF origin appears. Suspects to check first, cheapest first: the
bring-up's own pause-and-probe (`SIM-30` pauses physics, and a paused lockstep sim never steps);
`ClockType: SteppableClock` versus what 4.0.0 expects; and which side is meant to send first.
Done when a gate flight passes with lockstep on, and timing is shown to be repeatable.

**Progress 2026-12-21 (no flights yet).** Lockstep bring-up **works on Blocks** (0 PX4 poll
timeouts) and **on CitySample** (4 lockstep resets in the first 19 s, then steady). The SIM-59
stall did not reproduce. Best guess: a cold-cache first run, or `simPause` sharing lockstep's
pause flag.

**Flown 2026-12-21 (owner-approved, SITL):** CitySample gate seed 1 with lockstep on, **2/2**,
189.9 s. Lockstep held from arming to landing; its two resets were during bring-up. Pose split
0.80 m (0.38 m without lockstep), one run each. Left: a repeat flight to show repeatable timing,
then decide the default.

**Repeat flown 2026-12-21:** 2/2 again, lockstep unbroken in flight. The two flights match in
**wall** time (landing within 0.12 s) but differ by a steady ~1 s in **PX4** time: the mission
comes from a ROS 2 node on wall-clock timers, so lockstep (AirSim↔PX4 only) cannot make the run
repeatable on its own. Pose split 0.80 / 0.66 m with lockstep, 0.38 m in the one run without.
**Recommendation: keep `LockStep: false` as the default** until the ROS 2 graph runs on sim time
(new ticket). Awaiting the owner's decision before closing.

**A/B 2026-12-21 (owner: "do a/b"), 8 flights.** Outcomes identical per seed on both sides: seeds
1 and 2 failed **both ways**, seed 1 to CitySample traffic (`SIM-62`) and seed 2 to a landing
fault later shown not to be traffic (`SIM-63`); seed 3 and a LiDAR-loaded seed 1 passed both ways. No in-flight lockstep resets or PX4 sensor timeouts in any run, and no
pose-split effect. The mission is wall-paced (landing at 73.2 s ± 0.1 in every run), and slow
frames do not slow PX4's clock even without lockstep, because AirSim's physics runs on its own
3 ms thread. **Recommendation, on evidence: keep `LockStep: false`.**

---

## `SIM-59` — upgrade Cosys-AirSim 5.8-v3.4.1 → 5.8-v4.0.0

**Status:** ✅ **DONE 2026-12-21** — pinned at 5.8-v4.0.0 (`70a0fd1f`), built from the repo and flown.
Owner: *"let's continue"* after SIM-58, on the plan recorded in the PR 68 report.

**Result.** Plugin, Blocks, CitySample and the `drone-sim/ros2` wrapper all rebuilt at the new
SHA, and the same three checks as PR 68/69 passed on CitySample: gate seed 1 **2/2 waypoints**
(186.5 s, split 0.38 m), a manual sortie **4/4** with a clean landing, the SIM-58 forced
failure **8/8**. Four things it took that the survey did not predict:

- **Lockstep is real now, and it stalls the stack.** AirSim logged "Enabling lockstep mode" for
  the first time in this project; PX4 then sat on `simulator_mavlink poll timeout` and `/fmu/out`
  never spoke. `LockStep` is now `false` in `settings.json`, which is how every earlier flight
  actually ran. **Follow-up: make lockstep work** -- it is the reason for the upgrade, so it
  stays open, as SIM-60.
- **`setup.sh` and the Blocks copy were missing from the quickstart**; both now documented.
- **`inject_airsim.py` refused `assets/CitySample`** -- its vendor/ guard covered the whole repo.
  Narrowed to allow the gitignored `assets/` only, with tests.
- **The first gate attempt was hit by CitySample traffic** at the spawn (chase video: a moving
  car tipped the aircraft; PX4 "High Accelerometer Bias", take-off timeout). The re-flight of
  the same seed passed; traffic is not deterministic.

**Why.** 4.0.0 (5 Dec 2026) fixes, upstream, four things this repo has been living with:
PX4 lockstep cleared on connect (upstream issue 129, our SIM-09 "lockstep is dead code" trap);
data races in the ROS 2 node; the GPU-LiDAR rendering segmentation and intensity captures nobody
reads (SIM-57's finding -- upstream's own comment calls it "a whole wasted scene render per
slice"); the ROS 2 node crashing on an empty image response.

**Survey, done before any code.** The 4.0.0 tag still carries `ros2/`, so one SHA pins both halves.

| patch | on 4.0.0 | plan |
|---|---|---|
| 0001 callback group | applies | keep; upstream's race fix is locks, ours serialises callbacks; safe together |
| 0002 camera_info frame id | applies | keep; upstream still omits the vehicle prefix |
| 0003 per-timer groups | applies | keep, as 0001 |
| 0005 World Partition streaming source | applies with new paths | regenerate for `Source/AirSim/{Public,Private}` |
| 0006 GPU-LiDAR empty readback | **does not apply** | re-cut for the slice sweep: a failed slice is consumed, not skipped (PR 70 review) |

Unaffected: `inject_airsim.py`'s `/Script/AirSim.AirSimGameMode` still resolves; nothing here
uses AirSim's ROS 2 velocity commands (whose sign convention 4.0.0 flips).

**Done criteria, all met:** plugin and wrapper build from the repo; the stack brings up
CitySample; the same three checks as PR 68/69 pass. The pin moved in `versions.lock`, `.repos`
and the image. Follow-ups live in their own tickets: lockstep is `SIM-60`, and whether the
GPU-LiDAR is cheap enough to turn back on is `SIM-61`.

---

## `SIM-58` — a failed manual landing leaves the page saying idle while PX4 is still armed

**Status:** ✅ **DONE 2026-12-21 (PR 69), verified in SITL — owner chose "hold the failure".**
Verified by forcing LAND to fail mid-descent from 30 m (the controller's abort file, written
4 s into the descent) rather than relying on a tree: 8/8 checks -- FAILED held while PX4 was
armed, the reason said so, a take-off sent during the hold was refused and not replayed, idle
only after PX4 disarmed, LAND accepted from the hold. The page, polled in Chrome, showed
`failed` with TAKE OFF disabled in all 47 samples of the hold. A failed manual
sortie stays `failed` until PX4 reports the aircraft disarmed; nothing is sent to force it.
TAKE OFF is refused while PX4 reports armed, in the node and on the page. The rule is
`manual_policy.held_failure_step`: hold while PX4 reports armed, LAND allowed from the hold,
anything else queued during it dropped, and an arming state PX4 never reported treated as
never armed. Found by the PR 68 manual sortie (SITL).

The sortie nudged the aircraft about 11 m forward from the CitySample spawn and pressed LAND
under a held stick. LAND was taken (the PR 68 fix held, ten later stick moves refused), but the
landing point was inside a tree canopy. The chase video shows the aircraft caught in the branches;
PX4 meanwhile had it **26 m below the EKF origin and still sinking at 1.8 m/s**, armed, in
`AUTO_LAND` (`nav_state` 18) -- the actor/integrator split from `SIM-27`, met through `SIM-44`'s tree.

**The defect is ours, not the tree's.** After 60 s `offboard_control` timed out in `land`, went
`failed -> idle`, and the page showed `idle` with TAKE OFF enabled while the aircraft was still
armed and still in PX4's landing mode. A manual sortie must not report idle until PX4 reports
the vehicle disarmed and landed. Until then the right state is the failure, held and visible.

To decide: what a timeout in LAND should do (hold `failed` until disarmed, or command a
disarm), and whether TAKE OFF should be gated on PX4's arming state as well as ours.

---

## `SIM-57` — The scene is rendered six times a frame

**Status:** 🔵 **OPEN, filed 2026-09-03; the GPU-LiDAR half LANDED 2026-12-20.** The LiDAR is
off in `sim/ue5/settings.json` (84 → 54 ms per frame at the same view). What remains is the
render-thread-bound frame itself: an editor build against uncooked content. Found while answering the owner's *"why is the
onboard only 8Hz?"*, then re-opened by their follow-up: *"this is confusing. A game can easily
run 60 FPS on this machine. What causes this limitation?"* — which was right, and the reason
the first diagnosis below is struck through.

### The answer, from UE's own instrumentation

```
Frame:     116.46 ms   (8.6 FPS)      Draws:  8080
Game:       18.50 ms   <- fine, ~54 FPS of work
Draw:      108.37 ms   <- the frame IS the render thread
RHIT:       27.37 ms                  Mesh draw calls: avg 12,690  max 16,593
GPU Time:   45.32 ms                  RenderRes: 72.9% (1400x788) -- already scaled down
```

`stat scenerendering` gives the reason in one number: **`InitViews` CallCount = 6**. Six scene
renders per frame (`Dynamic shadow setup` 12, `Translucency drawing` 13). A game hits 60 FPS on
this bench because it renders the scene **once**; this renders it six times, from an editor
build, against uncooked content.

**All six are accounted for, and five are sensors re-rendering the world:**

| # | view | why it renders | ours to change? |
|---|---|---|---|
| 1 | main viewport | the thing on screen | — |
| 2 | `front_center` Scene | **`"ForceUpdate": true`** in our settings.json | **yes** |
| 3 | `front_center` DepthPlanar | on request; at 8.6 Hz that is ~1 per frame | yes, via poll rate |
| 4 | GPU LiDAR depth | `LidarCamera.cpp:350`, every frame | only by disabling the sensor |
| 5 | GPU LiDAR **segmentation** | `:351`, every frame — **result discarded** | only by disabling the sensor |
| 6 | GPU LiDAR **intensity** | `:352`, every frame — **result discarded** | only by disabling the sensor |

**Half the frame is the GPU LiDAR, and a third of the frame is thrown away.** `ALidarCamera::Tick`
(`:126`) calls `Update` every frame, and the three `CaptureScene()` calls at `:350-352` sit
behind **one** guard — `sensor_sum_rotation_angle_ > h_delta_angle_` (`:310`). With our settings
that threshold is `360/(512-1)` = **0.70°** while the sensor turns **419° per frame**, i.e. 595x
over. It fires every frame, always.

Two of those three renders produce nothing we use. `GroundTruth` and `GenerateIntensity` both
default to **false** and we never set them — but the flags gate only whether the *data* is read,
not whether the scene is *rendered*. `capture_2D_segmentation_->CaptureScene()` and
`capture_2D_intensity_->CaptureScene()` are called unconditionally.

**`RotationsPerSecond` cannot be tuned out of this.** Even at 1 rot/s the guard is still 60x
over threshold. It is three scene renders per frame or none — the sensor is on or off. Our
settings file calls the LiDAR config *"modest deliberately: the lidar shares a GPU with the
renderer"*, which is true of the GPU and wrong about the render thread.

There is also a vicious circle in it: `:334` caps the rotation processed per frame at the
camera FOV (≤178°), so at 419° needed per frame the LiDAR can **never** complete a revolution in
real time. It falls further behind the slower the frame rate gets, while still costing three
renders a frame.

**And the drone camera is ours too.** `sim/ue5/settings.json` sets **`"ForceUpdate": true`** on
the front_center Scene camera, which calls `setCameraTypeUpdate(Scene, false)`
(`PIPCamera.cpp:730` → `:455-459`) and sets `bCaptureEveryFrame = true` — re-rendering the whole
scene every frame whether or not anybody asked for an image. Upstream flags it **"costly for
performance!"** and says the cost scales with the number of enabled cameras. The comment in our
own settings file records it being adopted for image quality with *"no measurable frame-rate
cost"* — a measurement that cannot have been taken on CitySample.

That also explains why stopping `airsim_node` barely helped (+13%): the captures do not care
whether anyone is requesting images.

### MEASURED 2026-09-03 — the LiDAR is worth 55% of the frame rate, `ForceUpdate` is free

Four bring-ups of CitySample, all at the same spawn and **the identical view** (the plaza bench
by the origin), read off UE's own `stat unit`. Comparisons are only made within a matched pair,
because the perception graph polling images at 20 Hz is itself a view and changes the answer.

| run | LiDAR | `ForceUpdate` | perception | Frame | Draw | Draws | InitViews |
|---|---|---|---|---|---|---|---|
| A | **on** | on | off | **83.93 ms** | 77.24 | 5564 | 5 |
| B | off | on | off | **54.13 ms** | 26.33 | 771 | **2** |
| C | off | **off** | on | 58.05 ms | 58.15 | 834 | — |
| D | off | on | on | 59.80 ms | 59.79 | 595 | — |

**A vs B — disabling the GPU LiDAR: 83.93 → 54.13 ms, i.e. 11.9 → 18.5 FPS, +55%.** The render
thread falls 77.24 → 26.33 ms (2.9x) and draw calls 5564 → 771 (7.2x). `InitViews` goes 5 → 2,
which is exactly the three `CaptureScene()` calls removed. This is the change that shipped.

**C vs D — `ForceUpdate: false` buys nothing: 58.05 vs 59.80 ms, ~3%, inside the run-to-run
spread** (the two runs differ more in draw calls, 834 vs 595, than in frame time). The onboard
camera rate is identical either way: **5.779 Hz vs 5.786 Hz**.

**So `ForceUpdate` stays true, and the settings.json comment claiming "no measurable frame-rate
cost" was right** — for a reason worth writing down. `bCaptureEveryFrame` only costs an extra
view when *nobody is asking for images*. With the perception graph running it requests the
camera at 20 Hz against a 16.7 FPS render, so the capture renders about once a frame whether or
not `ForceUpdate` forces it. It is free in the configuration this project actually flies, and
the image quality it buys (13.9% less high-frequency noise, no TSR fringing) is kept for free.

**A caveat on A/B:** that pair was measured without the perception graph, C/D with it. The
LiDAR's three captures are issued from its own `Tick` and do not depend on anybody requesting
images, so the ~30 ms should be additive either way — but the 55% figure is measured in the
no-perception condition, not the flying one.

**A methodology note, because it nearly produced a wrong answer.** The first attempt measured
Blocks, not CitySample: `sim_up.sh` defaults to the vendored Blocks environment and the world
has to be named with `--world`. It showed an empty grey plane, 58 draw calls and a map of
`/Game/FlyingCPP/Maps/FlyingExampleMap` instead of `Small_City_LVL`. Any before/after taken
across that would have been meaningless, and the giveaway was the frame JPEG sitting at 51 KB
when a streamed city is ~125 KB.

### The tests to run, biggest first

1. **`"Enabled": false` on `gpulidar`** — **DONE 2026-09-03, not yet measured.** Removes 3 of
   6 views, two of which are discarded. Done in `sim/ue5/settings.json` itself, by the owner's
   decision: *"there should be no special --no-lidar. Let's just configure it from the
   configuration file."* A `sim_up.sh --no-lidar` flag was built first and reverted — the
   config file is the configuration, and a bespoke flag for one sensor is not.
   Follow-through: `citysample-gate1` no longer declares `lidar` (it is a flight gate, and the
   preflight topic wait would otherwise fail before the aircraft moved).
   **`citysample-sensors` and `blocks-sensors` still declare it** and are now
   `--settings`-only — surveying the LiDAR is the point of them, so the right file for them is
   one that enables it. `tests/test_sensor_config.py` holds the two halves together and names
   those two as the only exemptions, so a new scenario asking for `lidar` fails at edit time
   rather than after a bring-up.
2. **Guard the two discarded captures** behind `ground_truth` / `generate_intensity` — a
   `patches/cosys-airsim/` patch of `LidarCamera.cpp:351-352`. Keeps the LiDAR and still
   removes 2 of 6 views. Worth reporting upstream: the flags exist, they just gate the wrong
   thing.
3. **`"ForceUpdate": false`** — removes 1 of 6. A real trade-off, not a free win: `ForceUpdate` was turned on because without it TSR/TAA never converges through the
capture path, which cost 13.9% more high-frequency noise at 1080p and showed as colour fringing
on foliage. **Frame rate against image quality, and the decision is the owner's.** Measure the
onboard camera's own rate too — capture-on-request may cost it latency.

Secondary, and untested: the project is uncooked (`Content/`, no `.pak`, no `Cooked/`) and runs
from the `UnrealEditor` binary, which inflates render-thread cost on top of the six views.

### ~~First diagnosis: the game thread~~ — WRONG, kept as the record

~~The game thread is saturated at 99.5% of one core.~~ It is at **18.5 ms of a 116 ms frame**.
The 99.5% in `/proc` was the game thread **spin-waiting on the renderer**, which is
indistinguishable from work by CPU percentage alone. Every conclusion below was drawn from
outside the engine and is preserved because the numbers are still true — they were just
measuring the wrong thing.

## Superseded measurements — outside-the-engine, still valid as data

**Status:** 🔵 **OPEN, filed 2026-09-03.** Found while answering the owner's question *"why is
the onboard only 8Hz? that is very low. What's the source rate?"* — a question `SIM-56` had
answered with an inherited claim instead of a measurement.

**The source rate is ~10.7 new frames per second, and every camera on the stack inherits it.**

Measured by hashing consecutive frames, which separates *frames delivered* from *pictures that
changed*:

| stream | frames/s delivered | **distinct pictures/s** |
|---|---|---|
| chase (X grab, asked for 30) | 16.6 | **10.7** |
| onboard (AirSim RPC) | 8.8 | 8.8 |

So the onboard camera at 8.8 Hz is not far off the ceiling: the renderer only produces ~10.7.
The `simGetImages` readback costs the ~2 Hz difference, not the other ~20. **A readback fixed
to zero cost would buy under 2 Hz.**

### Where it goes

Per-thread CPU inside the UE process, sampled over 4 s:

```
total 560% (5.6 of 24 cores)
  UnrealEditor (GameThread)   99.5%   <-- saturated, one core
  RHIThread                   47.2%
  RenderThread 0              43.8%
```

GPU: **42% on the 3080**, 6% memory-controller. Render and RHI threads are both about half
idle. **This is a single-thread CPU limit on the game thread**, which is why the repo's older
note that the cameras are *"capped near 13–14 Hz at ANY resolution"* is true but misattributed:
resolution does not matter because the game thread never touched the pixels. Lowering
resolution, raising quality settings, or moving to the second GPU all aim at the three
resources that are *not* busy.

### Our share of it

With `airsim_node` stopped outright — no RPC reaching the game thread at all — the display
went **10.71 → 12.14 distinct frames/s**. So the whole ROS 2 wrapper, including the 333 Hz
state poll (`update_airsim_control_every_n_sec=0.003`), costs about **13% of the frame rate**
and the remaining ~87% is CitySample itself. The game thread stayed at 99% either way.

### Consequence for `SIM-56`

Chase is published at 30 Hz but only ~10.7 of those frames are new pictures, so roughly two in
three are byte-identical duplicates, and `web_video_server` forwards only ~16.6 of the 30 to
the browser anyway. The 5.02 Mbit/s measured there is paying to send each real frame about
1.5x. Dropping duplicates in `chase_camera` before publishing (the JPEGs are byte-identical,
so a hash compare is enough) would cut that with no visible change, and would adapt on its own
if the renderer ever gets faster. Cheaper and more honest than hard-coding a lower `chase_fps`.

### Worth trying, in cost order — none of it measured yet

1. **CitySample's own simulation.** Crowds, traffic and World Partition all tick on the game
   thread and are the obvious suspects for the other 87%. `simRunConsoleCommand` can test cvars
   live, without a restart.
2. **`r.ViewDistanceScale` / `sg.ViewDistanceQuality`** — fewer actors ticking, not fewer
   pixels. The only scalability knobs that touch the thread that is actually busy.
3. **Drop the state poll from 333 Hz.** It was set to match the native IMU rate so samples are
   neither duplicated nor dropped, which is a real reason — but it is worth knowing what
   fraction of that 13% is this one setting before defending it.
4. **A lighter world.** Confirms the diagnosis rather than fixing it: if Blocks renders at
   60 FPS on this bench, the ceiling is CitySample's content, full stop.

### Measured 2026-09-03 — it is content, not hardware

Answering the owner's follow-up *"is this a hardware limitation? If I have a beefier machine,
would this increase?"*. Each row is distinct pictures per second off the chase grab; baseline
was re-measured either side of every change, and its own spread (9.93–10.71) is the noise floor.

| change | distinct frames/s | vs baseline |
|---|---|---|
| baseline | 10.64 | — |
| game+render threads pinned to P-cores | 11.21 | **+6%** |
| whole process pinned to P-cores | 10.93 | +3% |
| `r.ViewDistanceScale 0.1` | 11.00 | +3% |
| **all `sg.*` scalability at 0** | **16.93** | **+59%** |
| restored | 9.93 | — |

**The bench is not the limit.** 5.6 of 24 cores are busy, the GPU sits at 42%, and the render
and RHI threads are each about half idle — so cores, GPU and memory bandwidth are all already
spare. Only single-thread speed matters, and this box is an **i9-12900K boosting to 4.9 GHz**,
near the top of what exists; the fastest current desktop parts are perhaps 30–40% better
single-threaded, which would buy ~14 FPS. The scalability settings bought more than that for
nothing.

**Scheduling is a small, free win.** The game thread was migrating across 15 CPUs in 10 s and
landing on an E-core (3.9 GHz vs 5.1) in 30% of samples. Pinning it to P-cores is +6% and costs
a `taskset`. Pinning the *whole* process is worse than pinning the two threads that matter.

**But +59% at lowest quality is a trap, and the trade-off is the point of the project.** This is
a *photoreal* simulator; `sg.GlobalIlluminationQuality 0` turns off Lumen and the image stops
being the thing the renderer is here to produce. The useful follow-up is to bisect that group —
`r.ViewDistanceScale` alone was only +3%, so the cost is concentrated in one or two of the six —
and keep whatever is not carrying its weight visually.

**Still untested, and probably the biggest lever: the project is uncooked.** `/world` has
`Content/`, `Intermediate/` and `DerivedDataCache/` but **no `.pak` and no `Cooked/`**, and it
runs from the `UnrealEditor` binary with `-game` — a Development Editor build against uncooked
assets. A packaged build is commonly a large multiple on content this heavy. A `UnrealGame`
binary is already present in the image. The complication is that the AirSim plugin has to work
in a packaged build, which is its own piece of work and why this is a lead rather than a plan.

**Do not tune further without a profile.** What is established is *which thread* and *that
content settings move it*; which of the six settings costs the 100 ms is still unbisected.

---

## `SIM-56` — 30 Hz where it is possible, and real encoding for the link

**Status:** 🟢 **DONE 2026-09-03.** From the owner: *"can we increase it to 30FPS or
30Hz? Can we also improve the video stream with proper encoding etc"*.

Chase runs at **30 Hz for half the bandwidth it used at 10 Hz**. The other two cameras cannot
be raised and the reason is not ours. Direction 2 below — H.264/VP9 — was measured and
**rejected on evidence**, not skipped.

**30 Hz is achievable on ONE of the three, and saying so up front matters more than trying.**

| stream | before | now | ceiling | why |
|---|---|---|---|---|
| chase | 10.0 Hz | **30.0 Hz** | transport only | a screen grab; `chase_fps` is ours |
| onboard | 8.1 Hz | 8.6 Hz | **~10.7 Hz** | the renderer, see `SIM-57` — *not* the RPC |
| depth | 8.1 Hz | 8.3 Hz | follows onboard | same RPC, one frame behind |

> **Corrected 2026-09-03.** This ticket first blamed the onboard rate on AirSim's
> `simGetImages` readback, repeating a claim inherited from `record_chase.sh` rather than
> measuring it. That is wrong: **UE renders ~10.7 new frames a second**, so 8.6 Hz is close
> to everything there is to have. `SIM-57` has the evidence.

`record_chase.sh` records the readback as *"capped near 13–14 Hz at ANY resolution"*, quickstart
measured 17.1 Hz on Blocks and `citysample-gate1` ~10.6 Hz on CitySample. Resolution does not
buy anything, because the cap is the readback rather than the pixels. The onboard poll already
*asks* for 20 Hz and gets 8.6, so the two vehicle cameras cannot reach 30 by any parameter, and
a change that claimed to would just be moving the cap somewhere less visible.

### Encoding — H.264 was tried, measured, and rejected

`web_video_server` ships `h264`, `vp8` and `vp9` streamers and they are all loaded. **They
produce nothing here.** The first reason was ours: they subscribe through `image_transport`,
and the ground-station image declared only `image_transport/raw` while our camera topics are
`CompressedImage`-only, so the streamer subscribed to a raw topic with no publisher and
streamed zero bytes with no error. `compressed_image_transport` was added to the image and the
Dockerfile now asserts the transport is declared, so that specific silence cannot come back.

It did not help, and the rest of the chase is recorded because every step of it looked like
the answer:

- the transport hint is a **query parameter**, `?default_transport=compressed`, not a node
  parameter — `ros2 param list` does not show it, and the streamers still produced nothing;
- with a genuine `sensor_msgs/Image` publisher standing in front of them (via
  `image_transport republish`) they **still** produced zero bytes;
- and on client disconnect the server **aborted**: `terminate called after throwing an
  instance of boost::system::system_error / Broken pipe`. One `<video>` pane closing would
  take the whole ground station down with it.

The measurement that ends the argument came from the stand-in publisher itself: republishing
1080p to a raw topic sustained **8.2 Hz of a 30 Hz source**. Raw 1080p30 is ~186 MB/s and the
transcode path has to carry it. So H.264 could not have delivered 30 FPS *even if the encoder
worked* — it would have capped the stream below where MJPEG already is, on a request whose
whole point was that the video felt slow. Direction 1 it is.

### What tuning the MJPEG actually bought

The encode was already happening — `chase_camera` runs ffmpeg — so resolution and quality were
free knobs. All four configurations below held 30.0 Hz; the choice is purely bandwidth against
sharpness:

| config | bandwidth at 30 Hz |
|---|---|
| 1920x1080 `-q:v 6` | 26.20 Mbit/s |
| 1920x1080 `-q:v 12` | 17.62 Mbit/s |
| **1280x720 `-q:v 12`** | **5.05 Mbit/s** ← shipped |
| 1280x720 `-q:v 18` | 3.68 Mbit/s |

**5.03 Mbit/s measured on the wire afterwards, against 9.83 Mbit/s at 10 Hz before** — three
times the frame rate for half the bandwidth, and a figure that stays usable over netbird where
26 Mbit/s does not. The pane is scaled into a browser window well under 1080p anyway.

### Two bugs this uncovered

**`width`/`height` were cropping, not scaling.** `-video_size` before `-i` sets the x11grab
capture *region*, so asking for 1280x720 took the top-left corner of the screen. Valid ffmpeg,
valid stream, right frame rate, wrong picture — nothing errors. It was caught by a number that
made no sense: the "smaller" capture measured **17.6 fps against 30.0 for the full screen**. It
was not doing less work, it was doing different work. Fixed with a `scale=` filter after the
input, and the command line moved into `mjpeg.ffmpeg_cmd()` so the argument *order* is now a
test rather than a comment.

**The rate meter was the slow thing.** `/sim/rates` reported chase at 18–19 Hz for a topic
independently measured at **29.99 Hz** — rclpy was building a Python `CompressedImage`, and its
`uint8[]` conversion, just to take an arrival timestamp. Raising the queue depth changed
nothing (the executor never catches up); `raw=True` fixed it outright and it now reads 30.24
against a true 30.000. This is the same failure as `SIM-27`: **an instrument reporting the
fault it was itself causing**, and an operator reading that overlay would have concluded the
simulator was slow. The caps were also raised to 30 so that a healthy stream is no longer
shown sitting against a limit that no longer exists — depth measuring 7.9 Hz against a 10 Hz
cap was too close to call.

---

## `SIM-55` — put the rates on the page, so "is it laggy" is answerable by looking

**Status:** ✅ **DONE 2026-09-03.** `/sim/rates` published by a new `sim_stats` node; a
**simulation** telemetry group and a rate badge on each video. **361 tests**, CI tier 1 green.
Screenshot: `out/sim55-webui-rates.png`.

Reading off the page now: **1.000x real time**, clock offset 1.79 s, chase **10.0 Hz / 10 cap**,
onboard **8.1 Hz**, depth **8.1 Hz / 10 cap** — which answers the original question at a glance.
The simulation is healthy and the lag is frame rate, two-thirds of it caps this project chose.

**A silent no-op turned up while wiring it.** An earlier edit meant to add `depth_view` to
`cmd_stop`'s SIGINT list used an unquoted pattern that matched nothing, and was applied with a
bare `.replace()` and no assertion. So `stop` never sent depth_view SIGINT at all and it only
ever died to the SIGKILL escalation — the `exit code -9` that had me hunting an OOM kill which
had not happened. A test now checks the kill list against what `cmd_start` launches, rather
than trusting either.

**The question was reasonable and the page could not answer it.** Diagnosing it by hand took
four separate measurements, and one of them was actively misleading:

| measured | result |
|---|---|
| PX4 telemetry | 99.97 Hz (nominal 100) — the simulation is healthy |
| `/clock` vs wall, drift over 22 s | **1.000x real time** — the sim keeps real time exactly |
| chase frame age (stamp = publish) | **11 ms** — ROS transport is free |
| onboard / depth frame "age" | 1416 ms — **a clock-epoch artifact, not latency** |

That last row is the trap: AirSim stamps images with the simulator's clock, which sits a fixed
**1.53 s** behind wall time. Comparing that stamp to `time.time()` reads as 1.4 s of lag and is
nothing of the kind. The drift test is what separates them — a fixed offset is an epoch, a
growing one is a simulator falling behind.

**The actual answer is frame rate**: chase 10.0 Hz, onboard 8.9 Hz, depth 8.6 Hz. At ~9 fps
motion looks choppy however low the latency is. Two of those three numbers are caps *this
project chose* — `chase_fps` 10.0 and `depth_view`'s `max_hz` 10.0 — and the third is the
AirSim RPC image ceiling under CitySample load.

### What to build

- **A rates node**, sim-side, publishing `/sim/rates`: the real-time factor and clock offset
  (the "is the simulation keeping up" answer), plus the measured Hz of each camera topic.
- **A telemetry group** for the simulation, beside the others.
- **A badge overlaid on each video** showing that stream's source rate, so a slow pane is
  attributable at a glance instead of by four commands.

It subscribes to the three *compressed* topics to count — the same payloads
`web_video_server` already takes, so the cost is one more local subscriber rather than a new
stream. There is no count-only subscription in ROS 2, and no per-frame hook for an MJPEG
`<img>` in a browser, so measuring it in the page was not an option.

---

## `SIM-54` — `web_ui.sh` made a dead component into a full bounce

**Status:** ✅ **DONE 2026-09-03.** From the owner, twice: *"depth camera is missing now"*.

Two defects in the launcher, each of which made the other worse.

**`start` refused wholesale.** `gproc_up "webui.launch.py" && die` meant that if any one node
had died — depth_view, say — the only remedy was `stop` then `start`, bouncing rosbridge, the
video server, the page, the controller and the chase camera to repair one of them. The
companion-side nodes already skipped-and-continued with a warning; the ground-station launch
was the odd one out. It now does the same, so `start` repairs whatever is missing and leaves
what is running alone.

**`stop` SIGKILLed things that were already leaving.** A node drops out of the ROS graph
*before* its process has finished exiting, so the settle loop could be satisfied while
`ros2 launch` was still tearing down its children — and the survivor check escalated
immediately. That produced `exit code -9` in depth_view's log, which reads exactly like an OOM
kill and sent me looking for one that had not happened (`memory.events` reported `oom 0`). The
check now retries for up to 10 s before reaching for SIGKILL.

Together they made a loop: a bounce killed depth_view uncleanly, and repairing depth_view
required another bounce.

---

## `SIM-53` — take-off altitude must be relative to where the aircraft is

**Status:** ✅ **DONE 2026-09-03**, flown by the owner. Manual take-off is relative to the
aircraft; mission take-off stays absolute. From the owner, flying: *"I can't takeoff"*.

**Measured:** the aircraft was parked on a rooftop at `z = -18.58` — 18.6 m above the EKF
origin, `dist_bottom` 0.10 m. The take-off box said 10 m. `_do_arm` targets
`(home_x, home_y, self.alt)`, and `self.alt` is **absolute, above the EKF origin**, so the
command was a **descent of 8.6 m into the roof**. PX4 armed, never climbed, auto-disarmed, and
the controller sat in `TAKEOFF` until its timeout. Nothing reported an error, because nothing
was in error: it flew exactly what it was told.

**This was always latent and only `SIM-47` could expose it.** Before movement existed the
aircraft only ever took off from where it took off, so "10 m above the origin" and "10 m above
here" were the same number. Landing 114 m away on a building made them differ by 8.6 m.

### The fix, and the one thing it must not touch

**In manual mode, take-off altitude is relative to the aircraft's current position.** That is
what an operator means by "take off to 10 m" — and after `SIM-47` it is the only reading that
is safe, because the aircraft can be standing on anything.

**Mission mode keeps absolute.** `citysample-gate1` asks for `takeoff_altitude_m: 30.0` and
then flies `waypoints_enu` at `z = 30` — those are absolute ENU heights and must stay that way,
or every scenario silently changes meaning. So the relative reading is a manual-mode behaviour,
like `IDLE`/`HOVER`, not a change to the shared state machine.

The page says which it is, rather than leaving "take-off altitude" to mean two things.

---

## `SIM-51` — joystick overlay on the spotlighted view

**Status:** ✅ **DONE 2026-09-03.** Two sticks over the spotlighted view, toggled and
remembered. **351 tests**, local CI tier 1 green. Screenshot: `out/sim51-webui-joystick.png`.

**Measured on the stack**, driving the on-screen stick with real CDP pointer events while the
aircraft hovered:

```
2.0 s hold at full deflection -> 10 MOVE commands   (5 Hz, as designed)
per tick: 81.4 -> 82.6 -> 83.8   = 1.2 m            (JOY_MAX_RATE_MS / JOY_TICK_HZ = 6.0/5)
hold-point speed 6.0 m/s                            (MPC_XY_VEL_MAX = 12 m/s)
```

So the rate is bounded by construction, not by the browser — the distinction that separates
this from the `SIM-50` key-repeat runaway.

**Two bugs found in the building, both by looking rather than by testing:**

- `joy` was a `const` referenced by `setSpotlight()`, which runs during load. A `const` in its
  temporal dead zone throws even through `typeof`, so the page would have died at load. Caught
  before it ran.
- The first flight put the sticks **at the bottom of the page, over the telemetry cards**:
  `.viewport` was not a positioning context, so an absolutely-positioned overlay anchored to
  the page instead. **Every functional test passed** — the commands it published were correct —
  while the UI was visibly wrong. Fixed, and a test now asserts `.viewport` is positioned.

---

**Amended 2026-09-03**, from the owner: *"can we have the step size to also limit the joystick
speed"*. The slider now means one thing for both inputs — **metres per press** for the D-pad,
**metres per second** for a fully deflected stick — instead of the sticks carrying a separate
fixed rate. Its range was also raised 5 → 10 m, because it stopped short of the node's own
20 m step cap and left range no control could reach.

**The slider is not the last word, and cannot be.** 20 m per tick at 5 Hz is 100 m/s of
commanded target movement against an aircraft capped at `MPC_XY_VEL_MAX` = 12 m/s — the
`SIM-50` runaway with a different input device. So the stick rate is `min(slider, 8 m/s)`, and
the label says `(stick capped 8.0)` when that bites rather than silently disagreeing with the
number the operator set.

*(Asked for by the owner: "can we have a toggle button that add joystick overlay on top of the
spotlighted video")*

Two sticks drawn over whichever camera is spotlighted, in the transmitter layout an operator
already has in their hands — **left stick: altitude and yaw; right stick: forward/back and
left/right**, body frame, matching the keys.

### The design problem, and it is the interesting part

**A joystick is continuous and `/mission/command` is discrete.** `MOVE` carries a delta; there
is no velocity setpoint in this interface. So a held stick has to emit repeated nudges — which
is *exactly* the shape of the bug `SIM-50` just fixed, where browser key auto-repeat fired
**10 commands/second** and the hold point ran away from an aircraft that could not track it.

So the emit rate is **bounded by construction rather than by whatever the browser does**:

- a fixed **5 Hz** tick while a stick is held, not an event-driven repeat;
- each tick moves the hold point by `deflection x JOY_MAX_RATE / tick_hz`, so at full
  deflection the hold point travels **6 m/s** — half `MPC_XY_VEL_MAX` (12 m/s), which is what
  keeps the target trackable instead of running away;
- a **15% deadzone**, so a resting finger does not drift the aircraft.

The node's own bounds still apply underneath: every tick is a normal `MOVE`, so `step_max_m`,
the radius and the altitude band all clamp it, and a clamp raises the same banner.

### The rest

- **Toggle**, remembered in `localStorage` like the spotlight, and greyed out unless the
  aircraft is in `HOVER` — the same rule the D-pad already follows.
- **Pointer events**, so it works with a mouse and with touch. `touch-action: none` on the
  sticks, or a drag scrolls the page instead of flying.
- **The overlay follows the spotlight.** It is built once and moved into whichever figure is
  promoted — it is a plain div, not a stream, so moving it costs nothing. Duplicating it into
  all three figures would have been three copies to keep in step.

---

## `SIM-50` — the leash was too short, and it was hiding a real bug

**Status:** ✅ **DONE 2026-09-03.** `ev.repeat` guard, survey-size defaults, limits readable and
changeable on the page, a notice on a clamped move. From the owner using it: *"why can't I move forward
anymore from that position"*, then *"why is the limit necessary"*.

**The fence was doing real work, but not the work it claimed.** `SIM-47` bounded hand-flown
movement with a per-step cap, a 50 m radius around the take-off point and an altitude band,
justified as *"an unbounded delta from a browser is how an aircraft flies into a building nobody
could see"*. Two things are wrong with that:

1. **On a simulator, flying into a building is the FINDING, not damage.** It is what the tool
   exists to discover. What actually keeps this safe is the SITL interlock (there is no real
   aircraft behind the page) and the publish allowlist (the browser cannot reach `/fmu/in/*`).
   The geometric fence is not load-bearing for safety, and 50 m barely leaves the plaza on the
   world this was built to survey. The gate scenario translates 10 m, so nothing in testing ever
   touched it; the owner hit it within minutes of real use.
2. **There IS a runaway path, and the fence was papering over it.** Measured from the owner's
   own session: **10.0 commands/sec**, sustained. That is the browser's key auto-repeat — the
   keydown handler has no `ev.repeat` guard. At 2 m per command the hold point moves 20 m/s
   while `MPC_XY_VEL_MAX` is 12 m/s, so the target runs away and the aircraft chases it flat out
   for as long as the key is held. The cause is the page, and a geofence is the wrong place to
   fix it.

### What changes

- **`ev.repeat` guard** on the key handler. This is the actual defect.
- **Defaults raised to survey size**: radius 50 → **500 m**, ceiling 60 → **120 m** (matching
  what the take-off box already allows), step 5 → **20 m**.
- **The limits become readable and adjustable from the page**, which is the honest framing: they
  are ergonomic bounds, not a safety boundary, and pretending otherwise is what made them
  untouchable. Published on `/mission/limits`, changed by a new `COMMAND_LIMITS`.
- **The fence announces itself** — a distance-from-home readout so it is visible *before* it
  bites, and a banner when a clamp fires. Today it slides silently along the circle and the only
  clue is a red line in the log.

### Two constraints kept

**The publish allowlist stays at exactly one topic.** `COMMAND_LIMITS` is a variant of
`MissionCommand`, not a second writable topic, so the property `SIM-45` established — the
browser can write one name and no other — is unchanged and its test still passes.

**Launch parameters remain the absolute ceiling.** The page may tighten freely and loosen only
up to whatever `move_*_max` the node was launched with. So policy is still set where it is
recorded, and the page adjusts inside it. A runtime value that could exceed its own launch
parameter would make the parameter meaningless.

---

## `SIM-49` — a spotlight for the camera views

**Status:** ✅ **DONE 2026-09-02.** One large, two stacked beside it; click or 1/2/3 to
promote. **322 tests** (3 new), local CI tier 1 green, teardown verified.
Screenshot: `out/sim49-webui-spotlight.png`.

**No stream restarts on a swap**, proven over CDP rather than assumed — promoting the depth
pane and reading `naturalWidth` 1.0 s later shows all three still decoding, where a torn-down
stream reads 0. `ros_threads` went 2 → 6 because the page now holds three streams open
permanently and a starved request answers HTTP 200 with an empty body rather than erroring —
the failure shape that cost the long hunt in `SIM-46`. Measured concurrently: 80 / 74 / 51
frames in 8 s.

One layout bug found by looking: `align-items: start` left ~360 px of dead space beside a
letterboxed 4:3 depth frame. Fixed with two equal rows the spotlight spans.

*(Asked for by the owner: "is there a way to put the multiple videos in a spotlight? like make
it the biggest")*

Three equal panes was fine at two and is wrong at three: the view an operator is actually
using is the same size as the two they are not, and each one shrinks as another is added.

**One large, two stacked beside it. Click a thumbnail — or press 1/2/3 — to promote it.**

**The swap is CSS grid placement and nothing else.** Not a DOM move, not a `src` reassignment.
Either would tear down the `multipart/x-mixed-replace` connection and re-open it, so the view
just asked for would go blank for about a second — at exactly the moment someone wanted to look
at it. A test asserts `setSpotlight` contains no `.src`, `appendChild`, `insertBefore`,
`prepend` or `replaceChild`.

Details that follow from that:

- **All three keep streaming.** Shrinking a view does not disconnect it, so promotion is
  instant. The cost is three concurrent streams, which is why `web_video_server`'s
  `ros_threads` goes from its default of **2 to 6**. A starved request does not error — it
  answers HTTP 200, writes the multipart boundary and closes, which the browser renders as an
  empty pane. That failure shape already cost a long hunt in `SIM-46`.
- **Digits, not letters, for the shortcuts.** `W A S D`, `R F` and `Q E` fly the aircraft; a
  layout shortcut sharing those would move the vehicle on a mis-hit.
- **The choice is remembered** in `localStorage`, guarded — a private window or blocked site
  data throws on access, and the page must still render.
- **Thumbnails drop what cannot be read at that size**: the depth legend, the fallback text and
  the topic name in the caption. They gain a `↗` and a button role.
- **Below 900 px the layout stacks**, because a 1fr sidebar at phone width is a postage stamp.

---

## `SIM-48` — the depth camera in the web interface

**Status:** ✅ **DONE 2026-09-02.** Third pane live, with a legend. **319 tests** (17 new),
local CI tier 1 green, teardown verified. No image rebuild needed — `cv_bridge`, OpenCV 4.6.0
and numpy were already in `drone-sim/ros2`.

Measured on the stack: `/depth_view/image/compressed` at 6.2 Hz, 53 frames / 10 s through
`web_video_server` (first frame 51,426 B), `/depth_view/range` publishing `[0.5, 40.0]`. The
frame shows ground dark, bollards and benches resolving against the plaza, buildings in red and
the **sky black** — no-return, plainly not "far". Screenshot: `out/sim48-webui-depth.png`.

*(Asked for by the owner: "There is a depth camera sensor on the drone. Correct? If so, can you
also show it in the web interface?")*

**Correct.** `sim/ue5/settings.json:157` configures `ImageType: 1` — **DepthPlanar**, the
Z-distance rather than ray length — at 640x480, and it reaches the graph as
`/airsim_node/PX4/front_center_DepthPlanar/image`: `sensor_msgs/Image`, **`32FC1`, metres**,
measured 16.6 Hz. The gate scenarios already record it.

**It cannot simply be added as a third pane, and that is the whole ticket.** `web_video_server`
knows `bgr8` and `bgra8` and nothing else — its streamers carry no `min`/`max`/colormap
parameters, checked against the shipped `.so` rather than its README. Pointed at a `32FC1`
topic it fails or renders garbage. Depth has to be turned into an image before a browser can
see it.

### What that means, and the decisions inside it

**A node converts `32FC1` metres to a colourised JPEG and publishes a `CompressedImage`** —
exactly the shape `chase_camera` already established, so `web_video_server`'s `ros_compressed`
streamer forwards it with no transcode.

- **It runs on the SIMULATOR side**, in `sim-ros2`. Not tidiness: the raw topic is 640x480x4 =
  **1.2 MB per frame**, ~157 Mbit/s at 16.6 Hz. `docker/ros2.Dockerfile` already records the
  measurement that raw imagery does not survive a WAN while JPEG does. Colourise at the source
  and ship kilobytes.
- **A FIXED range, not per-frame auto-scaling.** Auto-scaling makes the picture flicker as the
  aircraft moves and — worse — makes a colour mean a different distance in every frame, so two
  frames cannot be compared. A fixed `near`/`far` means a colour is a distance. That is what a
  site survey needs: *is that wall 5 m away or 20*.
- **Invalid returns are rendered as their own thing, not as "far".** AirSim gives sky a huge
  value, and NaN/inf are possible; mapping those onto the end of the colour ramp would draw a
  confident distance where there is no measurement. This project has a rule about that — a
  value that never arrived must not look like a measurement — and it applies to pixels too.
- **RELIABLE, depth 1.** The lesson `SIM-45` already paid for: `web_video_server` subscribes
  RELIABLE, and a BEST_EFFORT publisher matches nothing while looking perfectly healthy.
- **A scale on the page.** A colourised depth image without a legend is decoration. The pane
  carries a near→far ramp with the metres written on it.

**New package `depth_view`**, not folded into `chase_camera`: that package is named for its one
node and shares no code with this one (no ffmpeg, no X). `TOPICS_SUB` in the rosbridge allowlist
gains `/depth_view/*`.

No image rebuild: `cv_bridge`, OpenCV 4.6.0 and numpy are already in `drone-sim/ros2`.

---

## `SIM-47` — the drone you can actually move

**Status:** ✅ **DONE 2026-09-01 — built and flown.** Translate, altitude and yaw from the
page, with the envelope enforced in the node. **302 tests** (17 new), local CI tier 1 green,
teardown verified.

**Flown, and the body frame proved itself in the air.** One 90 s sortie from `(0, 0)`:
4 × forward 5 m moved it EAST to `E=21.4`; after yawing 90° left, 3 × forward moved it NORTH to
`N=16.5` while east held. The same command, two directions, because the aircraft had turned — a
world-frame delta would have kept going east.

**The fence, probed deliberately, and every bound announced:**

```
move forward 500 m   ->  moved 3.6 m     WARN  move clamped: step 500.0 m -> 5.0 m
move up     -500 m   ->  15.0 -> 9.9 m   WARN  move clamped: climb -500.0 m -> -5.0 m
descend to the floor ->  2.1 m           WARN  move clamped: altitude -2.0 m -> floor 2.0 m
```

**It took off from `(0, 0)` and landed at `(20.0, 20.1)` — 28 m away.** That is the capability
that was missing, in one number. Screenshot: `out/sim47-webui-movement.png`; chase video
`out/sim47-survey-chase.mp4` (311 s).

Worklog: [`worklog/2026-09-01-sim45-a-web-interface-over-ros-2.md`](worklog/2026-09-01-sim45-a-web-interface-over-ros-2.md), third section.

**The page was restyled and then REVERTED**, at the owner's request both times: *"I like the
previous design better. its more clearer."* The restyle optimised for density and for the
video dominating the page; what it cost was labelling, and on a tool whose job is letting
someone see what is where, legible beats sleek. The revert is a reconstruction rather than a
`git checkout` — nothing here has been committed — and it keeps the three fixes that were
bugs rather than styling: the Chrome MJPEG `display:block` deadlock, the `naturalWidth` poll,
and the unencoded slashes in the camera URL. Verified in `HOVER` on the running stack:
`out/sim47-webui-reverted.png`.

**Still open:** the downward site survey itself — `SIM-44`'s remaining half. `SIM-47` built the
thing that makes it possible; the survey has not been flown.

*(Originally filed because the owner asked "where is the button to control the drone movement?"
and there wasn't one.)*

**There is no such button, and that was the wrong call.** `SIM-45` shipped TAKE OFF, LAND and
HOLD, and recorded "manual translation and yaw" as out of scope. The ticket had asked for
take-off and land "at minimum" and the minimum is what got built.

**Why it is wrong:** `SIM-45` exists because three failures came down to *where the aircraft was
put* — a tree over the takeoff point, a parked car under the landing point, a takeoff corridor.
What the interface does today is rise vertically from the spawn, hover, and descend onto the same
spot. It inspects exactly one column of air. Checking whether there is a car in the landing bay
10 m north still means editing a scenario and re-flying — the archaeology the ticket was written
to end. **It surveys the one place you already know about.**

**What it needs:**

- Translate and yaw from the page, held or clicked.
- The aircraft's existing hold mechanism does the work: `HOVER` already holds `target_enu` and
  `_tick` already streams it at 20 Hz, so moving is nudging that target.

### The leash is the actual work

An unbounded delta from a browser is how an aircraft flies into a building nobody could see. The
envelope is **enforced in the node, never in the page** — the page cannot be the thing that keeps
the aircraft safe, because `ros2 topic pub` does not run the page. Four bounds, all ROS
parameters:

| parameter | default | what it stops |
|---|---|---|
| `move_step_max_m` | 5.0 | one command teleporting the hold point across the map |
| `move_radius_max_m` | 50.0 | drifting arbitrarily far from where the operator watched it take off |
| `move_alt_min_m` / `move_alt_max_m` | 2.0 / 60.0 | descending into the ground, or climbing out of sight |
| `move_yaw_step_max_rad` | π/4 | a spin |

**Clamp, do not refuse.** A refusal near the boundary makes a held key do nothing with no
explanation; clamping gives the operator a fence they can feel. Every clamp is logged with what
was asked and what was granted, so "it stopped moving" is never mysterious.

This is a GEOMETRIC envelope on the commanded position, and it is complementary to — not a
replacement for — the PX4 rate limits `scripts/check_envelope.py` verifies from a bag.

### Deltas are body-frame, and the rotation goes in `frames.py`

An operator watching the chase camera thinks "forward", not "north". So a delta is FLU body
frame, per `docs/conventions.md` §3, rotated into ENU by the node using current yaw.

That rotation is a new opportunity for a sign error, which conventions §3 is explicit about:
*"One conversion, in one function, with a unit test."* So it lives in `control/frames.py` beside
the other conversions, with tests — not inline in the command handler.

**Safety is unchanged.** `MOVE` is accepted only from `HOVER`, so it is reachable only through a
TAKEOFF that already satisfied the SITL interlock; it re-checks the interlock anyway, because
refusing to move is safe (the aircraft holds) in a way that refusing to LAND is not.

**Then, the thing this unblocks:** the downward site survey the `SIM-44` handoff left open. The
upward survey that chose `(-8, -8)` verified clear sky and never looked at the ground, and the
gate's seed 2 has been landing on a parked car ever since. A drone that can be moved is what
makes that survey possible from a browser.

---

## `SIM-46` — the web interface becomes a ground station, in its own container

**Status:** ✅ **DONE 2026-09-01 — built, flown and verified.** `sim-webui` is a real
container (`drone-sim/webui:v1.16.0`, 2.56 GB). One hand sortie flown from the ground station:
12.0 m commanded → **12.00 m**, 0.03 m to target, held 30 s, landed and recycled to `idle`.
Teardown verified. 285 tests pass; local CI tier 1 green.

**Process placement, read from `ps` on the running stack:**

```
sim-webui  (ground station)      rosbridge_websocket · web_video_server · http.server
sim-ros2   (companion computer)  offboard_control · chase_camera · airsim_node · MicroXRCEAgent
```

The publish allowlist still holds from its new home (`/fmu/in/vehicle_command` → **0 bytes**),
all 9 telemetry topics arrive at the ground station, and both cameras stream — the chase camera
published on the companion and served to the browser by the ground station, crossing the
boundary over DDS as it would from a laptop. Screenshots: `out/sim46-webui-hover.png`,
`out/sim46-webui-idle.png`; chase video `out/sim46-handfly-chase.mp4`.

**Four things the split broke, all found by running it** — see the worklog for detail:

1. The ground-station image had **no compiler**, so `drone_interfaces` failed to build. The
   container came up with `px4_msgs` fine and `MissionCommand` missing: the browser could have
   read everything and published nothing.
2. **`pkill -f chase_camera` would have signalled the uXRCE-DDS agent's supervisor.** Moving the
   package put that string into `sim_up.sh`'s sim-ros2 entrypoint, so `pgrep -f` matched PID 44.
   The `SIM-45` version of this trap only misreported; this one would have taken every `/fmu/*`
   topic down. Caught by the test written for the first occurrence.
3. **The page percent-encoded the slashes in every camera topic.** `web_video_server` does not
   url-decode that parameter, so it answered HTTP 200, wrote the multipart boundary and closed —
   22 bytes, an `<img>` that never decodes, and a pane indistinguishable from "no camera is
   publishing". Three confident wrong theories came first (a headless artifact, the `load`
   event, `display:none`); a server log settled it in one line.
4. `/snapshot` is broken for these topics while `/stream` is fine. Not chased down; recorded
   because it misdirected one diagnostic and will meet anyone who switches endpoints.

**One build assertion was wrong and the build refused it**, which is the assertion working:
`ffmpeg` is a hard `Depends:` of `ros-jazzy-web-video-server` and cannot be removed. The claim
was narrowed to what is true — no AirSim RPC client, no msgpack, no vendored Cosys-AirSim, no
chase camera — so the boundary now rests on there being no node there that opens a display.

Worklog: [`worklog/2026-09-01-sim45-a-web-interface-over-ros-2.md`](worklog/2026-09-01-sim45-a-web-interface-over-ros-2.md)
([HTML](worklog/html/2026-09-01-sim45-a-web-interface-over-ros-2.html)), second half.

**Why.** `SIM-45` put rosbridge, `web_video_server` and the page inside `sim-ros2` — the
companion computer. That was the right call for a SITL-only survey tool and it is the wrong
shape for what this repo claims: on real hardware the ROS 2 graph runs on the Jetson and a
ground-station web page does not. It runs on someone's laptop. `sim-qgc` has modelled exactly
that boundary since the Gazebo era and is a separate container for exactly this reason.

Putting a general ROS-to-websocket bridge on the companion computer is also the thing hard
stop 1 cares about, so the move is a safety improvement as well as a fidelity one.

**The split, and the one thing that cannot move.**

| | `SIM-45` | `SIM-46` |
|---|---|---|
| rosbridge, `web_video_server`, the page | `sim-ros2` | **`sim-webui`** — the ground station |
| `chase_camera` + ffmpeg | `sim-ros2` | **stays** on `sim-ros2` |
| `offboard_control` + the SITL interlock | `sim-ros2` | **stays** — unchanged |

**The chase camera cannot move, and that is a design constraint rather than a compromise.** It
reads the renderer's screen through an X **abstract** socket, which Linux scopes to the network
namespace. More to the point: *a real aircraft has no chase camera*. It is simulator
scaffolding, in the same family as ground truth, and it belongs on the simulator side of the
boundary this ticket is drawing. A ground station that could produce it would be less faithful,
not more.

**Two packages, so the separation is physical rather than a convention:**

- `ros2_ws/src/webui/` — ground-station side. Static page and `webui.launch.py`. **No Python
  nodes at all**, so there is no code in the GCS image that could touch a simulator.
- `ros2_ws/src/chase_camera/` — simulator side. The node, `mjpeg.py`, and its launch.

NOT `perception/`: that directory's README says plainly it is "a sketch, not a package" held
for `isaac_ros_visual_slam` and `nvblox`, and taking the name for something else would spend a
reservation this project has been deliberate about.

**Image `drone-sim/webui:v1.16.0`**, from `docker/webui.Dockerfile`:

- `ros-jazzy-ros-base` (not `desktop`), rosbridge_suite, web_video_server, colcon.
- `px4_msgs` arrives by `COPY --from=drone-sim/ros2:v1.16.0` — **the same built artifact, not
  merely the same pinned SHA**. `versions.lock` calls version coupling the architecture; two
  independent builds of the same SHA satisfy that nominally, one shared build satisfies it
  literally. It also avoids a second 15-minute message build. Multi-stage `COPY --from` is
  already house style — `px4.Dockerfile` is built that way.
- **No AirSim client, no msgpack, and none of our own nodes.** The build asserts it, so the
  fidelity claim is something a `docker run` can check.
  **ffmpeg is present and that is upstream's doing** -- a hard `Depends` of
  `web_video_server`. The first draft asserted its absence and the build refused, correctly.
  The boundary rests on there being no node here that opens a display, not on ffmpeg.

**`sim-webui` joins the namespace like every other container**, via `join()` — the same one
line `sim-qgc` uses. Ports stay published on `sim-unreal`: it owns the namespace, and Docker
can only publish at container creation.

**THE TRAP THIS TICKET MUST NOT FALL INTO.** `sim_up.sh` holds the container list **twice** —
`teardown()` at `:252` removes them, and the verifier at `:294` greps a separately written
list. Updating one and not the other produces the worst available outcome: a container left
running under a teardown that printed "verified". That is the failure hard stop 5 records
("a teardown that reported success has already been found to leave four containers up for two
hours"). A test asserts the two lists name the same set.

---

## `SIM-45` — a web interface to fly and survey the world by hand

**Status:** ✅ **DONE 2026-09-01 — built, flown and verified end to end.** 21 files added,
11 changed, **41 off-target tests**, local CI tier 1 green. Six SITL flights: two hand-flown
sorties from the browser, a 3-seed `citysample-gate1`, and one baseline seed. Stack torn down
and teardown verified.

**Verified on the stack, not argued:**

| | |
|---|---|
| bring-up | 91 s, EKF origin **0.000 m** from GPS |
| chase camera | topic 9.99 Hz; **120 frames / 10 s** at 1920x1080 through `web_video_server` |
| drone camera | **63 frames / 10 s**, first frame 118,281 B, well-formed |
| telemetry | **9 of 9 topics, every field the page reads present** |
| allowlist | publish to `/fmu/in/vehicle_command` → **0 bytes on the topic**, refusal logged |
| sortie 1 | 12.0 m commanded → **11.98 m**, held 12 s, landed in 19 s |
| sortie 2 | 6.0 m commanded → **6.14 m**, landed in 11 s — same node, no restart |

**Running it found seven defects the tests could not**, every one a claim about the target:
an `ldd` assertion that needed ROS sourced (and that I had checked with `bash -lc`, which
masks it); a missing `setup.cfg` so the console script installed to `bin/` and the launch
could not find its own executable; **`pgrep -f offboard_control` matching the sim-ros2
entrypoint's own comment text**; the chase camera published BEST_EFFORT against
`web_video_server`'s RELIABLE subscription, so the topic ran at 9.99 Hz and the browser got
22 bytes; `/fmu/out/sensor_gps` not existing (it is `/fmu/out/vehicle_gps_position`); rclpy
handling SIGINT but not SIGTERM, so `destroy_node()` never ran and ffmpeg was orphaned; and
`pgrep` matching zombies. Nine of the 41 tests were written afterwards to pin these.

**The gate is 2/3 and it was 2/3 before this work.** Seed 2 fails `timeout in state land` —
the parked car the handoff names. Settled by measurement rather than argument: reverting
`offboard_control.py` to `HEAD` (byte-identical, zero occurrences of `manual`) and reflying
seed 2 reproduces it exactly — z range 0.026 m vs 0.023 m, descent +1.73 m/s vs +1.76 m/s.
**The gate did not move.** The remaining red is `SIM-44`'s open half: the site survey pointed
DOWN, which is now a browser tab.

Worklog: [`worklog/2026-09-01-sim45-a-web-interface-over-ros-2.md`](worklog/2026-09-01-sim45-a-web-interface-over-ros-2.md)
([HTML](worklog/html/2026-09-01-sim45-a-web-interface-over-ros-2.html)). Chase video:
`out/sim45-handfly-chase.mp4`.

**Publishing it beyond loopback** *(added 2026-09-01, at the owner's request)*. `WEB_BIND` takes
a comma-separated list of addresses to publish on; the default is `127.0.0.1`, and an SSH tunnel
remains the recommended way to reach it from elsewhere. Two things learned doing it: publishing
**moves** a binding rather than widening it, so the first single-address version silently took
loopback away — hence the list; and `0.0.0.0` is deliberately not documented as an option,
because that is how MAVLink 14540 reached the overlay once already. A non-default `WEB_BIND`
logs a loud three-line warning at bring-up. Verified over netbird: the page loaded from
`<overlay-ip>:8080` connected rosbridge and rewrote its video URLs to the same address.

**Reproduce:**

```bash
./scripts/sim_up.sh --display --world assets/CitySample/CitySample.uproject
./scripts/web_ui.sh start        # then open http://127.0.0.1:8080
./scripts/web_ui.sh stop
./scripts/sim_up.sh --down
```

**Out of scope, deliberately:** manual translation and yaw, waypoint editing, recording from
the browser, a map.

**Why it is wanted:** three consecutive failures (`SIM-44`, the tree; the parked car; the takeoff
corridor) came down to *where* the aircraft was put, and each was diagnosed by teleporting a
disarmed vehicle and taking photographs through a throwaway script. A person with a browser and a
live view would have found all three in minutes. Site survey is currently an archaeology exercise.

**What it must do:**

- **Fly it by hand** — a TAKE OFF button and a LAND button, at minimum.
- **See it** — the chase camera and the vehicle's own camera(s), live.
- **Read it** — telemetry: GPS, local XYZ, speed, attitude/IMU, and whatever else the graph
  already carries.

**Constraint from the owner:** as much as possible over **ROS 2** rather than new AirSim RPC
paths. That fits `docs/conventions.md` — the ROS 2 graph is the control interface, and the RPC is
a back door for ground truth. **The design below reaches this in full: the browser talks to
nothing but ROS 2.** The one RPC call left is a safety interlock, not a control or telemetry path.

---

### The three open questions, settled

**1. Transport — `rosbridge_suite`, chosen by the owner 2026-09-01.**

The alternative considered and rejected was a purpose-built HTTP+SSE server with a hard-coded
two-command allowlist, which would have needed no new dependency. `rosbridge` wins on the
project's primary rule (reuse upstream) and costs an image rebuild, two pins, and the work of
re-imposing the safety rule on top of a bridge that is general by design.

`ros-jazzy-rosbridge-suite` **2.7.0** and `ros-jazzy-web-video-server` **3.1.0** are both in
Jazzy's apt repository — checked in a throwaway `drone-sim/ros2:v1.16.0` container, not assumed.

**2. Video path — `web_video_server`, and the chase camera becomes a ROS 2 topic.**

No new measurement was needed for the vehicle cameras: `compressed_image_transport` is already
baked into the image and already measured at 15.1 Hz / 32.9 KB per frame (q95) and 17.9 Hz /
12.8 KB (q70) — see `docs/quickstart.md`. That is MJPEG-grade already, and `web_video_server`
serves a `CompressedImage` topic straight through.

The chase camera was the hard half, because it is **not a ROS topic and cannot become one over
RPC** — `AirSimCameraDirector` has no binding and `simGetImages` serves vehicle-mounted cameras
only (`scripts/record_chase.sh` documents both). It is therefore **published into the graph** by
a small node, which then makes it identical to every other camera as far as the browser is
concerned.

**That node runs in `sim-ros2` and grabs the RENDERER's X screen**, which works because of a fact
this repo already paid to learn: an X server binds an **abstract** unix socket, and Linux scopes
abstract sockets to the **network namespace** — which every container in this stack shares. It is
the same mechanism recorded at `scripts/sim_up.sh:75`, where `:99` let the chase recorder film
QGroundControl's map view instead of the world.

Verified 2026-09-01 with two throwaway containers sharing one netns:

```
filesystem socket /tmp/.X11-unix/X77 visible from the second container : False
abstract socket   @/tmp/.X11-unix/X77 from the second container        : CONNECTED
ffmpeg -f x11grab -i :77 -frames:v 5 -f mpjpeg                         : 5 JPEG frames, 8270 B
```

(The probe logged a MIT-SHM `major_code:130` error and fell back to a plain read, because the
probe shared only the network namespace. The real stack shares IPC as well — `--ipc container:`
— so the shared-memory path is available there.)

**3. Where it runs — inside `sim-ros2`. No sixth container.**

`scripts/sim_up.sh --down` removes exactly `sim-ros2 sim-qgc sim-px4 sim-xrce sim-unreal`
(`sim_up.sh:252`). Everything here is a process inside `sim-ros2`, so teardown is correct without
being touched — which is the failure this ticket was written to avoid.

Ports must be **published**, though: in the default `NET_MODE=shared` the renderer owns a private
network namespace and `sim_up.sh` publishes nothing at all, so a browser on the host can reach
none of it today. `sim-unreal` — the namespace owner — gains three loopback-only mappings.

---

### The design

```
browser (host, 127.0.0.1)
   │  :8080  static page + vendored roslib.js
   │  :9090  rosbridge websocket   — telemetry in, two commands out
   │  :8181  web_video_server      — both cameras, MJPEG
   ▼
sim-ros2 :  rosbridge_websocket   (pub glob: /mission/command ONLY)
            web_video_server
            chase_camera  ── x11grab :77 ──▶ /chase/image/compressed
            offboard_control manual:=true
   ▼  uXRCE-DDS
PX4 SITL
```

**`/mission/command`, a new topic in an already-frozen namespace.** `docs/conventions.md` §2
freezes `/mission/*` as "mission spec **in**, status and result out" — the *in* half has been
declared since the freeze and has never had a topic. This fills it; it renames nothing. The
freeze still requires a documented reason and a consumer sweep, so conventions §2 gets an entry
rather than this landing quietly.

**Manual mode is a new entry point to `offboard_control`, not a second controller.** A `manual`
parameter (default `false`, so the gate path is untouched) adds two states to the existing flat
machine:

- `IDLE` — on the ground, nothing streaming, and the **only** state besides `HOVER` exempt from
  the per-state timeout. Every existing state keeps its timeout exactly as it is.
- `HOVER` — holds the takeoff setpoint and keeps streaming `OffboardControlMode`, because PX4
  drops out of offboard after 500 ms of silence.

TAKE OFF walks `IDLE → STREAM_SETPOINTS → REQUEST_OFFBOARD → ARM → TAKEOFF → HOVER` through the
existing `_do_*` handlers unchanged; LAND walks `HOVER → LAND → IDLE`. `WAYPOINTS` is never
entered. `MissionStatus` gains `STATE_IDLE` and `STATE_HOVER` beside the existing eight, in the
`STATE_TO_MSG` dict that already fails loudly on drift.

**Telemetry** is read from `/fmu/out/*` — the same topics a real Pixhawk publishes — at
BEST_EFFORT + TRANSIENT_LOCAL depth 1 (conventions §5), through the `px4_ns` helper, never as
string literals: `vehicle_local_position` (XYZ and the three speeds), `vehicle_global_position`
and `sensor_gps` (lat/lon/alt, fix, satellites), `vehicle_attitude`, `sensor_combined` (gyro and
accel), `vehicle_status_v1`, `vehicle_land_detected`, `battery_status`, plus `/mission/status`.
**NED→ENU happens in `control.frames` and nowhere else** (conventions §3) — the page renders what
it is given and owns no conversion. Any field not arriving renders as `—` beside its topic name,
never as a plausible zero.

---

### HARD SAFETY RULE — and how a general bridge is made to satisfy it

This is a control surface with a button that arms an aircraft. It is **SITL-only** until
explicitly reworked. See hard stop 1 in `CLAUDE.md`: commanding the real Pixhawk needs per-run
human approval, and a browser button is the opposite of that.

- **The publish allowlist is enforced, and it was read before being trusted.**
  `rosbridge_library/capabilities/publish.py` checks `topics_pub_glob` **before** it creates the
  registration and returns silently on no match; `topics_pub_glob` is separate from
  `topics_sub_glob`. So `topics_pub_glob:="['/mission/command']"` means the browser can publish
  that topic and no other — `/fmu/in/vehicle_command` included. Note the parameter is a **string
  containing a list literal**, not a string array, and that an unset glob means *no checking at
  all* (`parse_glob_string("")` returns `None`).
- **Services and actions are shut off** with `services_glob:="[]"` and `actions_glob:="[]"`,
  which blocks every node's `set_parameters` — otherwise the page could retune
  `takeoff_altitude` mid-flight. rosbridge appends `/rosapi/*` to a non-`None` services glob by
  itself, so roslibjs still resolves topic types.
- **Loopback only.** rosbridge's `address` parameter defaults to `""` (all interfaces) and is set
  explicitly. Under `NET_MODE=host` the container namespace *is* the host's, so the bind address
  is what keeps the buttons off the VPN — the exposure `sim_up.sh:104` records for MAVLink port
  14540. The launcher reads `docker inspect sim-unreal` to decide, and the node's own default is
  the safe one.
- **The proof-of-sim interlock lives in `offboard_control`, not in the transport.** Manual mode
  refuses to start, and refuses each command, unless the AirSim RPC answers at
  `127.0.0.1:41451`. That is a *positive* proof that a simulator is present rather than an
  absence-of-hardware check, and putting it at the thing that arms protects every route to
  `/mission/command`, not just the browser. It is the only RPC call in the feature and it is
  read-only.
- **No authentication is claimed.** Anyone with loopback on this box can fly it. Said plainly in
  the docs rather than implied away.

---

### Scope of the first pass

**In:** take off, land, both cameras, the telemetry listed above.
**Out:** manual translation and yaw, waypoint editing, recording from the browser, a map.

**Verification.** Off-target `pytest` first — the manual state machine's transitions, its refusal
to arm without the interlock, the glob strings, and the frame conversions. Then, and **only with
the owner's go-ahead for that specific run**: `sim_up.sh --display`, a hand take-off and landing
from the browser, every telemetry field cross-checked against `ros2 topic echo`, and a 3-seed
`citysample-gate1` to prove the gate path did not move — followed by `./scripts/sim_up.sh --down`
and a verified teardown.

---

## `SIM-44` — ~~should a far-field visual impostor carry collision geometry?~~ IT IS A TREE

**Status:** 🔵 **PREMISE CORRECTED 2026-09-01 — the obstacle is a TREE, and the collision is
legitimate.** The ticket below was written from an oblique contact normal and one camera angle in
which the aircraft *looked* like it was hovering in a gap. Zooming the chase footage and pulling
the aircraft's own front camera at the same instant settles it: a branch passes through the drone,
and the onboard view is filled by trunk and canopy at `AirSim truth z = -4.98 m`. The aircraft
took off under a tree and climbed into it.

**So the proxy's collision is NOT phantom** — at least here it stands in for a real, rendered
object, and stripping it (option 1 below) would let the aircraft fly through trees. That option is
withdrawn.

**What is actually wrong is the scenario.** `citysample-*` spawns on a plaza pavement among trees
and then commands a vertical climb. With ±5 m of seed jitter, whether a seed clears the canopy is
luck: 2 of 3 pass, the third does not. The fix is a takeoff point with clear air above it, not a
change to the simulator.

**And it retro-explains the history.** Before `SIM-27`'s witness fix, the collision witness was
consuming these contacts, so the aircraft flew *through* the tree and every run looked clean.
Making collisions honest did not create this; it revealed something that was always true — **every
CitySample flight in this project's history has been passing through solid objects.**

**Still genuinely open, and narrower:** whether the *merged* proxy's collision volume matches the
rendered trees closely, or is a coarse box that happens to enclose them. The measured normal
`(-0.275, -0.781, 0.561)` is oblique, which is consistent with either a branch or a box corner.
That matters for BYO worlds, not for this fix.

**Previous status:** 🟡 open — found **2026-08-31**, the moment collisions became honest on
CitySample.

`SIM-27`'s fix stopped the collision witness consuming contacts before the physics engine saw
them. The first consequence: the aircraft now **collides with `FastGeoSurrogateActor_0`**, the
coarse far-field proxy, and one verification seed was held 4.88 m above the ground by it —
climbing at 2–3 m/s, 1,399 contacts, normal `(-0.275, -0.781, 0.561)`, i.e. an oblique face of a
box that is not where the rendered city has anything solid.

**The implication is larger than one seed.** Before the fix the engine was told about almost no
contacts on this world, so **every CitySample flight in this project's history has been passing
through the surrogate's collision volume without noticing.** Collision-free flights on this world
were not evidence of clean flying.

**The question:** a far-field impostor exists to be *seen*, not touched. Options, unmeasured:

- **Disable collision on the surrogate** (`SetActorEnableCollision(false)`, or a channel that the
  vehicle ignores) — closest to intent, but needs to be sure nothing else relies on it, and it is
  world-side rather than plugin-side.
- **Ignore it in the vehicle's collision channel only** — narrower, keeps the actor solid for
  anything else.
- **Accept it and spawn away from it** — cheapest, and dishonest: a BYO world will have its own
  proxies, so the harness should not depend on the spawn point avoiding them.

**Blocks `SIM-27`'s fix from landing:** a gate on this world cannot pass while a takeoff can be
caught by proxy geometry. The fix itself is verified for the landing defect and is waiting behind
this.

**Third defect with this actor at the centre**, after `SIM-27` and `SIM-32`'s streaming gate.

---

## `SIM-42` — a run that splits AND collides reports only the collisions

**Status:** 🟡 **open** — found **2026-08-30** on `citysample-gate1` seed 3. The run descended to
**−3.1 m AGL** — the `SIM-27` pose split, same as its two siblings — and also took **187 contacts**
with `BP_CrowdCharacter_C_6` while it did so. The gate reported:

```
[ 3/3] seed 3   FAIL  worst 0.840 m  — 187 collision(s) with BP_CrowdCharacter_C_6, FastGeoSurrogateActor_0
```

**No mention of the split.** Its two siblings, which split without hitting anything, were correctly
VOIDed and named. So the same defect reports as a VOID with a diagnosis when it happens alone, and
as a control FAILURE with a different cause when a pedestrian wanders in — and the pedestrian is
downstream of the split, because the aircraft is only among them for as long as the landing refuses
to terminate.

**Why it happens.** In `run_gate.py` the collision verdict is computed from the witness and reaches
`check_run` before the void reasons are consulted; the split's `split_void_reason` never gets to
speak because the run already has a failure. That ordering is right for the case it was written for
(a real crash must not be laundered into a void) and wrong here.

**Why it matters more than a mislabelled seed.** It is the exact shape `SIM-27` step 2 was built to
remove: a *consequence* named where the *cause* should be. A gate where every affected seed also
clips scenery would report a fleet of collision failures and never mention the landing defect at
all.

**Not obvious what the right rule is**, which is why this is a ticket rather than a patch:

- **Split wins when the split trips first.** Defensible — the collisions happened during a descent
  that should have ended — but it needs the timestamps to compare, and `pose_split_fault` carries
  one while the witness's records carry their own.
- **Report both.** A verdict is one line, but nothing stops the seed carrying `also_collided`, and
  the summary already prints a separate pose-split line.
- **Never void a run with collisions.** Simplest, and probably wrong: it hides the cause exactly
  when the world is most obviously involved.

Whichever it becomes, the report must stop dropping one of the two facts on the floor.

---

## `SIM-41` — a re-run silently destroys the evidence a ticket is built on

**Status:** 🟡 **open** — found **2026-08-29** the expensive way: re-flying
`citysample-sensors` seed 1 for `SIM-27` step 1 overwrote the 2026-08-27 failing run's trace,
result JSON, chase video and MCAP bag. `SIM-27`'s START HERE section cites those files by name as
its freshest evidence. Only a partial copy survived, and only by accident.

**Nothing here was a bug.** `run_scenario.py` clears `<tag>-landing.jsonl`, `<tag>.json`,
`<tag>-chase.mp4` and the bag up-front *on purpose*, and the comments say why: a stale file
reported as this run's evidence is worse than no file, and this repo has already had a run cite a
video recorded twenty minutes earlier. The tag is `<scenario>-seed<N>`, which is also correct —
it is what makes an artifact traceable to the run that produced it.

The two correct rules combine into a trap: **the freshest evidence for a defect lives at exactly
the path the next reproduction attempt will delete**, and the more important the run, the more
likely someone re-flies that seed.

### Options, roughly in order of cost

- **Archive on clear, when the previous run FAILED or VOIDED.** Move the existing artifacts to
  `out/archive/<tag>-<ISO8601>/` instead of deleting, but only when the previous `<tag>.json`
  records a non-success. Cheap, keeps the up-front clear (so no stale-evidence regression), and
  bounded — successful runs are still overwritten, which is what makes it affordable on a 40-seed
  gate. Deletes nothing, ever, that recorded a failure.
- **Refuse and require a flag.** `--overwrite-failed-run` to re-fly a seed whose last result was a
  failure. Safer, but it interrupts a gate, which is where re-flying is normal.
- **Document only.** A rule in `AGENTS.md`: archive before re-flying a cited seed. Free, and
  exactly as reliable as the person remembering it — which today it was not.

**Recommended:** the first. The evidence that matters is precisely the evidence of failure, and it
is the one case where the up-front clear has nothing to protect.

---

## `SIM-40` — the landing probe has never reported how it exited

**Status:** 🟡 **open** — found **2026-08-28** by the `SIM-27` step-2 verification flight. The
specific instance is **already fixed** on that branch; this entry exists for the pattern and the
audit it asks for.

`probe_landing.py` ends with the one line that says what it saw:

```python
print(f"probe: {n} samples, {errs} errors, split {'DETECTED' if watch.fired else 'not detected'}")
```

It never printed. `run_scenario.py` stops the probe with `pkill -INT`, and the interrupt lands
wherever the process happens to be — overwhelmingly in the `time.sleep` at the bottom of the loop,
not in the RPC call that had the `except KeyboardInterrupt`. So every run since the probe went
always-on (2026-08-12) ended with a traceback in `/tmp/probe_landing.log` instead of its summary:

```
File "/tmp/probe_landing.py", line 222, in main
    time.sleep(max(0.0, period - (time.time() - loop)))
KeyboardInterrupt
```

**What it cost.** The error count is reported *only* on that line, and the whole point of it is
written in the file itself: *"'No divergence' and 'the RPC was dead for 90 s' must not look the
same from outside."* They looked the same, for sixteen days. The `max_pose_split_m` in every
result JSON is computed from whatever samples the trace happens to hold, and nothing said whether
the probe had been healthy while collecting them.

**And the docstring asserted the opposite** — *"Printed on the way out however we leave, including
SIGINT"* — with a comment explaining why that mattered. A claim about behaviour, written next to
the code, contradicted by the code, and never executed against.

### The pattern, which is the actual ticket

This is the same shape as `SIM-22`'s collision witness, `SIM-38`'s three counters and `SIM-33`'s
`pgrep -x`: **a component reporting "nothing to see" through the same path it uses for "I could
not look."** The repo keeps rediscovering it because the failure is silent by construction.

**Do:**
- Audit every `pkill -INT`-stopped helper for the same hole. Known candidates: `watch_video.py`,
  `watch_collisions.py`, `record_chase.sh`'s ffmpeg, and anything else stopped by signal in
  `run_scenario.py`'s `finally` block. Each one's exit report should be proven to survive a real
  SIGINT, not assumed.
- Give the probe's summary a machine-readable home. A line in a container-local log is not
  evidence anyone reads; `errs` belongs in the result JSON next to `probe_written`, so a run whose
  RPC was dead for 90 s cannot report a clean `max_pose_split_m`.
- Where a docstring asserts runtime behaviour, make it a test or delete the claim. This one was
  wrong for sixteen days and read as reassurance the whole time.

**Not this ticket:** the SIM-27 detector itself, which is fixed and tested.

---

## SIM-39 — The required check was red on `main`, so the merge gate was not gating

**Status:** ✅ **done 2026-08-28** (PR 65). `off-target-tests` is green on `main` again.

**The durable finding is not the test fix.** `off-target-tests` is the check branch protection
requires, and it was **red on seven consecutive `main` runs** — last green `c445863`,
2026-08-18 02:22Z. Every merge in that window went past it with `--admin`. Which means: for ten
days, **a real regression in that check would have been indistinguishable from the standing
failure**, and nothing would have caught it.

**`--admin` is for the APPROVAL requirement, not for a red required check.** Branch protection
here needs a reviewer approval that cannot be supplied from this machine, which is the whole
reason `--admin` is the documented merge path (see `merge-with-admin-flag`). It is not a licence
to merge past a failing check. If the check is red, either the branch broke it — fix the branch —
or `main` is already broken, in which case that is the work, and it comes first.

**Why it could never have passed.** Two tests needed
`vendor/Cosys-AirSim/Unreal/Environments/Blocks/Blocks.uproject` on disk, because `resolve_world`
ends in `if not p.is_file(): sys.exit(...)`. `vendor/` is gitignored and arrives in quickstart
step 0.2, long after CI runs — so on the runner both reported *"world not found"* naming a file
that plainly exists on the workstation. They could only ever pass on a machine that had already
built the vendored tree. Same family as the `COPY vendor/` mistake in `SIM-37`: work that assumes
a tree CI does not have.

Fixed by rooting world resolution in a throwaway tree, which keeps what the tests protect (a
relative `world:` anchors to the repo, not the caller's cwd) and drops the dependency on 2.4 GB
of vendored source. The third case — running from outside the repo root — was added explicitly,
since it was the behaviour those two protected and was only ever implied.

**Verified the way the failure happens**, not by running the suite in place, where the file
exists: the tree was copied *without* `vendor/` and the suite run against that copy. 206/206,
against 2 failed / 203 passed for `main`'s version.

Worklog: `docs/worklog/2026-08-28-sim39-a-red-check-that-could-never-be-green.md`.

---

## SIM-38 — A scenario cannot ask for anything but RGB

**Status:** ✅ **done 2026-08-27.** A scenario declares what it wants and the bag has to prove
it got it:

```yaml
sensors:
  - depth
  - lidar
  - imu
```

Which does three things: **starts the perception graph and blocks until the topics exist**
(`sim_up.sh` does not start `airsim_node`), **appends** those topics to `record_topics` rather
than replacing it — cameras bring their `camera_info` automatically — and **counts the messages
in the finished bag**, VOIDing the run if a requested sensor recorded nothing — or if the bag
cannot be counted at all. **Void, not fail**, on the same reasoning as the stale-EKF-origin check:
instrumentation broke, not the aircraft. It is the stricter verdict, since any void blocks the
criterion outright where a failure only lowers a rate. The names come
from `verify_sensors.py` so the two cannot drift; an unknown name is **fatal**, because a typo
would otherwise record nothing and read as "this world has no LiDAR".

**Verified by flying both worlds.** Blocks PASS 0.784 m, 2.0 GB bag, and the counts reach the
**gate report**: 1481 depth frames against 1481 `camera_info`, 736 GPU-LiDAR, 34855 each of
IMU / GPS / magnetometer / odometry. CitySample: 1948 / 1948, 973, 78548 each — its flight FAILs
on the parked `SIM-27` landing split, which is unrelated to this and does not stop the capture.
A normal bag is ~840 KB, so the size alone says the data arrived.

**Cost, measured:** ~30 s extra settle per bring-up, and on CitySample the rates run about a
third of Blocks — depth ~10.5 Hz, GPU-LiDAR ~5.5 Hz. Bags go 840 KB → 2–2.6 GB. Default **off**
and declared per scenario, not globally: a 40-seed gate would pay that forty times. The owner's
call was that the bag matters more than its size — *"we should always be able to get this if
enabled"* — so the run fails rather than quietly capturing less.

**Review (PR 64) found a FOURTH of the same shape**, one level up: the counter returned a bare
`{}` for every failure mode and the caller left the run scoring PASS — so "the bag cannot be read"
and "the bag is fine" took the same branch, in the function written to stop that. Reachable
*because* of this feature: 2.6 GB bags, and the recorder's 60 s wait-then-kill kills the
`docker exec` client rather than the in-container writer, so an unfinalised mcap has no
`metadata.yaml`. Also fixed there: a duplicate `airsim_node` on every reused stack (the flow hard
stop 5 prescribes), which multiplied the counts and would have hidden a dead sensor behind a
surviving publisher; a readiness check whose docstring described `/clock` while it tested topic
advertisement; a config typo scored as a flight failure rather than aborting in a second; a
clobbered `failure_reason`; the scalar `sensors: depth` spelling; and counting by re-reading
2.6 GB when rosbag2 already stores the numbers. Tests 199 → 205.

**Three bugs, all one shape**, all found by running it rather than reading it, and all pinned by
tests now: counted **on the host**, where `rosbag2_py` does not exist, so a run holding 78548 IMU
messages reported `sensor_message_counts: None`; attached to **one of three** `run_flight` return
paths, and not the one that runs; and executed through `dexec`, which is `docker exec` **without
a login shell**, so `import rosbag2_py` raised `ModuleNotFoundError` inside a swallowing
`except` — the exact trap `ros-profile.sh` exists to close, documented in three places, walked
into anyway. Each returned "no evidence", which takes the same branch as "no problem".

`rgb` is in the vocabulary but has not been exercised — every run so far declared the other six,
since the vehicle camera and chase video already cover it.

Worklog: `docs/worklog/2026-08-27-sim38-three-ways-to-report-no-evidence.md`.

**Original status:** 🔵 open, raised 2026-08-26 from the owner's request — *"when running a
scenario or a test, can we also have an option to also get sensor other than rgb?"*

---

## SIM-37 — The AirSim ROS 2 wrapper is not part of bring-up

**Status:** ✅ **done 2026-08-19.** The wrapper is baked into `drone-sim/ros2`, so a stack
brought up by `sim_up.sh` alone has the sensor **package** — the graph still has to be
launched (`perception.launch.py`), which is what `SIM-38` now does for a scenario that asks. **Verified on a cold stack with no
`build_airsim_wrapper.sh` and no manual source lines: `airsim_ros_pkgs` present,
`AirsimROSWrapper Initialized!`, and all 14 `verify_sensors.py` checks passing** — the same
sequence that produced 9 of 9 FAIL, "no messages", an hour earlier.

**Why the image rather than a bring-up step:** the wrapper is version-locked to the pinned
Cosys-AirSim SHA (`5.8-v3.4.1` / `a552dd6c`), which is the argument `px4_msgs` and
`px4_ros_com` already make in that Dockerfile — and building it per bring-up would cost ~90 s
a seed, which on a 40-seed gate is an hour. Only the five subtrees the build reads are copied
(~52 MB of a 2.4 GB vendored tree); the image went 4.40 → 4.60 GB.

**`ros-profile.sh` sources the overlay too**, which was nearly missed: the package can be
present and `ros2 launch bringup perception.launch.py` still fail with "package not found",
because `docker exec` bypasses the entrypoint. That is the exact gap that profile exists to
close. Guarded on the file, so an older image still opens a usable shell.

`scripts/build_airsim_wrapper.sh` is kept: it still builds into a running container, which is
how you test a wrapper patch without rebuilding the image.

**Original status:** 🔵 open, raised 2026-08-19 while trying to satisfy `SIM-11`'s acceptance
criterion 2 — which could not be measured at all until this was done by hand.

`build_airsim_wrapper.sh` compiles the wrapper **into a running container** at `/airsim_root`, so
it does not survive a teardown, and **`sim_up.sh` never runs it**. A freshly brought-up stack
therefore has no `airsim_ros_pkgs`: `perception.launch.py` dies with *"package 'airsim_ros_pkgs'
not found"*, and there are **no camera, depth, LiDAR, AirSim-IMU, magnetometer or odometry
topics** at all.

**Measured consequence:** `verify_sensors.py` against a freshly-up CitySample stack reported
**9 of 9 checks FAILED, "no messages"** — which reads exactly like a world whose sensors are
broken. The sensors were fine; the graph was never running. After building the wrapper by hand,
the same stack passed every check.

**Why it has gone unnoticed:** nothing in the flight path needs it. The gate, `run_scenario.py`
and every flight this project has flown use PX4 telemetry over uXRCE-DDS, which comes from
`sim-px4` and `sim-ros2`'s own workspace. So the sensor half of the graph is exercised far less
often than the flight half, and its absence is silent.

**The work:** either have `sim_up.sh` build the wrapper when it is missing (a ~90 s step, so
probably opt-in or cached), or bake it into the `drone-sim/ros2` image so a container comes up
with it. The image is the better answer if the wrapper is version-locked to the pinned
Cosys-AirSim SHA, which it is.

**Until then, say so:** any claim about sensor rates or perception behaviour must state whether
the wrapper was built for that run. A run without it is not evidence that sensors work, and — as
above — is easily mistaken for evidence that they do not.

---

## SIM-33 — Give the stack a teardown command

**Status:** ✅ **done 2026-08-18.** `./scripts/sim_up.sh --down` tears the stack down and
**prints every check**, exiting non-zero if anything survives. It stops `record_chase.sh`
first (so ffmpeg gets SIGINT and the mp4 keeps its moov atom) and removes the canonical five
containers from `sim_up.sh`'s own list, including `sim-xrce`.

**Proven able to FAIL, not just to report success** — which is the point, after a branch whose
worst defect was a guard that never executed. Against a live stack it reported the four
containers with ages, `UnrealEditor` 931470, `px4` 931985, `Xvfb :77` 931530 with its full
command line, and the GPU holder 931470 at 4569 MiB — the same PID as the renderer, which is a
free cross-check. Exit 1. Then `--down` on that same stack returned all-clear, exit 0.

**A real bug surfaced while testing it, and it is this ticket's own failure mode.** Under
`set -euo pipefail`, `pgrep` exiting 1 for "no match" — the *normal* answer — aborted the
verifier mid-report. It printed one line and exited 1; had it aborted a few lines later it
would have printed an all-clear having checked almost nothing. Guarded, and pinned by a test
that walks the function for unguarded captures.

The ~50 lines of hand-verification caveats in `.ai/AGENTS.md` are replaced by the command plus
the reasons each trap exists — every one having produced false evidence here.

**Original status:** 🔵 open, raised 2026-08-16 by the review of PR 55 (the teardown rule) — the
rule demands a verified teardown after every flight, and the repo had no way to do one.

`sim_up.sh` has a `teardown()` (line 219) but it is only called at the *start* of a bring-up
(line 735) to clear a previous stack. `scripts/sim_down.sh` does not exist, despite being reached
for by name more than once — every teardown in this session silently fell through to a hand-typed
`docker rm -f`. Hand-typed lists have consistently missed **`sim-xrce`**, which the canonical list
at `sim_up.sh:224` includes precisely because a stale one holds udp/8888 and `MicroXRCEAgent`
**exits 0 when it fails to bind**. The failure then surfaces as a silently broken *next* bring-up,
nowhere near its cause.

**The work:** a `--down` flag on `sim_up.sh` (or `scripts/sim_down.sh` delegating to it) that runs
the same `teardown()` and then *verifies* rather than assumes — `docker ps`, the `pgrep` caveats
now recorded in `.ai/AGENTS.md` (15-char `comm` truncation, scripts whose `comm` is `bash`, `-f`
matching the asking shell), a display-scoped `Xvfb` check, and `nvidia-smi --query-compute-apps`.
It must stop `record_chase.sh` **first**: `docker rm -f` SIGKILLs ffmpeg and the mp4 loses its moov
atom — the very evidence hard stop 5 requires.

**Why code rather than a longer rule:** the rule is now ~50 lines of caveats about how to verify by
hand, and every caveat is a way to get it wrong. A command that does it and prints what it checked
replaces all of them, and cannot drift from `sim_up.sh:224`.

---

## SIM-32 — Don't step physics until the ground exists

**Status:** ⏸️ **PARKED 2026-08-16 by the owner** — "let's use the simPause method as the
official solution for now, we can check back on this in the future." The **official solution for
the falling vehicle is `SIM-30`'s pause-and-probe**, which ships and works. `SIM-32` stays as a
recorded negative result at
`patches/cosys-airsim/experimental/0007-gate-physics-on-streaming.patch`.

**It is under `experimental/` because review caught that it was NOT "applied to nothing"** — the
claim the first version of this entry made. Since `SIM-25` the one glob is `vp_list` in
`scripts/vendor_patches.sh`, which globs
`patches/cosys-airsim/*.patch` and apply anything touching `Unreal/`, which `0007` does, so the
next world conversion would have shipped the gate and killed bring-up. `experimental/` is outside
that non-recursive glob. **Nine** known defects are recorded in `patches/cosys-airsim/experimental/README.md` as blockers
for un-parking (five from the first review pass, three more from the second, and one of the
originals rewritten because its mechanism was backwards). Two are severe: a `simPause` during the
gate window **wedges** the gate — `ASimModeBase::pause` calls `SetGamePaused`, no AirSim actor
sets `bTickEvenWhenPaused`, so `Tick()` stops and neither the gate nor its escape timer can
advance — and `continueForTime` busy-waits the game thread to the same effect.

**TESTED 2026-08-26 — THE STORAGE HYPOTHESIS IS WRONG. Do not re-run this experiment.**
CitySample was copied to the internal NVMe (119 GB) and one seed of
`citysample-updown-30m` flown from each disk — same scenario, same seed, only the storage
differing:

| | spinning disk | NVMe |
|---|---|---|
| max landing split | +107.41 m | **+107.56 m** |
| samples split >0.5 m | 65% | **65%** |
| collisions | 1343 surrogate | 1337 surrogate |
| seed wall time | 890 s | **331 s** (2.7× faster) |

0.15 m on 107 m is noise and the split percentage is identical — **while the world loaded
2.7× faster**. The far-field surrogate is therefore not proxy geometry lingering because the
disk is slow; the integrator refuses that contact as ground however quickly the real cells
arrive. So the sentence below is confirmed on its first half and **wrong on its second**:
slow storage does not cause the bug, and it does not set the blast radius either. The NVMe
copy has been deleted.

The run did establish one thing worth keeping: CitySample work is **2.7× faster** from the
NVMe (890 s → 331 s a seed). That is a scheduling choice, not a correctness one — worlds are
exempt from the NVMe preference since 2026-08-17.

**The hypothesis as it stood, kept because the reasoning is still instructive:** CitySample lives on
the 7 TB **spinning disk**, against this project's own rule that the simulator's live working set
belongs on the internal NVMe. Both cold runs took ~5 minutes to render a first frame, and the gap
between the gate's release at 0.400 s and the real city arriving is what the vehicle falls through.
On NVMe that gap should shrink by roughly the ratio of the load times — plausibly to the point
where the surrogate is replaced before the vehicle has fallen anywhere that matters.

Stated precisely, because the distinction decides whether the revisit is worth it: **slow storage
does not cause the predicate bug, it sets its blast radius.** `IsStreamingCompleted` would still
answer `TRUE` on the surrogate on the fastest disk in the world — that is semantics, not timing.
What storage changes is how long the vehicle is left standing on an answer that is about to stop
being true. *(That last clause is the part the measurement above refuted.)*

**Previous status, kept for the record:** 🟡 BUILT AND TESTED 2026-08-16 — the mechanism works; it is slow, not broken.
`patches/cosys-airsim/0007` exists and is **not applied to anything**; the vehicle no longer falls,
and the simulator never starts. Both halves of that sentence are results.

**IT PROVED THE MECHANISM.** On CitySample, with the gate in place, the vehicle sat at
`z = -0.0000, vz = 0.0000` for the entire fifteen-minute load — where every previous run had it
hundreds of metres down at 8.5 m/s by that point. `ensure_grounded` took its no-op path and
reported `on ground` without doing anything. Nothing had to detect, hold, probe or repair a fall,
because there was no fall.

**AND IT HUNG, WHICH IS THE FAILURE THIS PLAN NAMED IN ADVANCE.** Physics never started at all.
Proven, not inferred: lifting the vehicle 5 m left it at `z = -5.0000, vz = 0.0000` indefinitely —
nothing was stepping. Two things went wrong together:

- **`IsStreamingCompleted(nullptr)` apparently never returns true on CitySample.** This is the
  exact risk the plan flagged: the strictest form of the question, on a world whose traffic and
  crowds stream continuously. The plan said the timeout would cover it. It did not.
- **~~The timeout never fired.~~ CORRECTED 2026-08-16 — the timeout works.** Tested directly with
  a build whose streaming check was forced `false` and whose ceiling was cut to 30 s: the vehicle
  was held at `z = -8.000, vz = 0.000` for ~38 s, then released, fell, and settled at `z = 0.698`.
  `ASimModeWorldBase::Tick` does run — `ASimModeWorldMultiRotor` overrides `BeginPlay` but not
  `Tick` — and the accumulator advances.

  **So the earlier claim was wrong, and wrong in a specific way worth recording: I did not wait
  long enough.** The budget counts TICK time, and the game thread is stalled for most of a
  CitySample load, so 300 s of ticking is far more than 300 s of wall clock. Declaring the escape
  hatch broken after a few minutes was a conclusion the evidence did not support.

The plan's own words were *"a gate with no escape is a hang, which is a worse failure than the one
being fixed"*. The escape was written and it did not work, which is worse than not having written
it: the design looked covered.

**A second consequence, not in the plan.** Holding physics starves PX4's HIL sensor stream — 88
`ERROR [simulator_mavlink] poll timeout 0, 25` lines while the gate held. PX4 connects to TCP 4560
and then receives nothing. Even with the hang fixed, **gating physics while PX4 is already running
is the wrong order**: this only makes sense combined with `SIM-10`, starting PX4 after the gate
releases. The two tasks are coupled and were treated as independent.

**Cost, now measured rather than estimated:** the plugin compiles in **21.8 s**
(`Result: Succeeded`), and the artifact drops into a world by copying `Binaries/Linux` plus the
patched sources. The 396-file figure quoted earlier was always about integrating CitySample, never
about changing the plugin.

**Everything was restored:** CitySample's plugin returned from backup (0 `SIM-32` strings), the
Blocks environment reverted and rebuilt clean, no containers left running. The patch is on the
branch, and now parked under `patches/cosys-airsim/experimental/` — see the corrected status above.

**Where it stands after step 1 (measured 2026-08-16 — worklog
`docs/worklog/2026-08-16-sim32-gating-physics-on-streaming.md`).**

Scoping the query to the vehicle **works**: `IsStreamingCompleted(Activated, {source at
getUUPosition()}, bExactState=false)` returns a verdict in **0.4 s**, against a `nullptr` query that
never resolved and always paid the 300 s ceiling.

**And 0.4 s is the wrong answer.** The on-screen log named the mechanism: `Collision#2 with
FastGeoSurrogateActor_0`. The vehicle came to rest on the **far-field surrogate**, whose cells are
legitimately `Activated` — so the query answers truthfully about a world that is complete *for the
detail level requested at that instant*. Roughly five minutes later the real cells replaced the
surrogate, the support vanished, and the vehicle fell **32 m** (`z = +31.96, vz = +8.57`) before
landing on the real ground at `z = +0.751`. The screen was still black at 02:52:25, five minutes
after the gate had declared the world settled.

Caveat carried honestly: the collision line and the timeline are the evidence. The surrogate swap
itself is **not** instrumented, so that account is the leading explanation, not proven.

**`SIM-10` is now demonstrated, not predicted.** The run died on no finite EKF origin with **166**
`poll timeout` errors and PX4 reporting `GPS Vertical Pos Drift too high` / `height estimate not
stable`. Holding physics starves the HIL stream, and PX4 starts as soon as TCP 4560 accepts.

**Step 1 is done, and it rules the predicate out (measured 2026-08-16, second cold run).**

Instrumented to evaluate the query every tick for 600 s, logging on change rather than latching.
Complete trace across the whole window:

```
SIM-32 probe: streaming settled -> TRUE at 0.400 s
```

**One transition. `TRUE` at 0.400 s, never `FALSE` again in 600 s** — a window that covers the
period in which the previous run's vehicle fell 32 m. So `0.400 s` is deterministic (identical on
two cold bring-ups), and **a dwell requirement cannot fix this**: dwell only helps if the signal
changes, and this one reads `TRUE` continuously straight through the surrogate being replaced by
the real city. The vehicle ended resting at `z = +0.752` against `+0.751` last run — the same
fall-then-land sequence, reproduced to the millimetre.

**What is ruled out:** `IsStreamingCompleted(Activated, {source at the vehicle})` cannot express the
question the gate needs. It answers "are the currently-requested cells activated", which is true of
the far-field surrogate and stays true as detail levels swap underneath. It has no notion of "the
ground under me is the ground that will still be here in a minute".

This is a negative result about the **predicate**, not the gate. The gate mechanism is sound and
measured — physics holds, the escape releases. What has no working implementation is the condition.

**Next, in order:**

1. **Find a predicate outside the streaming subsystem.** Untested candidates: a **downward trace**
   from the vehicle gated on the hit actor not being a `FastGeoSurrogateActor`/HLOD proxy (asks the
   question literally, and the surrogate is nameable — that is how it was caught at all); or waiting
   on the specific cell containing the spawn point, if World Partition exposes that granularity.
2. **Fold in `SIM-10`** — PX4 must start after the gate releases. Both cold runs died on no finite
   EKF origin because holding physics starves the HIL stream. The two tasks are one.
3. Only then measure over N cold bring-ups — and on **NVMe**: CitySample currently lives on the
   7 TB spinning disk, against this project's own rule, which inflates every duration here.
4. **Live option: don't ship this.** `SIM-30`'s pause-and-probe already works. The gate is the
   better design, but "better design, no working predicate" does not beat "working".

**Observability defect found while measuring:** the gate reports via
`UAirBlueprintLib::LogMessageString`, which renders only to the on-screen Slate overlay — it never
reaches stdout, so `docker logs` shows nothing and the verdict is invisible to any headless run.
It had to be read off a screenshot. **Fixed** — `UE_LOG` added alongside, and the second run's
verdict came straight out of `docker logs`.

**Superseded plan text follows.**

**Status when planned:** 🔵 open, designed 2026-08-16, nothing built. Every unknown named when this was
first proposed has since been resolved against the actual engine and plugin sources — see
"verified before building" below. This is the fix `patches/cosys-airsim/0005` deferred, and the
one that would close `SIM-10`.

**The problem, in one line.** On a World Partition world the vehicle starts falling on the first
physics tick, while the terrain under it is still streaming in. Everything built so far has raced
that or survived it; nothing has removed it.

| Approach | Status |
|---|---|
| Register the pawn as a streaming source (`0005`) | shipped — **necessary, not sufficient**, 2 of 3 |
| Pose-hold the falling vehicle (`SIM-30`, first cut) | **failed** — holds are applied by the very game thread streaming blocks |
| Pause physics, probe for ground (`SIM-30`, shipped) | works, and is a workaround: timing constants, a budget, a probe loop |
| **Gate the physics start (this)** | the fix — the vehicle never falls, so there is nothing to detect or repair |

**Where the gate goes.** `ASimModeWorldBase::startAsyncUpdator()`
(`Unreal/Plugins/AirSim/Source/SimMode/SimModeWorldBase.cpp:42`) is what begins stepping —
`physics_world_->startAsyncUpdator()`. Hold that until streaming around the vehicle has completed.

**VERIFIED BEFORE BUILDING, against the engine and plugin rather than assumed:**

- **The right question is askable.** `UWorldPartitionSubsystem` exposes three forms
  (`WorldPartitionSubsystem.h:92`): a query-source form, `IsAllStreamingCompleted()`, and one
  where *"the test is reduced to streaming levels affected by the optional streaming source
  provider"*. **Use the scoped form.** `IsAllStreamingCompleted()` is the trap — in a world with
  MassAI traffic and crowds constantly streaming, it may never be true.
- **"Inert" means not starting the updator, not disabling pawn physics.** UE physics does not
  move this vehicle: AirSim's own integrator writes `SetActorLocationAndRotation` through
  `PawnSimApi::setPose` (`PawnSimApi.cpp:646-662`). Gating UE physics would have done nothing —
  this was a real misconception, resolved by reading the code.
- **It cannot deadlock on a frozen source.** The worry was that streaming might stall if the
  source never moves. `SIM-30`'s `simPause` experiment disproves it empirically: physics paused
  420 s with the pawn completely static, streaming still completed, and the vehicle landed on
  release. A stationary source drives streaming perfectly well.

**Cost, corrected.** A **plugin rebuild only**. CitySample's own `Source/` contains **zero**
references to AirSim and does not list it as a module dependency, so its 396-file project build
is not implicated — that number belongs to integrating the project, not to changing the plugin.
`scripts/build_blocks.sh` already builds the plugin, and the artifact drops into any world with a
matching engine version and target.

**Risks to design around:**

- **The wait must not block the game thread.** Blocking inside `startAsyncUpdator` would stall the
  very thread doing the streaming — self-defeating. Poll on tick, or defer the start.
- **A timeout is mandatory.** If streaming never completes, the sim must start anyway and say so;
  otherwise bring-up hangs forever with no diagnosis. The failure has to be louder than a hang.
- **Vendored-code surgery.** Lands as a patch under `patches/cosys-airsim/` with a
  `docs/vendor/cosys-airsim.md` entry, per the least-destructive rule; the vendored tree stays
  byte-identical to upstream.

**Done means:** CitySample cold-starts with the vehicle **never leaving the ground** — no fall to
detect, `ensure_grounded` taking its no-op path every time — over N cold bring-ups, not one. And
Blocks unaffected.

**What it would let us delete.** If this works, `SIM-30`'s pause-and-probe becomes a fallback for
worlds running an unpatched plugin, and `SIM-10`'s "the real fix is ordering, not repair" is
finally satisfiable: PX4 could start knowing the vehicle is already at rest.

---

## Not in this backlog

Recorded so they are not smuggled in:

- **Reviving the Gazebo baseline or Isaac Sim.** Both are retired. Their backlogs, and the
  measurements that retired them, are preserved in [`history/`](history/) — nothing here
  depends on either.
- **A second ROS 2 distro**, except via the documented, evidence-gated `ros2_distro_fallback`
  entry in `versions.lock`.
- **The applications people build on the simulator** — planners, language-driven navigation
  clients, benchmark harnesses. They are what the simulator is *for*; they are not what this
  repo ships.
- **Anything touching the real aircraft.** A real flight needs explicit per-run operator
  approval, every time (`.ai/AGENTS.md:120`).
