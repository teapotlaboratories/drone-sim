# Local patches — Cosys-AirSim

Upstream: https://github.com/Cosys-Lab/Cosys-AirSim
**Pinned: tag `5.8-v4.0.0` · SHA `70a0fd1f`** (since SIM-59, 2026-12-21; was `5.8-v3.4.1` · `a552dd6c`) (a SHA, never a branch — `main` has already
migrated 5.5 → 5.6dev → 5.7pdev → 5.8, and there is no `5.5` branch upstream at all).

**The vendored tree is byte-identical to upstream.** `git status --porcelain vendor/` reports
zero modifications. The applied deviations live in `patches/cosys-airsim/*.patch` and are applied to
build copies, never to `vendor/`. They come in two kinds, and `scripts/vendor_patches.sh`
decides which is which:

- **ROS 2 wrapper side**: applied to `/airsim_root` by `docker/ros2.Dockerfile` at image-build time
  since `SIM-37`, and by `scripts/build_airsim_wrapper.sh` when testing a patch without an image
  rebuild.
- **Unreal plugin side** (`0005`, `0006`, `0012`, `0013`): applied by `scripts/build_blocks.sh`. The plugin
  has therefore not been stock since `0005`; the image-quality measurements of 2026-08-03 were
  taken on the stock binary (md5 `2122e037`).

Each is an upstream defect found by running the thing, not a local preference.

> **TWO patches exist that are deliberately NOT applied** — `experimental/0004` below and
> `experimental/0007` (§4b), both UE-plugin-side. The "only patch that would touch the UE
> plugin" wording below predates `0007` and predates `0005`/`0006`; read it as history.
>
> **A fourth patch exists and is deliberately NOT applied.**
> `patches/cosys-airsim/experimental/0004-scene-capture-ldr.patch` changes the `Scene` capture
> source from `SCS_FinalToneCurveHDR` to `SCS_FinalColorLDR` (`PIPCamera.cpp:178`). It is the
> only patch that would touch the **UE plugin**, and it is excluded because the build script
> globs `patches/cosys-airsim/*.patch` — the `experimental/` subdirectory is outside that glob.
>
> **It has never actually run.** It was built and deployed on 2026-08-02 and recorded as a
> negative result, but on 2026-08-03 the plugin loader was found to have been resolving a
> *different* copy: `inject_airsim.py --force` had left backups inside `Plugins/`, Unreal
> de-duplicates plugins by name+version and kept the stale one, so the patched binary was
> ignored. The md5 check that "verified" it inspected the file on disk, not the one the engine
> loaded. **The negative result says nothing about the patch.**
>
> **It is not needed.** The washout it was written to fix was traced to three other causes
> entirely (RGB read as BGR in the measurement client, the camera being inside world geometry,
> and Lumen GI being explicitly disabled). With those addressed on the **stock** plugin,
> AirSim's capture matches Unreal's own render of the same view to 1.15 of 255.
>
> See `patches/cosys-airsim/experimental/README.md` and
> `docs/worklog/2026-08-03-c11-washout-root-cause.md`.

> **Line endings.** Cosys-AirSim sources are **CRLF**. A hand-written LF hunk fails with
> `Hunk 1 FAILED (different line endings)` — this cost a build cycle. Every hunk here was
> **generated from the real file**; regenerate the same way if one ever drifts.

---

## 1. `0001-mutually-exclusive-callback-group.patch`

**Date:** 2026-08-01 · **File:** `ros2/src/airsim_ros_pkgs/src/airsim_node.cpp:22`
**One word:** `CallbackGroupType::Reentrant` → `MutuallyExclusive`

**Symptom.** `airsim_node` connects, logs `AirsimROSWrapper Initialized!`, then aborts before
publishing anything:

```
eprosima::fastcdr::exception::BadParamException: The string contains null characters
```

**It is a data race, not a bad string.** A `Reentrant` group on a `MultiThreadedExecutor` lets
`drone_state_timer_cb` re-enter concurrently, so threads race on the shared per-vehicle
`curr_odom_`. Copying a `std::string` while another thread reassigns it is a torn read, which
Fast-CDR reports as embedded NULs.

**How it was proved, after three wrong guesses.** Segmentation object names (255, clean), the
RPC settings string (4827 chars, clean) and the frame-id constants (plain literals) were all
checked and all innocent. A gdb backtrace put the abort in `publish_odom_tf`, and hex-dumping
both frame ids there produced **862 prints containing zero `00` bytes while it still aborted** —
refuting the whole class of "which string holds a NUL" and forcing the race explanation. The
tell was that **30% of consecutive log timestamps were out of order** for a single vehicle.

---

## 2. `0002-camera-info-frame-id.patch`

**Date:** 2026-08-02 · **Files:** `airsim_ros_wrapper.cpp` (`:1916` + 2 call sites),
`airsim_ros_wrapper.h` (`:305`)

`generate_cam_info()` set `header.frame_id = camera_name + "_optical"`, while the static TF
(`:1709`) and the image both use `vehicle_name + "/" + camera_name + "_optical"`:

```
camera_info frame_id : front_center_optical         <- no vehicle prefix
image       frame_id : PX4/front_center_optical
tf_static child      : PX4/front_center_optical
```

**`camera_info` was the lone outlier**, and both Scene and DepthPlanar were affected — so
`image_proc`, `depth_image_proc` and any TF-aware perception node could not resolve the camera
frame.

**Deliberate shape.** `generate_cam_info()` used `camera_name` *only* for this frame_id, so the
two-line fix would have been to pass a pre-prefixed string at the call sites. The patch threads
`vehicle_name` through as an explicit parameter instead — five lines across two files — because
passing `"PX4/front_center"` under an argument named `camera_name` makes the signature a lie for
whoever reads it next. The call sites already had `curr_vehicle_name` in scope (`:165`).

---

## 3. `0003-per-timer-callback-groups.patch`

**Date:** 2026-08-02 · **Files:** `airsim_ros_wrapper.cpp` (5 timer sites),
`airsim_ros_wrapper.h` (`:413`)

**This one fixes a cost that patch `0001` introduced**, and is recorded that way rather than as
a standalone improvement.

`0001` made the *single shared* callback group `MutuallyExclusive`, which is correct but too
coarse: one such group serialises **every** callback in it, so the state timer queued behind
~50 ms image fetches. IMU, GPS, magnetometer and odometry all ride the state timer, so all were
capped at the image rate.

```
requested state timer        333 Hz  (update_airsim_control_every_n_sec = 0.003)
achieved                     ~35 Hz
RPC cost of one state cycle  0.26 ms   ->  a 3854 Hz ceiling
```

So the limit was neither the RPC nor the simulator. The race `0001` fixed was
`drone_state_timer_cb` re-entering **itself**; a **per-timer** `MutuallyExclusive` group still
prevents that while letting different timers run concurrently on the `MultiThreadedExecutor`.

Groups are stored as **members** because rclcpp's node holds only *weak* references to callback
groups — a locally-scoped `shared_ptr` would be freed and the timer silently orphaned.

**Result:** RGB 1.1 → 31.2 Hz, depth 1.1 → 29.6 Hz, LiDAR 1.6 → 17.4 Hz, IMU 35 → 366 Hz
published / 311 Hz distinct.

---

## 4. `0005-worldpartition-streaming-source.patch`

**What it changes.** Adds a `UWorldPartitionStreamingSourceComponent` to `AFlyingPawn`
(`Unreal/Plugins/AirSim/Source/AirSim/{Public,Private}/Vehicles/Multirotor/FlyingPawn.{h,cpp}` since 5.8-v4.0.0, SIM-59) and enables it in
`BeginPlay()`.

**Why.** World Partition activates streaming cells around a registered **streaming source**,
normally the player pawn. AirSim spawns its vehicle without one, so in a World Partition level
**no cell ever loads** — the map opens, `GenerateStreaming` completes, and nothing activates.
There is then no collision geometry anywhere and the vehicle **falls forever**.

This is not the underground-spawn trap and not a spawn-height problem. Measured on Epic's
CitySample (`Small_City_LVL`, UE5.8), resting `z` in **NED, where +z is DOWN**:

| Spawn | Resting `z` | Result |
|---|---|---|
| `0,0,0` | +332 m | fell through |
| `0,0,-150` | +139.5 m | fell through |
| `0,0,-150` + `wp.Runtime.EnableStreaming=0` | +1481 m | fell through |

Releasing higher only buys more fall. The cvar route does not work either — set via
`[SystemSettings]` in `DefaultEngine.ini` it had no effect on cell loading.

**After the patch**, same world, same spawn:

```
resting z   -8.4e-05 / -3.8e-04 / +1.6e-04 m      -- on the ground
EKF origin  ref_alt 123.322 m vs GPS 123.322 m = 0.000 m apart
flight      verify_nav_interface.py -- telemetry / takeoff / waypoint / velocity / gps ALL PASS
              waypoint  commanded (10.0, -0.0)  reached (9.27, -0.69)  error 1.00 m
              velocity  commanded +2.0 m/s      measured +1.89 m/s over 808 samples
              gps       commanded +30 m north   moved +27.0 m, remaining 3.00 m
```

**Verified against the artifact that ran, not the one that was built.** AirSim spawns a
*Blueprint subclass*, so a rebuild that never reached `BP_FlyingPawn` would look identical from
outside. A temporary runtime probe confirmed it did:

```
AIRSIM_WP_PROBE class=BP_FlyingPawn_C comp=yes enabled=1 partition=1
```

The probe was removed before the patch was cut; only the fix remains.

**NECESSARY BUT NOT SUFFICIENT — a startup race remains.** Cell streaming takes seconds
(`GenerateStreaming` measured 7–22 s) while the vehicle falls immediately. If it passes the ground
plane before the cells under it activate, the run is lost exactly as before. Measured on identical
builds, same spawn `0,0,-150`:

| Run | Resting `z` | Result |
|---|---|---|
| 1 | -8.4e-05 m | flew, 5/5 checks |
| 2 | **+1697 m** | fell through |
| 3 | -1.0e-03 m | flew, 4/4 waypoints, worst 0.855 m |

**2 of 3.** Retry on failure, and judge by resting `z`. A real fix must hold the vehicle until
streaming around it completes instead of racing it — that is unsolved.

**Blast radius.** Harmless in non-World-Partition levels (Blocks, CityPark) — the component has
no partition to drive. It is added to the multirotor pawn only; `CarPawn` has the same gap and is
untouched, because nothing in this project drives a car.

**Wired into the build on 2026-08-08** (`SIM-23`). This previously read *"not yet wired into the
build"*: `inject_airsim.py` copies the **built** plugin from Blocks, so the patch only reaches a
user world once Blocks' plugin is rebuilt with it applied — and nothing rebuilt Blocks. It was
verified by hand-patching the injected copy. `scripts/build_blocks.sh` now does it, and running
it confirmed the gap was real: 0005 was **not** present in the Blocks plugin, five days after it
landed. Every world injected from Blocks in that window carried an unpatched plugin.

---

## 4b. `experimental/0007-gate-physics-on-streaming.patch` — parked, NOT applied

Gates AirSim's physics start on World Partition streaming so the vehicle never begins falling
before the terrain under it exists: `PhysicsWorld` built with `start_async_updator = false`, and
`ASimModeWorldBase::Tick` starting the updator once streaming settles or a 300 s deadline expires.
It is the fix `0005` deferred.

**Parked 2026-08-16. The mechanism works; the release condition is ruled out.** The gate holds
physics at `z = -0.000` and the escape releases — both measured. But
`IsStreamingCompleted(Activated, {query source at the vehicle})` returns `TRUE` **0.400 s** in, on
the far-field surrogate, and **never returns `FALSE` again in 600 s** — straight through the
surrogate being replaced by the real city, which is when the vehicle falls 32 m. A dwell
requirement cannot fix a signal that never changes. `SIM-30`'s pause-and-probe remains the
official solution for the falling vehicle.

**It lives under `experimental/` for the same reason `0004` does, and the reason is load-bearing
here.** `vp_list` in `scripts/vendor_patches.sh` globs `patches/cosys-airsim/*.patch` for all
three callers, and `vp_apply_unreal` applies anything that
apply anything whose diff touches `Unreal/`. `0007` matches that filter. Left at the top level it
would be applied by the next world conversion, silently gating physics — which starves PX4's HIL
stream and kills bring-up on "no finite EKF origin" with ~166 `poll timeout` errors. **This was
caught by review after the patch had been sitting at the top level**, where the claim being made
about it ("applied to nothing") was false.

Nine known defects are recorded in `patches/cosys-airsim/experimental/README.md` and must be fixed
before it is ever un-parked — notably that `simPause` issued during the gate window is silently
discarded, and that `continueForTime` busy-waits on a state only the unstarted executor can change,
hanging the game thread so the gate can never release.

Full account: `docs/worklog/2026-08-16-sim32-gating-physics-on-streaming.md`.

## 5. `0006-gpulidar-empty-readback.patch`

**Fixes the renderer crash that had been firing since 2026-08-02** — the one recorded below as
"known upstream instability, uncharacterised". Full account:
[`worklog/2026-08-08-sim23-gpulidar-empty-readback.md`](../worklog/2026-08-08-sim23-gpulidar-empty-readback.md).

`ALidarCamera::ServiceAsyncCapture` discards the `bool` returned by
`FRenderTarget::ReadPixels` (`UnrealClient.h:113`) and sets `async_capture_ready_ = true`
unconditionally. `ReadPixels` returns `false` and leaves its destination **empty** when the
readback does not complete, so a failed capture is advertised to AirSim's physics thread as a
good frame. `ProcessCapturedBuffers` then indexes
`async_buffer_2D_depth_[h_pixel + v_pixel * resolution_]` and the process dies:

```
Array index out of bounds: 42257 into an array of size 0
```

The `h_pixel`/`v_pixel` guard that is already there validates the **coordinates** against
`resolution_`, a setting. Nothing in `LidarCamera.cpp` ever calls `Num()` or `IsValidIndex` on
any of the three async buffers, so the buffer's real length is never checked.

**Not a data race**, though the shape invites that reading — the buffer is filled on the game
thread and read on the physics thread with only two `std::atomic<bool>` between them. A
reallocation under a live reader would report varied nonzero sizes; all eleven distinct reports
say `size 0`.

**Why this stack.** `GPULidarSimpleParams.hpp:62` sets
`async_capture_mode = (simmode_name == kSimModeTypeMultirotor)` **before** the JSON is parsed.
There is no `"AsyncCaptureMode"` key in the parser — it is hardcoded on for every multirotor and
cannot be disabled from `settings.json`, so "turn the async path off" was never available.

**The change.** `async_capture_ready_` takes the AND of every `ReadPixels` result and the
resulting `Num()`; and `ProcessCapturedBuffers` returns early unless each buffer it will index
holds `resolution_²` pixels (depth always, intensity and segmentation behind their `generate_`
flags, matching the three index sites). A frame that could not be read becomes a dropped scan and
a `Warning` naming the size.

**Verified by fault injection**, because waiting on a 1–5-a-day fault is not evidence. One
injected `async_buffer_2D_depth_.Empty()`, built both ways:

| build | response | renderer |
|---|---|---|
| upstream + fault | `Array index out of bounds: 260098 into an array of size 0` | **dead in 20 ms** |
| 0006 + fault | `GPU-LiDAR readback incomplete (depth 0 px, need 262144), dropping frame` | **alive** |

Then a real flight on the shipping artifact: park tour PASS, GPU-LiDAR returning full 8192-point
clouds (512 × 16), no assertions, no new crash reports.

**90-minute soak**, 2026-08-08 — `soak_full_stack.sh` with the new GPU-LiDAR arm and a continuous
flight loop (see the arm-C note under "known upstream instability" below: the original soak only
drove the *image* path, which is why it could not reproduce this):

| | |
|---|---|
| survived | **5405 s** |
| flights | **45/45**, every leg ok, all landed, worst 1.996 m (0 over tolerance) |
| GPU-LiDAR calls | 4,991,456 — 0 errors, 0 short clouds |
| `readback incomplete` / assertions / new crash dirs | **0 / 0 / 0** |

**Absence evidence, and labelled as such.** 90 minutes past the historical ~57-minute failure
point on a stack that produced 1–5 crashes a day is strong evidence the crash is gone; it is not
evidence of the fix catching a spontaneous fault, because none occurred. Note also
`stale: 4,937,495` of 4,991,456 — polling `getGPULidarData` returns the cached cloud, so the arm
added contention but never raised the readback rate above the sensor's own 10 Hz. Realistic load
over time, not accelerated.

**Deliberately not fixed in this patch:** the `FReadSurfaceDataFlags` built for the segmentation
readback is configured with `SetLinearToGamma(false)` and then **never passed to `ReadPixels`**,
so segmentation is read with default flags. A real upstream bug, but correcting it changes
segmentation pixel values — a behaviour change, not this crash.

---

### 0006 on 5.8-v4.0.0 — re-cut for the slice sweep (SIM-59, 2026-12-21)

4.0.0 moved this file to `Source/AirSim/Private/LidarCamera.cpp` and replaced the continuous
sweep with fixed slices whose bookkeeping (`completed_hfov_`, `sensor_sum_rotation_angle_`)
`UpdateAsync` advances when a capture **starts**. It also stopped rendering the segmentation and
intensity captures when they are disabled. It still discards `ReadPixels`' result, so the crash
this patch exists for is still there.

The 3.4.1 shape of the fix — withhold `async_capture_ready_` on a failed readback — is **wrong**
on the slice model: the slice is skipped but `h_cur_atan2_index_` is not, so the next good slice
starts from a stale index and projects the skipped angles through its own image (PR 70 review).
So now a failed readback empties the depth buffer and is still handed over, and the guard at the
top of `ProcessCapturedBuffers` consumes the slice: the index moves to the slice's end and the
partial sweep is abandoned. A revolution with a hole in it is dropped whole, the same outcome the
existing "Pointcloud incorrect size" check reaches for any incomplete sweep. Compiled, not yet
exercised: the GPU-LiDAR is off in `settings.json`, and a failed readback cannot be forced from
outside.

## 6. `0012-pause-timer-race.patch` — lockstep could freeze the simulator for good (SIM-67, 2026-12-22)

**File:** `AirLib/include/common/common_utils/ScheduledExecutor.hpp`, patched in the plugin's staged
copy (`Source/ThirdParty/AirSimAirLib/include/…`), which is the one the plugin compiles.

**Defect.** With `LockStep` on, `sendHILSensor` calls `pauseForTime(1)` on the physics thread and
PX4's reply calls `pause(false)` on the MAVLink thread. Each field they write is atomic; the pair
is not. Two interleavings leave `paused_ = true` with no timer running, and only that timer ever
unpauses, so physics stops, no sensor message goes out and PX4 never replies again:

1. the reply lands between `pauseForTime`'s first and last store;
2. the executor loop reads `pause_period_start_` twice, the reply zeroes it in between, and
   `nanos() - 0` looks expired, so `pause(!isPaused())` *pauses* an executor just resumed.

**Fix.** One mutex, `pause_mutex_`, over every write to the pause state and over the loop's timer
check. Not the existing `mutex_`: the loop holds that while it runs the callback, and the callback
calls `pauseForTime`, so reusing it would deadlock.

The loop's frame countdown (`continueForFrames`) has a similar race and is left as upstream has it:
lockstep does not use it, and neither does this project.

**Guard.** With `LockStep` on, `sim_up.sh` refuses a world whose plugin source lacks `pause_mutex_`.
It reads the source beside the plugin, not the binary, so a patched source that was never compiled
would pass.

**Rebuild scope.** It adds a class member, so everything compiling this header must be rebuilt
together. That is the Unreal plugin alone: `nm` finds no `ScheduledExecutor` symbol in
`libAirLib.a`. Run `build_blocks.sh`, then `convert_world.sh … --force` for each converted world,
because a world's plugin is copied from Blocks.

**Reproduce it** without Unreal or PX4: `scripts/lockstep_race_probe.cpp` drives the real header.
On the simulator: `scripts/bringup_soak.sh`. Results: `docs/worklog/2026-12-22-sim67-pause-timer-race.md`.

Not yet reported upstream.

## 7. `0013-listen-before-accept.patch` — PX4's one heartbeat could be lost (SIM-68, 2026-12-22)

**File:** `AirLib/include/vehicles/multirotor/firmwares/mavlink/MavLinkMultirotorApi.hpp`, patched in
the plugin's staged copy, like `0012`.

**Defect.** AirSim sends no sensor data until it has seen a heartbeat. PX4 sends exactly one on this
link, the moment it connects. `createMavEthernetConnection` calls `acceptTcp()`, which starts the
reader and delivery threads (`MavLinkConnectionImpl::startListening`), and subscribes only after it
returns. A heartbeat delivered in that gap reaches no handler, and both sides then wait for each
other for good. It has nothing to do with lockstep.

**Telling it from SIM-67.** Both end in `no finite EKF origin` and endless `poll timeout`. Here the
*first* sensor read already times out, and AirSim never logs `received first heartbeat` or
`Enabling lockstep mode`. In SIM-67 PX4 starts healthy and stops later.

**Fix.** Subscribe before `acceptTcp()`. It does not clear subscribers, and sensor data still waits
for `connected_`, set at the end of the setup. The UDP branch keeps upstream's order: it has the same
gap, but this project does not use it.

**Left alone:** `publishPackets` can also miss a wake-up, because the reader posts only when
`waiting_for_msg_` is already set. The probe below never caught it in 9,000 connections, and fixing it
means rebuilding `libMavLinkCom.a`.

**Reproduce it** without Unreal or PX4: `scripts/first_heartbeat_probe.cpp`, on the real library.
Upstream's order lost 8 of 1,500 heartbeats; this order lost 0 of 7,500.

Not yet reported upstream.

## Deviations that are NOT source patches

Recorded here because they are just as load-bearing, and are deliberately kept in the launch and
config layers per the least-destructive rule.

### The five uninitialized timer periods — fixed in the launch layer

`airsim_ros_wrapper.cpp` reads all five sensor-timer periods like this:

```cpp
double update_airsim_img_response_every_n_sec;              // UNINITIALIZED
nh_->get_parameter("update_airsim_img_response_every_n_sec", ...);   // returns FALSE
create_wall_timer(std::chrono::duration<double>(that_variable), ...);
```

`get_parameter` returns false for an undeclared parameter and **leaves the value unchanged**,
and `airsim_node` only auto-declares parameters passed as overrides. Pass nothing and the timer
period is **uninitialized stack memory** — observably arbitrary: 1.1 Hz imagery, 1.6 Hz LiDAR,
and a 1328 Hz state timer polling a 333 Hz IMU into 77% duplicate samples.

Affects `control`, `img_response`, `lidar`, `gpulidar`, `echo`.

**No patch: `ros2_ws/src/bringup/launch/perception.launch.py` passes all five**, with
`value_type=float` forced — a bare `LaunchConfiguration` arrives as a *string*, and
`get_parameter(name, double&)` fails a type mismatch exactly as it fails an undeclared name,
leaving the same uninitialized value. The workaround would have looked applied and changed
nothing.

### `publish_clock` and the `/clock` topic — also launch layer

`publish_clock` defaults false (`:52`) **and** is never declared, and when enabled publishes to
`"~/clock"` (`:412`) → `/airsim_node/clock`, not `/clock`. Handled by the same launch file with
an unconditional remap. `use_sim_time:=true` against a bare node freezes every timer at zero,
and presents as a deadlocked controller — the same failure shape the retired Gazebo stack hit
when nothing bridged its clock, with a different root cause.

### Frames are NWU, not ENU

`convert_tf_msg_to_enu()` exists at `:1600` and has **zero call sites**; all four conversions
use `convert_tf_msg_to_ros()`, which negates only y and z. Measured yaw missed ENU by 97.3° and
NWU by 7.3°. **Not patched** — the conversion belongs in this project's single conversion point
(`control/frames.py`, per `conventions.md` §3), not in the vendored tree.

### The IMU is a polled snapshot

`publish_vehicle_state()` fetches `getImuData()` once per state-timer tick and publishes only
the latest sample. Even at a correct timer period this yields ~15% duplicate timestamps and
non-uniform spacing. **Not patched** — it is an upstream design property, and any fix belongs
upstream. It is a live design constraint for `SIM-05` (cuVSLAM wants a dense, evenly-spaced
stream). IMU messages also ship with zero covariances (`// todo covariances` upstream).

---

## Known upstream instability — CHARACTERISED AND FIXED, 2026-08-08

> **Resolved.** This is the GPU-LiDAR empty-readback bug. It is fixed by
> [`0006-gpulidar-empty-readback.patch`](#5-0006-gpulidar-empty-readbackpatch) above. The
> analysis below is kept because the reasoning in it was wrong in an instructive way, and
> because the *second* defect it identifies is real and still unfixed.
>
> **`18823` is the tell.** That index appears in
> `Saved/Crashes/crashinfo-Blocks-pid-1-019FC031…`, whose stack is
> `ALidarCamera::ProcessCapturedBuffers ← UpdateAsync ← UnrealGPULidarSensor::getPointCloud`,
> with **no `RenderRequest` or `CompressImageArray` frame anywhere in the report**. It is one of
> thirteen identical crashes spanning 2026-08-02 → 08-07 — so it was never `n = 1`, and it was
> never 57 minutes; that was one sample of a fault that fired 1–5 times a day.
>
> **How the miss happened, and it is worth remembering.** The investigation below reasoned from
> the *message shape* — "an index bounded by `width*height` into an array of size 0" — to a call
> site that produces exactly that shape. The code analysis is sound and the defect it describes
> is genuine. It was simply not the array that was crashing. Two call sites in the same plugin
> produce the same assertion text, and **the stack in the crash report distinguished them the
> whole time**; it was not read. The soak that refuted the hypothesis could not have reproduced
> the real fault either: it exercised the **image** path, and the crash lives on the **LiDAR**
> path.

The simulator segfaulted after **57 minutes** of continuous running:

```
Assertion failed: (Index >= 0) & (Index < ArrayNum) [Array.h:1339]
Array index out of bounds: 18823 into an array of size 0
```

preceded by one MAVLink `hil` `TcpClientPort socket send failed with error: 32` (EPIPE).

**Recorded at the time as observed once (n = 1)** — superseded above; it was 13 occurrences, and
the "~57 minutes" was a single data point, not a measured period. An earlier version of the
backlog claimed it "gets more likely with more actors" — that had no measurement behind it and
is **withdrawn**; the crash predates any actor work.

### Source-level analysis — 2026-08-03, a candidate mechanism (not yet proven)

This is characterisable from the vendored source, and **upstream half-documents it**:

```cpp
// RenderRequest.cpp, ExecuteTask() — render thread
//below is undocumented method that avoids flushing, but it seems to
//segfault every 2000 or so calls
RHICmdList.ReadSurfaceData(rhi_texture, FIntRect(0,0,size.X,size.Y), results_[i]->bmp, flags);
```

The ordering matters. `setupRenderResource()` writes `result->width`/`height` **before**
`ReadSurfaceData` populates `bmp` — so a read that fails to populate leaves the dimensions set
and the buffer empty. The consumer then checks the wrong thing:

```cpp
// RenderRequest.cpp — game thread, after the wait
if (results[i]->width != 0 && results[i]->height != 0) {   // <- DIMENSIONS only, never bmp.Num()
    ...
    UAirBlueprintLib::CompressImageArray(width, height, results[i]->bmp, ...);
}

// AirBlueprintLib.cpp:1067 — indexes by width*height
for (int32 Index = 0; Index < width * height; Index++)
    uint8 TempRed = MutableSrcData[Index].R;               // <- empty src => exactly our assert
```

That reproduces the observed message shape precisely: an index bounded by `width*height` into an
array of size 0.

**But our ROS 2 wrapper does not take that path**, which is why this is a candidate rather than
a conclusion. `airsim_ros_wrapper.cpp` requests Scene as `ImageRequest(name, type, false, false)`
(`compress = false`) and Depth as `ImageRequest(name, type, true)` (`pixels_as_float = true`).
Both land in `else` branches that **iterate** `bmp` / `bmp_float` rather than indexing it, and
iteration over an empty array is safe. So either the crash came from an **RPC client requesting
`compress = true`** (the AirSim default — `ImageCaptureBase.hpp:41`), or it is a different array
entirely. Unresolved.

**A second, quieter defect in the same block**, independent of the crash: those safe branches do
`image_data_uint8.SetNumUninitialized(width * height * 3)` and then fill only `bmp.Num()` entries.
On an empty buffer that yields a **fully uninitialised image** — garbage pixels, published as if
valid, no error. Silent corruption is worse than a crash, and it is on the path this project
actually flies.

**The EPIPE is plausibly a symptom, not the cause.** The caller blocks in
`while (!wait_signal_->waitFor(5))`, logging `Failed: timeout waiting for screenshot` and looping
forever. A stalled capture therefore stalls the calling thread in 5-second blocks, which is
enough to time out PX4's MAVLink link and produce the EPIPE *before* the crash surfaces.

### Soak result — 2026-08-03: NOT REPRODUCED, and both hypotheses refuted

`scripts/soak_capture.py` (A/B) and `scripts/soak_full_stack.sh` (arm C). GPU 0 only.

| arm | configuration | result |
|---|---|---|
| A | isolated sim, one camera, no PX4, RPC `compress=true` | **6,000 calls / 249 s — survived**, 0 anomalies |
| C | **the full stack** — PX4 + MAVLink + wrapper polling Scene/Depth/GPU-LiDAR, **plus** concurrent RPC `compress=true` | **74,253 calls / 90 min — survived**, 0 anomalies |

**Both candidate mechanisms are refuted as stated:**

- **The count hypothesis is dead.** Upstream's own comment claims the read "seems to segfault
  every 2000 or so calls". Arm C made **74,253** `compress=true` calls without incident — wrong
  by more than an order of magnitude. That comment should not be treated as characterising the
  failure.
- **The time hypothesis is dead.** Arm C ran clean *through* the 57-minute window, under a
  heavier load than the session that crashed, and continued to the 90-minute cap. The
  "~57 minutes" was almost certainly incidental to that one run, not a property of the simulator.

**The silent-corruption path also never fired**: zero empty buffers, zero short buffers, zero
frame-statistic outliers across 80k+ captures over both arms.

**This is "not reproduced", NOT "fixed".** The original is `n = 1` with no stack trace beyond the
assertion line. A clean 90-minute run is weak evidence against a rare event, and nothing here
identifies what actually fired that day. Arm B (`compress=false`) was not run: it exists only to
discriminate *if* an arm crashes, and with nothing crashing it would answer no question.

**What survives regardless of the crash.** The source-level defects found while forming these
hypotheses are real and independent of whether they caused this event:

1. the consumer guard checks `width`/`height` but never `bmp.Num()`, while `CompressImageArray`
   indexes by `width * height`;
2. the iterate-not-index branches `SetNumUninitialized(w*h*3)` and then fill only `bmp.Num()`
   entries, so an empty buffer yields a **fully uninitialised image published as valid** — on the
   path this project actually flies.

Both are worth reporting to Cosys-Lab on their own merits. (2) is the more dangerous: silent
corruption beats a crash for cost-to-diagnose.

**Status: an uncharacterised stability ceiling that has resisted one deliberate attempt to
reproduce it.** If it recurs, capture the full simulator log and the wrapper's state at the time
— the assertion line alone was not enough to work from.

---

## Build-layer notes (not deviations, but required to build at all)

1. The wrapper needs `geographic_msgs`, `mavros_msgs` and `python3-msgpack`, and CMake fails
   at `find_package` without the first two. **`drone-sim/ros2:v1.16.0` now bakes all three in**
   (`docker/ros2.Dockerfile`), so the build script's install step finds nothing to do. It is
   kept anyway, as an idempotent `dpkg -s` check: it used to apt-install them *inside the
   running container*, which meant the dependency lived only in that container's writable
   layer and vanished on every teardown — a network outage between two runs turned a working
   stack into a build failure.
2. The wrapper **must be built in place** — `airsim_ros_pkgs/CMakeLists.txt` reaches
   `../../../cmake/{rpclib_wrapper,AirLib,MavLinkCom}` via `add_subdirectory`.
3. The build **writes into its own source tree** (`external/rpclib/.../version.h`,
   `config.h` via `configure_file`), so it cannot be built from a read-only mount.

All three are handled by `docker/ros2.Dockerfile` (and by
`scripts/build_airsim_wrapper.sh` for patch testing), which also asserts the artifact of
each patch rather than trusting `patch`'s exit code.
