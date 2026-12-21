# Cosys-AirSim 4.0.0 — SIM-59

**2026-12-21.** Upgraded the vendored Cosys-AirSim from 5.8-v3.4.1 (`a552dd6`) to 5.8-v4.0.0
(`70a0fd1f`). Planned, pinned as a candidate, patched and committed before any build; built and
flown in one carbonite turn.

## Why

4.0.0 fixes upstream four things this repo lived with: PX4 lockstep cleared on connect
(upstream issue 129, our SIM-09 "lockstep is dead code" trap); data races in the ROS 2 node; the
GPU-LiDAR rendering segmentation and intensity captures nobody reads (SIM-57's finding — upstream's
own comment calls it "a whole wasted scene render per slice"); the ROS 2 node crashing on an empty
image response.

## Survey, before any code

- The 4.0.0 tag still carries `ros2/`, so one SHA pins both halves.
- The plugin source moved into `Source/AirSim/{Public,Private}`; libraries into `Source/ThirdParty`.
- `/Script/AirSim.AirSimGameMode`, which `inject_airsim.py` writes into a world, still resolves.
- Nothing here uses AirSim's ROS 2 velocity commands, whose sign convention 4.0.0 flips.

| patch | on 4.0.0 |
|---|---|
| 0001, 0003 callback groups | apply unchanged; upstream fixed the race with locks instead, and the two are safe together |
| 0002 camera_info frame id | applies; upstream still omits the vehicle prefix |
| 0005 World Partition streaming source | applies once its paths follow the new layout |
| 0006 GPU-LiDAR empty readback | rewritten: 4.0.0 still discards `ReadPixels`' result |

All five dry-ran clean against a pristine 4.0.0 export, applied the way the build applies them.

## Build

- Deleting the 3.4.1 build outputs also deleted `AirLib/deps`, and `build.sh` then failed: Eigen
  comes from upstream's `setup.sh`, which the quickstart never mentioned. `setup.sh` ran clean.
- `build.sh`: exit 0, 107 s, clang 20.1.8, libraries staged into `Source/ThirdParty`.
- 4.0.0's `build.sh` no longer copies the plugin into Blocks. Upstream's `update_from_git.sh`
  does, but runs `clean.sh` first, which deletes `Blocks/Saved` — the 18 crash reports patch 0006
  cites. Only its copy step was run. Blocks then compiled with 0005 and 0006 applied, 78 s.
- `convert_world.sh` refused `assets/CitySample`: `inject_airsim.py`'s guard, meant to keep
  `vendor/` pristine, refused the whole repo. Narrowed to allow the gitignored `assets/` only,
  with tests. CitySample then converted, plugin `VersionName` 4.0.0.
- `drone-sim/ros2` rebuilt with the new tag and SHA; 0001–0003 applied; `airsim_node` present.

## Flight

- **First bring-up stalled.** AirSim logged "Enabling lockstep mode" — for the first time in this
  project — and PX4 sat on `simulator_mavlink poll timeout` with `/fmu/out` silent. The fix works;
  the stack does not work with it. `LockStep` is now `false`, which is how every earlier flight
  actually ran. Making lockstep work is SIM-60.
- **First gate flight failed, 0/2**, `timeout in state takeoff`, PX4 "High Accelerometer Bias".
  The chase video shows CitySample traffic: a moving car drove into the aircraft at the spawn and
  tipped it. The same seed passed twice on 3.4.1; traffic is not deterministic.
- **Re-flown, same seed: gate 2/2** (186.5 s, split 0.38 m, no accelerometer-bias warnings).
- **Manual sortie 4/4**, clean landing 17 s after LAND.
- **SIM-58 forced failure 8/8.**

The pin moved in `versions.lock`, `.repos` and the `drone-sim/ros2` image together.
