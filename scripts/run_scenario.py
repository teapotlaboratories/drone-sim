#!/usr/bin/env python3
"""Run one seeded scenario against the simulator and emit a structured result.

    ./scripts/run_scenario.py scenarios/square-10m.yaml --seed 3

WHY THIS IS A HOST SCRIPT AND NOT A ROS NODE
--------------------------------------------
It orchestrates the *simulator*, not the flight: it brings the stack up with seed-derived
placement, then runs the controller inside it. In-graph metrics belong in
`ros2_ws/src/evaluation/` later; driving containers does not.

WHAT A SEED MEANS HERE
----------------------
A seed selects a scenario VARIANT. It does NOT reproduce a trajectory. The stack is not
bit-reproducible — measured, not assumed: two back-to-back runs with identical config
gave waypoint errors [0.225, 0.104, 0.154, 0.204] and [0.118, 0.076, 0.158, 0.187]. A run
is therefore evidence about conditions, and only a success RATE over many seeds is
evidence about reliability.

**And right now a seed controls LESS than it used to — say so rather than let a reader
assume otherwise.** The retired Gazebo harness seeded wind and vehicle mass through a
generated world overlay. This simulator has no equivalent yet: environmental diversity
needs Cosys-AirSim's own wind API, which is `SIM-07`. Until that lands, a seed moves the
**spawn pose** and nothing else, so N seeded runs are closer to N repeats. They are still
worth running — flaky failures surface under repetition — but do not describe them as
seeded *conditions*.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import random
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SIM_UP = REPO / "scripts" / "sim_up.sh"

# The ROS 2 container the bring-up script creates. Kept as a module constant because
# run_gate.py reaches for it too, and two spellings of a container name is exactly the
# drift that turns a healthy stack into "No such container" halfway through a gate.
ROS2 = "sim-ros2"

# The GPU-LiDAR drop counter lives in ONE place (scripts/lidar_drops.py) because three callers
# need to agree on what the line says and which container says it -- see that module's header.
_ld_spec = importlib.util.spec_from_file_location(
    "lidar_drops", Path(__file__).resolve().parent / "lidar_drops.py")
ld = importlib.util.module_from_spec(_ld_spec)
_ld_spec.loader.exec_module(ld)
UNREAL, READBACK_DROP = ld.UNREAL, ld.READBACK_DROP

# The split detector and the sentence it produces live in ONE place, scripts/probe_landing.py,
# and are loaded the same way for the same reason: the probe decides what a split IS, this file
# decides what to DO about it. A threshold or a verdict string copied into a second file is how
# the same rule ends up implemented twice and diverging -- the pattern SIM-25 and the collision
# witness both got caught by.                                                        (SIM-27)
_pl_spec = importlib.util.spec_from_file_location(
    "probe_landing", Path(__file__).resolve().parent / "probe_landing.py")
pl = importlib.util.module_from_spec(_pl_spec)
_pl_spec.loader.exec_module(pl)


def sh(cmd: list[str], *, env: dict | None = None, timeout: int = 900,
       capture: bool = True) -> subprocess.CompletedProcess:
    full_env = {**os.environ, **(env or {})}
    return subprocess.run(cmd, env=full_env, timeout=timeout,
                          capture_output=capture, text=True)


def dexec(*args: str) -> list[str]:
    """`docker exec` into the ROS 2 container, argv-style (no shell unless asked for one)."""
    return ["docker", "exec", "-i", ROS2, *args]


RECORD_CHASE = REPO / "scripts" / "record_chase.sh"
APPLY_PARAMS = REPO / "scripts" / "apply_px4_params.py"


# PX4's own projection constant. Matching the autopilot's sphere rather than picking a "better"
# ellipsoid is deliberate: the target frame IS PX4's, so any disagreement in Earth model shows up
# as a position error the aircraft cannot see.
EARTH_RADIUS_M = 6371000.0

# How far a converted GPS waypoint may be from the vehicle before the harness calls it a
# mistake rather than a mission. Generous for anything this scenario format is used for.
GPS_WAYPOINT_MAX_M = float(os.environ.get("GPS_WAYPOINT_MAX_M", 2000.0))


def gps_to_enu(lat: float, lon: float, alt_m: float, ref: dict) -> tuple[float, float, float]:
    """Convert a GPS point to local ENU, using PX4's OWN reference and projection.  (SIM-31)

    THE REFERENCE MUST BE PX4'S EKF ORIGIN, never AirSim's OriginGeopoint. Measured on this
    stack, the two sit 13.8 m apart horizontally; converting against the declared origin would
    put every waypoint ~14 m off, and that error looks exactly like a control failure.

    The maths is PX4's azimuthal equidistant projection (MapProjection::project), reproduced so
    the harness lands on the same local coordinate the autopilot would compute for the same
    latitude and longitude -- not merely a close one.

    ALTITUDE IS RELATIVE TO ref_alt, which is AMSL. `alt_m` is therefore an absolute altitude,
    and the ENU z it produces is height above the EKF origin, which is what the controller's
    waypoints already mean.
    """
    lat_r, lon_r = math.radians(lat), math.radians(lon)
    ref_lat_r, ref_lon_r = math.radians(ref["ref_lat"]), math.radians(ref["ref_lon"])
    sin_lat, cos_lat = math.sin(lat_r), math.cos(lat_r)
    ref_sin_lat, ref_cos_lat = math.sin(ref_lat_r), math.cos(ref_lat_r)
    cos_d_lon = math.cos(lon_r - ref_lon_r)
    arg = max(-1.0, min(1.0, ref_sin_lat * sin_lat + ref_cos_lat * cos_lat * cos_d_lon))
    c = math.acos(arg)
    k = 1.0 if abs(c) < 1e-12 else c / math.sin(c)
    north = k * (ref_cos_lat * sin_lat - ref_sin_lat * cos_lat * cos_d_lon) * EARTH_RADIUS_M
    east = k * cos_lat * math.sin(lon_r - ref_lon_r) * EARTH_RADIUS_M
    # ENU relative to the EKF ORIGIN. The caller must convert to HOME-relative before handing
    # this to the controller -- see gps_to_home_enu.                           (review, PR 54)
    return (east, north, alt_m - ref["ref_alt"])


def gps_to_home_enu(lat: float, lon: float, alt_m: float, ref: dict) -> tuple[float, float, float]:
    """A GPS point as the controller wants it: ENU relative to HOME.             (SIM-31)

    THE TWO FRAMES ARE NOT THE SAME, and conflating them is a bug that hides on a cold start.
    `offboard_control._build_square` returns `(x0 + x, y0 + y, z)` where x0,y0 are the vehicle's
    position when the FCU came alive -- its docstring says so outright: "Both are expressed
    relative to HOME rather than the world origin". So a waypoint handed to the controller is an
    OFFSET, while a GPS coordinate is an ABSOLUTE point that must not be re-offset.

    The first version of this passed origin-relative values straight through. It flew correctly
    only because a cold start puts home at approximately (0, 0); under --no-restart or
    `run_gate --reuse`, where seed N starts wherever seed N-1 landed, the aircraft would have
    flown to home + (E, N) and reported small waypoint errors against the shifted target. The
    provenance would have recorded the un-offset numbers, so nothing would have looked wrong.

    Subtracting home here means the controller adds it back and the vehicle reaches the
    absolute point the scenario named.
    """
    east, north, up = gps_to_enu(lat, lon, alt_m, ref)
    # NED -> ENU for the vehicle's current local position: E = y, N = x.
    home_e, home_n = float(ref["y"]), float(ref["x"])
    return (east - home_e, north - home_n, up)


def read_ekf_ref() -> dict:
    """The EKF origin from the running stack, or raise."""
    sh(["docker", "cp", str(REPO / "scripts" / "check_ekf_origin.py"),
        f"{ROS2}:/tmp/check_ekf_origin.py"], timeout=60)
    r = sh(dexec("bash", "-lc",
                 "cd /ros2_ws && . install/setup.bash && "
                 "python3 /tmp/check_ekf_origin.py --print-ref"), timeout=120)
    # EnvelopeError, not RuntimeError: run_gate scores every other exception as
    # `outcome: failure`, so a transient "EKF reference not available" would report a control
    # failure for a flight that never happened -- the VOID-is-not-FAIL confusion EnvelopeError
    # exists to stop.                                                          (review, PR 54)
    if r.returncode != 0:
        raise EnvelopeError("could not read PX4's EKF origin: " + (r.stderr or r.stdout or ""))
    # A login shell can print its own banner, and an exit-0 with empty stdout is possible; both
    # used to surface as an IndexError or JSONDecodeError traceback instead of this message.
    for line in reversed((r.stdout or "").strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
    raise EnvelopeError("PX4's EKF origin came back unparseable: " + repr((r.stdout or "")[:200]))


class EnvelopeError(RuntimeError):
    """The scenario's flight envelope could not be applied.                      (SIM-31)

    ITS OWN TYPE ON PURPOSE, so a gate can tell a HARNESS fault from a FLIGHT one. run_gate.py
    catches every exception from a run as `outcome: failure` -- correct for a crashed flight,
    wrong here: a misspelled limit key or a stopped sim-px4 would produce N consecutive FAILs
    and a report reading "SR 0%, control failure" for runs where the aircraft never left the
    ground. That is exactly the VOID-is-not-FAIL distinction SIM-10 exists to protect.
    """


class WorldMismatchError(RuntimeError):
    """A reused stack is running a different world than the scenario is written for.  (SIM-36)

    Typed so run_gate can catch it, stop the collision witness and still write its report --
    sys.exit() from inside run_flight leaks the witness and loses every completed seed.
    """


def apply_limits(limits: dict, tag: str) -> dict:
    """Put the scenario's flight envelope into PX4 before anything flies.        (SIM-31)

    FATAL ON FAILURE, unlike the chase recording. A capture that fails costs a video; an
    envelope that fails to apply produces a run whose numbers describe a completely different
    aircraft, reported under a scenario name that claims otherwise. That is worse than no run.

    Returns the parameters actually read back, which the caller records as provenance -- the
    APPLIED values, not the requested ones.
    """
    # CALLED EVEN WHEN EMPTY, so a reused stack is reset rather than inheriting the previous
    # scenario's envelope.                                                     (review, PR 53)
    out = REPO / "out" / f"{tag}-limits.json"
    # CLEARED FIRST, for the same reason the bag and result file are cleared twenty lines below:
    # a stale artifact at a predictable path is read as this run's evidence. (review, PR 53)
    out.unlink(missing_ok=True)
    r = sh([sys.executable, str(APPLY_PARAMS), "--limits", json.dumps(limits),
            "--out", str(out)], timeout=300)
    if r.returncode != 0:
        raise EnvelopeError("flight envelope not applied:\n" + (r.stdout or "") + (r.stderr or ""))
    print((r.stdout or "").rstrip())
    try:
        return json.loads(out.read_text())
    except Exception:
        return {}


def chase_available() -> bool:
    """Is the renderer running with a screen, so its chase camera can be recorded? (SIM-29)

    PROBED, never assumed. `--no-restart` reuses whatever stack is already up, so the flag this
    run was invoked with says nothing about the stack it is flying against.

    THE CHECK THAT MATTERS IS THE FILESYSTEM SOCKET, and it took two attempts to get there.

    `xdpyinfo` succeeding proves only that SOME X server answers on that number: every
    container here shares one network namespace, X binds an ABSTRACT socket scoped to the
    netns, so the answer may come from another container. Probing it alone on a headless stack
    found QGroundControl's Xvfb and recorded its map view as a chase video.

    Adding `pgrep -x Xvfb` did NOT close that. It proves a server exists here; it does not
    prove it is the one answering. With the renderer on :77, `DISPLAY_NUM=99` passes both --
    the local :77 Xvfb satisfies the pgrep, QGC's :99 satisfies the xdpyinfo -- and the bug is
    back, one stale export away.

    X's OTHER socket, /tmp/.X11-unix/X<N>, lives in this container's filesystem and is
    therefore the only container-local evidence available. The original bug report's own
    diagnostic showed it: that directory was EMPTY in the renderer while :99 answered.
    (SIM-29, review PR 50)
    """
    # The display number is resolved HERE and interpolated into the command. `docker exec` does
    # not forward the caller's environment into the container, so a `${DISPLAY_NUM}` left for
    # the container's shell would expand to empty -- probing `DISPLAY=:` and reporting every
    # display-mode stack as headless.
    num = os.environ.get("DISPLAY_NUM", "77").lstrip(":")
    if not num.isdigit():
        print(f"  chase: DISPLAY_NUM={num!r} is not a display number", file=sys.stderr)
        return False
    checks = [
        # container-local: proves the server is OURS, and on THIS number
        f"test -S /tmp/.X11-unix/X{num}",
        # and that it is a live Xvfb serving it, not a socket a dead one left behind
        f"pgrep -x -a Xvfb | grep -qE ' :{num}( |$)'",
        # and that it actually answers
        f"DISPLAY=:{num} xdpyinfo >/dev/null 2>&1",
    ]
    return all(sh(["docker", "exec", UNREAL, "bash", "-lc", c], timeout=30).returncode == 0
               for c in checks)


def chase(*args: str) -> bool:
    """Drive record_chase.sh, NEVER fatally.

    The chase recording is a convenience, not evidence the gate scores on. A capture that fails
    -- a full disk, a renderer that died, an ffmpeg that would not start -- must not fail a
    flight that otherwise flew, so every call here is advisory and says so on stderr.
    """
    # sh() is subprocess.run(..., timeout=900), which RAISES TimeoutExpired -- and a raise from
    # the `finally` below would abort a flight that had already succeeded, skip the
    # recorder.wait()/kill() under it (orphaning the `ros2 bag record` this try/finally exists
    # to reap) and have run_gate.py score the seed as "runner raised". A capture problem must
    # not fail a flight that flew, which is what this function's first line promises.
    #                                                                          (review, PR 50)
    try:
        r = sh([str(RECORD_CHASE), *args], timeout=900)
    except Exception as exc:
        print(f"  chase: {' '.join(args)} raised (non-fatal): {type(exc).__name__}: {exc}",
              file=sys.stderr)
        return False
    if r.returncode != 0:
        tail = (r.stderr or r.stdout or "").strip().splitlines()
        print(f"  chase: {' '.join(args)} failed (non-fatal): {tail[-1] if tail else '?'}",
              file=sys.stderr)
    return r.returncode == 0


# A healthy landing keeps the Unreal actor and the physics integrator within a few centimetres:
# measured 0.07 m over one landing, 0.1122 m across 40. Anything beyond this is the SIM-27
# divergence rather than RPC sampling skew between two calls.
POSE_SPLIT_M = 0.5


def _probe_summary(path_in_container: str) -> tuple[float | None, dict | None]:
    """What the probe's trace says: the largest |phys_z - pose_z|, and the fault if it tripped.

    ONE read for both. They come from the same file and are wanted at the same moment, and a
    second `docker exec cat` of a 90 kB trace to answer the neighbouring question is how two
    numbers from one artifact end up disagreeing. Returns (None, None) when the trace cannot
    be read at all -- which is not the same as "no split", and is reported as such by the
    caller through `probe_written`.
    """
    r = sh(dexec("cat", path_in_container), timeout=60)
    if r.returncode != 0:
        return None, None
    best, fault = None, None
    for line in (r.stdout or "").splitlines():
        if '"fault"' in line and fault is None:
            # AND IT MUST BE THE FAULT WE MEAN. The substring is a cheap prefilter, not the
            # test: a probe error record whose exception text happens to contain the word, or
            # any record type added later, would otherwise be adopted as the fault and VOID the
            # run with "the physics integrator was None m below the Unreal actor". SplitAbort
            # already guards this; the two readers of the same file must agree.     (review)
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if isinstance(rec, dict) and rec.get("fault") == "pose_split":
                fault = rec
            continue
        if '"dz"' not in line:
            continue
        try:
            d = abs(json.loads(line)["dz"])
        except Exception:
            continue
        best = d if best is None else max(best, d)
    return best, fault


def _split_reason(fault: dict) -> str:
    """The one sentence a split produces, built in ONE place.                        (SIM-27)

    It is written into the abort file (so it becomes the controller's failure_reason, the
    MissionResult in the bag and the run's result JSON) and into the gate's void reason. Those
    must be the same sentence: a report that says one thing and a bag that says another about
    the same run is worse than either alone.
    """
    return (f"{fault.get('reason') or pl.LANDING_FAULT_REASON}: the physics integrator was "
            f"{fault.get('dz')} m below the Unreal actor and still descending at "
            f"{fault.get('vz')} m/s, sustained {fault.get('held_seconds')} s, "
            f"{fault.get('t')} s into the flight. The mission is not what failed -- "
            f"AirSim never accepted the surface as ground. SIM-27.")


class SplitAbort(threading.Thread):
    """Tail the probe's trace during the flight and end the run when the poses split. (SIM-27)

    WHY A TAIL AND NOT AN RPC. The probe already holds the only two RPCs that can answer this,
    and `simGetCollisionInfo` next door is read-and-reset -- this repo has already had one tool
    silently eat the collision witness's evidence. So the second reader reads the FILE. `/out`
    is bind-mounted from <repo>/out (sim_up.sh:1076), so that costs a host-side read every
    half second and no traffic to the simulator at all.

    WHY IT DOES NOT KILL ANYTHING. It writes an abort file that offboard_control polls, so the
    controller ends the flight through its own _fail() path and still writes waypoints_reached,
    the per-waypoint errors and a terminal MissionStatus. On the runs this fires for, that
    evidence is the point: all nine recorded splits flew 4/4 waypoints first.
    """

    POLL_S = 0.5

    def __init__(self, trace_on_host: Path, abort_on_host: Path, tag: str):
        super().__init__(daemon=True)
        self.trace, self.abort, self.tag = trace_on_host, abort_on_host, tag
        # NOT `self._stop`: threading.Thread already owns that name (it is the internal method
        # join() calls when the thread ends), and shadowing it with an Event makes join() raise
        # `TypeError: 'Event' object is not callable`. Found by running this against the real
        # CitySample trace, which is the only reason it was not shipped.
        self._done = threading.Event()
        self.fault: dict | None = None

    def stop(self) -> None:
        self._done.set()

    def run(self) -> None:                                     # pragma: no cover - thread body
        pos, buf = 0, b""
        while True:
            try:
                with self.trace.open("rb") as fh:
                    fh.seek(pos)
                    chunk = fh.read()
                pos += len(chunk)
                # BYTES, and a held-back tail. The probe flushes per line, so a read can land
                # mid-line; text mode would also make this offset arithmetic wrong the first
                # time a non-ASCII character appeared in the trace.
                buf += chunk
                parts = buf.split(b"\n")
                buf = parts.pop()
                for raw in parts:
                    if b'"fault"' not in raw:
                        continue
                    try:
                        rec = json.loads(raw)
                    except Exception:
                        continue
                    if rec.get("fault") != "pose_split":
                        continue
                    self._fire(rec)
                    return
            except FileNotFoundError:
                pass          # the probe has not written its first line yet
            except OSError as exc:
                # Non-fatal by design: this thread is a witness, and a run must never fail
                # because the witness could not read a file.
                print(f"  probe: split watcher could not read {self.trace}: {exc}",
                      file=sys.stderr)
            if self._done.wait(self.POLL_S):
                return

    def _fire(self, rec: dict) -> None:
        self.fault = rec
        reason = _split_reason(rec)
        # ATOMIC. The controller polls this path at 10 Hz and reads whatever is there; a
        # partially written file would be read as an abort with no reason, and the run would
        # end with "the runner aborted this flight" instead of the diagnosis it exists to give.
        tmp = self.abort.with_name(self.abort.name + ".tmp")
        try:
            # `**rec` FIRST. The fault record carries its own short `reason` -- the bare fault
            # name -- and spreading it last silently overwrote the diagnostic sentence built
            # above, so the controller failed with four words and no measurement. Caught by
            # replaying the real CitySample trace through this class, not by reading it.
            tmp.write_text(json.dumps({**rec, "reason": reason}, indent=2))
            os.replace(tmp, self.abort)
        except OSError as exc:
            print(f"  probe: SPLIT during {self.tag} but the abort file could not be written "
                  f"({exc}) — the run will fall back to the state timeout", file=sys.stderr)
            return
        print(f"  probe: ACTOR/INTEGRATOR SPLIT during {self.tag} at t={rec.get('t')}s — "
              f"{reason} Ending the flight now.", flush=True)


readback_drops = ld.readback_drops
drops_during = ld.drops_during


# A scenario `name` becomes part of container paths and of an `rm -rf`, so it is
# validated rather than trusted. Today scenarios are repo-local and this is latent; it
# stops being latent as soon as external scenario sets are ingested — external files
# driving a delete. A name like "sq; touch /out/PWNED; echo" or "../../opt/px4/build"
# would otherwise be interpolated straight into a shell command.
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def _validate_waypoints(doc: dict) -> None:
    """Reject a mission that cannot be flown, BEFORE a stack is brought up.       (SIM-31)

    These used to raise from run_flight, which is after restart_stack -- so a typo cost a full
    cold start per seed and then landed in run_gate's `except Exception` as
    `outcome: failure`, producing an "SR 0%, control failure" report for a config error.
    """
    mission = doc.get("mission", {}) or {}
    gps, enu = mission.get("waypoints_gps"), mission.get("waypoints_enu")
    if gps and enu:
        raise ValueError("scenario declares BOTH waypoints_enu and waypoints_gps -- give one; "
                         "there is no defined precedence and guessing would silently fly the "
                         "wrong mission")
    for i, w in enumerate(gps or []):
        if not isinstance(w, dict):
            raise ValueError(f"waypoints_gps[{i}] must be a mapping with lat, lon, alt_m")
        missing = [k for k in ("lat", "lon", "alt_m") if k not in w]
        if missing:
            raise ValueError(f"waypoints_gps[{i}] is missing {', '.join(missing)}")
        if not (-90 <= float(w["lat"]) <= 90) or not (-180 <= float(w["lon"]) <= 180):
            raise ValueError(f"waypoints_gps[{i}] is not a valid coordinate: "
                             f"{w['lat']}, {w['lon']}")


def world_cvar_args(scenario: dict) -> list:
    """`world_cvars:` -> ["NAME=VALUE", ...] for `sim_up.sh --cvar`.              (SIM-62)

    Unreal console variables the WORLD reads at level load -- e.g. CitySample's traffic
    density, which spawns once and is too late to change after bring-up. A scenario states
    them because they are part of the conditions it flies in; sim_up.sh validates the
    characters, this checks the shape. Booleans are refused: YAML `true` would reach Unreal
    as "True", which a float or int console variable does not parse.
    """
    cvars = scenario.get("world_cvars") or {}
    if not isinstance(cvars, dict):
        raise ValueError(f"scenario `world_cvars:` must be a mapping NAME: VALUE, got {type(cvars).__name__}")
    out = []
    for name, value in cvars.items():
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise ValueError(f"world_cvars.{name}: give a number or a plain string, got {value!r}")
        pair = f"{name}={value}"
        # THE SAME RULE AS sim_up.sh, checked HERE TOO, at load.                  (review, PR 71)
        # Left to sim_up.sh alone, a bad value surfaced as a bring-up failure -- in a gate, one
        # VOID seed after another until the consecutive-failure cap -- instead of a config error.
        if not CVAR_RE.fullmatch(pair):
            raise ValueError(f"world_cvars.{name}: {value!r} -- names are letters, digits, '_' and '.', "
                             "values letters, digits, '_', '.', '+', '-' (the value reaches a shell)")
        out.append(pair)
    return out


# Mirrors the [[ =~ ]] test in sim_up.sh; tests/test_world_cvars.py checks the two agree.
CVAR_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*=[A-Za-z0-9_.+-]+")
CVAR_ARG_RE = re.compile(r"-ini:Engine:\[ConsoleVariables\]:([A-Za-z_][A-Za-z0-9_.]*=[A-Za-z0-9_.+-]+)")


def running_world_cvars():
    """The `--cvar`s the ALREADY-RUNNING renderer was started with, as a sorted list of
    "NAME=VALUE", or None when docker cannot answer.                            (review, PR 71)

    Read back from the container's own command, not assumed from the scenario: a reused stack
    was brought up by whoever ran sim_up.sh, which never reads a scenario.
    """
    try:
        r = sh(["docker", "inspect", UNREAL, "--format", "{{json .Config.Cmd}}"], timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return sorted(CVAR_ARG_RE.findall(r.stdout or ""))


def assert_reused_stack_cvars(scenario: dict, *, force: bool = False):
    """A reused stack must carry the scenario's world_cvars -- or the flight runs in a world
    the scenario does not describe (CitySample WITH traffic, the SIM-62 failure). Raises like a
    world mismatch; returns what the stack is running, or None if undeterminable.  (review, PR 71)
    """
    running = running_world_cvars()
    want = sorted(world_cvar_args(scenario))
    if running is None or force or running == want:
        return running
    raise WorldMismatchError(
        "console-variable mismatch on a REUSED stack: this scenario needs\n"
        f"    {', '.join(want) or '(none)'}\n"
        "but the running renderer was started with\n"
        f"    {', '.join(running) or '(none)'}\n\n"
        "They are read at level load, so the stack must be brought up with them: "
        + ("./scripts/sim_up.sh " + " ".join(f"--cvar {c}" for c in want) if want else "./scripts/sim_up.sh")
        + " (plus your other flags), or run without --no-restart / --reuse, or pass --force-world.")


def load_scenario(path: Path) -> dict:
    try:
        import yaml
    except ImportError:
        sys.exit("PyYAML is required on the host: pip install --user pyyaml")
    with open(path) as fh:
        scenario = yaml.safe_load(fh)
    if not isinstance(scenario, dict):
        sys.exit(f"{path}: scenario must be a mapping")
    name = scenario.get("name", "")
    if not SAFE_NAME.match(str(name)):
        sys.exit(f"{path}: scenario name {name!r} must match {SAFE_NAME.pattern} — it is "
                 "used in filesystem paths and shell commands")
    try:
        _validate_waypoints(scenario)
    except ValueError as exc:
        sys.exit(f"{path}: {exc}")
    return scenario


def derive_variant(scenario: dict, seed: int) -> dict:
    """Everything the seed controls, in one place, so it is auditable.

    Uses random.Random(seed) rather than the global RNG: the global one is process-wide
    state that anything else could disturb, which would make "seed 3" mean different
    things in different runs of this script.

    ONLY the spawn pose is returned, because only the spawn pose is applied. An earlier
    version of this function also drew wind and mass; those fed a Gazebo world overlay
    that no longer exists. Returning numbers nothing consumes is worse than returning
    none — the gate printed a wind speed for every run while every run flew in still air.
    """
    rng = random.Random(seed)
    cfg = scenario.get("seeded", {}) or {}
    xy = float(cfg.get("spawn_xy_jitter_m", 0.0))
    yaw = float(cfg.get("spawn_yaw_jitter_rad", 0.0))
    return {
        "spawn_x": round(rng.uniform(-xy, xy), 3),
        "spawn_y": round(rng.uniform(-xy, xy), 3),
        "spawn_yaw": round(rng.uniform(-yaw, yaw), 4),
    }


def stack_is_up() -> bool:
    r = sh(["docker", "inspect", "--format", "{{.State.Running}}", ROS2], timeout=30)
    return r.returncode == 0 and r.stdout.strip() == "true"


def same_world(a: str, b: str) -> bool:
    """Do these two spellings name the same .uproject? Relative paths anchor to REPO.

    Shared so the guard and the provenance cannot disagree about what "the same world" means --
    the class of drift SIM-34 was made of.                                 (review, PR 59)
    """
    if not a or not b:
        return False
    pa = Path(a) if Path(a).is_absolute() else (REPO / a)
    pb = Path(b) if Path(b).is_absolute() else (REPO / b)
    try:
        return pa.resolve() == pb.resolve()
    except OSError:
        return str(pa) == str(pb)


def running_world() -> str:
    """The .uproject the ALREADY-RUNNING renderer was started with, or "" if undeterminable.

    `sim_up.sh` bind-mounts the world's directory at /world in the UE5 container (sim_up.sh:266),
    so the running world is recoverable from the container itself. No /world mount means the
    vendored Blocks environment, which is the script's own default.

    Returns "" rather than guessing when docker cannot answer -- an unknown must not masquerade
    as a match, and must not block a run either.
    """
    # UNREAL, not SIM -- there is no SIM in this module, and the NameError was swallowed by a
    # bare `except Exception`, so this whole guard was dead code that returned "" for every input
    # while its test asserted exactly that.                                (review, PR 59)
    #
    # The except is narrow for the same reason: "docker cannot answer" is an OSError or a
    # subprocess failure. Anything else -- a typo, a bad format string -- is a bug in this
    # function and must surface, not be reported as "no opinion".
    try:
        r = sh(["docker", "inspect", UNREAL,
                "--format", "{{range .Mounts}}{{.Destination}}={{.Source}}\n{{end}}"],
               timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ""
    if r.returncode != 0:
        return ""
    for line in (r.stdout or "").splitlines():
        dest, _, src = line.partition("=")
        if dest.strip() == "/world" and src.strip():
            d = Path(src.strip())
            ups = sorted(d.glob("*.uproject"))
            return str(ups[0]) if len(ups) == 1 else ""
    return str(REPO / "vendor/Cosys-AirSim/Unreal/Environments/Blocks/Blocks.uproject")


def assert_reused_stack_matches(world: str, *, force: bool = False) -> str:
    """SIM-36's other door: --no-restart / --reuse never passes --world, so the pairing check
    never fired and a scenario could be flown in whatever happened to be up.  (review, PR 59)

    Returns the running world when it could be determined, "" otherwise.
    """
    running = running_world()
    if not running or force:
        return running
    if not same_world(running, world):
        # RAISE, do not sys.exit.                                          (review, PR 59)
        # This runs inside run_flight, which run_gate calls AFTER starting the collision witness
        # and outside any SystemExit handler -- so exiting here leaves watch_collisions.py running
        # in the sim container and writes no report, which are the two losses the PR-53 and PR-58
        # comments in run_gate.py exist to prevent. EnvelopeError is the established pattern.
        raise WorldMismatchError(
            f"scenario/world mismatch on a REUSED stack: this scenario is for\n"
            f"    {world}\n"
            f"but the running renderer was brought up with\n"
            f"    {running}\n\n"
            "Waypoints are chosen for a world and are HOME-relative, so this flies without "
            "failing and without meaning anything. Bring the stack up on the scenario's world, "
            "use a scenario written for the running one, or pass --force-world.")
    return running


def resolve_world(scenario: dict, cli_world: str, *, force: bool = False) -> str:
    """The world to fly, from the CLI or the scenario. NO DEFAULT -- one must say.

    The scenario's `world:` field used to be inert: it was declared, and nothing ever read it,
    so `world: default` in square-10m.yaml documented an intention the harness could not honour.
    That matters because the scenario's premise is load-bearing -- square-10m says "an empty
    world, no obstacles by design", and its results mean nothing if it is flown somewhere else.
    A run could silently contradict its own scenario and the report would not mention it.

    There is also no bundled default any more. Falling back to Blocks whenever nobody said
    otherwise is how a gate run ends up describing a world it was never pointed at.
    """
    # ENVIRONMENT EXPANSION, because a world is not part of the repo.               (SIM-36)
    #
    # Blocks is vendored and can be named repo-relative. A user's world cannot: it lives wherever
    # that machine keeps it, and hard-coding an absolute path makes the scenario unusable
    # anywhere else -- and worse under the pairing guard, since an operator whose copy sits
    # elsewhere would have to pass --force-world, staining the run's provenance with a "forced
    # mismatch" for what is actually the correct world.
    #
    # So `world:` may reference environment variables: ${DRONE_SIM_WORLDS}/MyCity/MyCity.uproject.
    # An unset variable expands to nothing and the resulting path simply will not exist, which
    # the "world not found" error below reports with the resolved path -- a readable failure
    # rather than a silent fallback to somewhere else.
    cli = os.path.expandvars((cli_world or "").strip())
    declared = os.path.expandvars(str(scenario.get("world", "") or "").strip())

    # `world: default` first: it is not a world, so comparing it produces a mismatch message
    # whose remedy ("fly the world the scenario declares") is impossible.  (review, PR 59)
    if declared == "default":
        sys.exit("`world: default` is no longer accepted -- it was never resolved to anything "
                 "and read as a fallback that did not exist. Give a real .uproject path, e.g. "
                 "vendor/Cosys-AirSim/Unreal/Environments/Blocks/Blocks.uproject")

    # A DECLARED WORLD AND A --world THAT DISAGREE IS AN ERROR.                     (SIM-36)
    #
    # This used to be `cli or declared` with no comparison, which made the docstring above a
    # statement of intent the code did not keep. MEASURED consequence, 2026-08-17: a 10-seed gate
    # ran square-10m.yaml -- `world: Blocks`, "an empty world, no obstacles by design" -- against
    # CitySample via --world, logged NOTHING, and produced ten failures whose collision counts
    # were partly an artefact of flying an empty-box mission down a city street.
    #
    # It is silent because waypoints are HOME-relative: a 10 m square is geometrically valid
    # anywhere, so nothing fails loudly. The run just stops meaning anything, which is worse than
    # failing -- a failure gets investigated, a meaningless success gets quoted.
    #
    # --force-world stays available because flying one mission in several worlds is a legitimate
    # thing to want; it just has to be said out loud and recorded in the provenance.
    if cli and declared and not force:
        if not same_world(cli, declared):
            sys.exit(
                f"scenario/world mismatch: this scenario declares\n"
                f"    world: {declared}\n"
                f"and --world says\n"
                f"    {cli}\n\n"
                "A scenario's waypoints are chosen FOR its world, and they are HOME-relative, so "
                "flying them somewhere else fails silently rather than loudly -- the mission is "
                "still geometrically valid, it just stops meaning anything.\n\n"
                "Either fly the world the scenario declares, write a scenario for the world you "
                "want (waypoints that suit it: a route that clears the buildings, a landing site "
                "that is not a traffic lane), or pass --force-world if you really mean it -- that "
                "is recorded in the run's provenance.")

    world = cli or declared
    if not world:
        sys.exit("no world: give --world PATH.uproject, or set `world:` in the scenario. "
                 "There is deliberately no default -- a run must state the world it flew.")
    if world == "default":
        sys.exit("`world: default` is no longer accepted -- it was never resolved to anything "
                 "and read as a fallback that did not exist. Give a real .uproject path, e.g. "
                 "vendor/Cosys-AirSim/Unreal/Environments/Blocks/Blocks.uproject")
    # Anchor a RELATIVE path to the repo, not to the caller's cwd. The scenario ships one --
    # `vendor/Cosys-AirSim/.../Blocks.uproject` -- and resolving it against cwd made the gate
    # work only when run from the repo root: from anywhere else it reported "world not found"
    # naming a file that plainly exists. Every other path in these scripts anchors to REPO.
    p = Path(world)
    if not p.is_absolute():
        p = (REPO / p).resolve()
    if not p.is_file():
        # Name the cause when an unexpanded ${VAR} survived: "world not found" pointing at a path
        # with a literal ${DRONE_SIM_WORLDS} in it is a missing export, not a missing world.
        if "${" in world:
            sys.exit(f"world not found: {world}\n"
                     "That path still contains an unexpanded variable, so the environment does "
                     "not define it. Export it (e.g. DRONE_SIM_WORLDS=/path/to/worlds) and "
                     "re-run.")
        sys.exit(f"world not found: {world}"
                 + (f" (resolved to {p})" if str(p) != world else ""))
    return str(p)


def _env_true(name: str) -> bool:
    """One definition of "this environment flag is on".                            (SIM-34)

    The whole point of SIM-34's fix is that the display decision and the recording decision can
    never disagree. That guarantee is only as good as the two tests being identical, and the
    literal was copied to three places -- so the next edit to one copy silently re-creates the
    bug this function exists to prevent. Tested in tests/test_gate_checks.py.
    """
    return os.environ.get(name, "") in ("1", "true", "yes")


def restart_stack(variant: dict, world: str = "", settings: str = "", *,
                  scenario: dict | None = None) -> None:
    """Cold-start the whole simulator at the seed's spawn pose.

    `sim_up.sh` is the ONLY supported bring-up: it waits for the vehicle to settle before
    PX4 connects and then VERIFIES the EKF origin, restarting PX4 if it came up stale. A
    stack assembled any other way flies or does not depending on container start order,
    and the failure looks exactly like a control bug (SIM-09/SIM-10).

    It blocks until the origin is verified and exits non-zero if it cannot be, so there is
    no separate health-wait here — the script IS the barrier.
    """
    # NED, and the script takes yaw in DEGREES while the variant carries radians. Z stays 0:
    # the vehicle is released at the level's own ground height, which is what every scenario
    # in this repo assumes. Converting in one place, next to the units comment, because a
    # silent radians/degrees mix-up yields a vehicle facing the wrong way and a plausible,
    # wrong, waypoint error.
    # SIM-31: the scenario may declare a BASE pose, and the seed jitters around it rather than
    # replacing it. Keeping both means a scenario can start on a rooftop, or tilted, without
    # giving up seeded variation -- and a gate over such a scenario still varies what it varied
    # before. z/pitch/roll are not seeded, so they come through untouched.
    # KEYWORD-ONLY above, and defaulted here. Inserting `scenario` as the second POSITIONAL
    # parameter silently rebound every argument in run_gate.py's two call sites -- `scenario`
    # received the world path, and the gate died on seed 1 with
    # `'str' object has no attribute 'get'`. It was invisible because this PR was verified
    # entirely through run_scenario.py.                                       (review, PR 53)
    sc = scenario or {}
    base = sc.get("spawn", {}) or {}
    if not isinstance(base, dict):
        raise ValueError("scenario `spawn:` must be a mapping (x/y/z/yaw_deg/...), got "
                         f"{type(base).__name__} -- the {{world, seed, spawn, goal}} shape "
                         "quoted at the top of the scenario files is not what this reads")
    parts = [
        round(float(base.get("x", 0.0)) + variant["spawn_x"], 3),
        round(float(base.get("y", 0.0)) + variant["spawn_y"], 3),
        float(base.get("z", 0.0)),
        round(float(base.get("yaw_deg", 0.0)) + math.degrees(variant["spawn_yaw"]), 3),
    ]
    # PITCH AND ROLL ONLY WHEN DECLARED. apply_spawn does vehicles[name].update(vals), so
    # emitting a "harmless" 0.0 would silently reset a settings.json that deliberately declares
    # `"Pitch": 10`. That is the footgun already fixed one level down for --spawn itself, and it
    # reappears here if the string is always six components.                   (review, PR 53)
    if "pitch_deg" in base or "roll_deg" in base:
        parts += [float(base.get("pitch_deg", 0.0)), float(base.get("roll_deg", 0.0))]
    spawn = ",".join(str(v) for v in parts)
    # --spawn=VALUE for the same reason sim_up.sh relays it that way: a negative X is common
    # and a bare "-3.656,..." reads as a flag to anything using argparse downstream.
    cmd = [str(SIM_UP), f"--spawn={spawn}"]
    # CHASE IMPLIES --display, and the coupling lives HERE rather than in each caller.  (SIM-34)
    #
    # `chase_available()` needs a real Xvfb screen, which only `sim_up.sh --display` creates. When
    # that was every caller's job to remember, run_gate.py forgot: 40 gate runs recorded
    # `chase_video: None` while reporting `video_written: True`, so the gate could not produce the
    # one piece of evidence hard stop 5 requires -- and said nothing. Deriving the flag from the
    # same environment variable run_flight reads makes "asked for chase but no display"
    # unrepresentable, instead of a silent per-caller mistake.
    if _env_true("SIM_CHASE_VIDEO"):
        cmd += ["--display"]
    # Where the world sits on Earth. Passed as LAT,LON,ALT because sim_up.sh relays it verbatim
    # to apply_spawn.py, which is the one place that validates it.
    origin = sc.get("origin_geopoint") or {}
    if origin:
        # ALL THREE KEYS REQUIRED, and no default for altitude.                (review, PR 53)
        #
        # AirSim's own default OriginGeopoint is (47.641468, -122.140165, 122) and it overrides
        # only the keys present in the JSON. Substituting 0.0 for a missing altitude would
        # therefore move the world's GPS reference by ~122 m without anyone asking -- shifting
        # ref_alt and every GPS altitude in the run. Missing is an error, not a default.
        missing = [k for k in ("latitude", "longitude", "altitude_m") if k not in origin]
        if missing:
            raise ValueError(f"origin_geopoint is missing {', '.join(missing)} -- give all three "
                             "(latitude, longitude, altitude_m); there is deliberately no default")
        cmd += [f"--origin={origin['latitude']},{origin['longitude']},{origin['altitude_m']}"]
    if world:
        cmd += ["--world", world]
    if settings:
        cmd += ["--settings", settings]
    cmd += [f"--cvar={c}" for c in world_cvar_args(sc)]
    r = sh(cmd, timeout=1200, capture=False)
    if r.returncode != 0:
        raise RuntimeError(f"sim_up.sh failed (exit {r.returncode}) — stack not flyable")


# --------------------------------------------------------------------------------------
# SENSORS A SCENARIO CAN ASK FOR.
#
# `record_topics` was always generic, so a scenario could already name any topic. What it could
# not do is make the topic EXIST: nothing starts `airsim_node`, so listing a depth topic recorded
# an empty one and the run still reported success. That is the failure this block removes -- a
# silently empty bag is worse than an error, because it is indistinguishable from a bag of a world
# with nothing in it.
#
# The names are the project's own, taken from verify_sensors.py rather than invented, so the two
# cannot drift about what "depth" means. Cameras carry camera_info alongside the image: without it
# the frames have no intrinsics and no TF frame, which makes them useless for anything geometric.
SENSOR_TOPICS = {
    "rgb":          ["/airsim_node/{v}/front_center_Scene/image",
                     "/airsim_node/{v}/front_center_Scene/camera_info"],
    "depth":        ["/airsim_node/{v}/front_center_DepthPlanar/image",
                     "/airsim_node/{v}/front_center_DepthPlanar/camera_info"],
    "lidar":        ["/airsim_node/{v}/gpulidar/points/gpulidar"],
    "imu":          ["/airsim_node/{v}/imu/imu"],
    "gps":          ["/airsim_node/{v}/gps/gps"],
    "magnetometer": ["/airsim_node/{v}/magnetometer/magnetometer"],
    "odometry":     ["/airsim_node/{v}/odom_local"],
}


class SensorConfigError(ValueError):
    """The scenario's `sensors:` list is wrong. A CONFIGURATION fault, not a flight result.

    Typed so the gate can abort in a second instead of scoring it. A bare ValueError is caught
    by run_gate's `except Exception` and recorded as "runner raised: ..." with outcome FAILURE,
    so one mistyped sensor name in a 40-seed gate buys 40 stack restarts and a report reading
    "SR 0%" -- a control-failure verdict on a one-character typo.        (review, PR 64)
    """


class PerceptionError(RuntimeError):
    """The perception graph did not come up. INSTRUMENTATION, so the run is VOID, not FAIL.

    Same reasoning as the stale-EKF-origin void: the aircraft's ability to fly is not what
    failed, so scoring it would put a harness fault next to real control failures and drag the
    gate's headline number down with it.                                 (review, PR 64)
    """


def sensor_names(scenario: dict) -> list[str]:
    """The scenario's `sensors:` as a LIST, whatever spelling it used.

    NORMALISED IN ONE PLACE.                                             (review, PR 64)
    The scalar spelling `sensors: depth` is legal YAML and was only unpacked inside
    sensor_topics, so the two other readers iterated the string: run_flight printed
    "sensors: d, e, p, t, h" and the gate report carried sensors_requested as a string for one
    spelling and a list for the other, so len() on it returned 5.
    """
    names = scenario.get("sensors") or []
    return [names] if isinstance(names, str) else list(names)


def sensor_topics(scenario: dict, vehicle: str = "PX4") -> list[str]:
    """Topics for the scenario's `sensors:` list, or [] when it declares none.

    An unknown name is FATAL rather than ignored: a typo like `lidar_points` would otherwise
    record nothing and read as "this world has no LiDAR".
    """
    names = sensor_names(scenario)
    unknown = [n for n in names if n not in SENSOR_TOPICS]
    if unknown:
        raise SensorConfigError(
            f"scenario `sensors:` has unknown name(s): {', '.join(unknown)}. "
            f"Known: {', '.join(sorted(SENSOR_TOPICS))}")
    out = []
    for n in names:
        out += [t.format(v=vehicle) for t in SENSOR_TOPICS[n]]
    return out


def perception_running() -> bool:
    """True when an airsim_node is already publishing in the container."""
    r = sh(["docker", "exec", ROS2, "bash", "-lc",
            "ros2 node list 2>/dev/null | grep -c airsim_node || true"], timeout=30)
    out = (r.stdout or "").strip().splitlines()
    return bool(out) and out[-1].strip().isdigit() and int(out[-1].strip()) > 0


def start_perception(topics: list[str], timeout_s: float = 90.0) -> None:
    """Make the requested sensor topics exist, and WAIT for the ones asked for.

    `sim_up.sh` does not start airsim_node (SIM-37 put the wrapper in the image, not in the
    bring-up), so this is what makes the sensor topics exist. It blocks until EVERY REQUESTED
    topic is advertised, because `ros2 bag record` started before the publishers are up records
    a bag with the topics present and no messages in them -- which looks like a successful
    recording of nothing.

    IDEMPOTENT, because the flow the flight-test rule prescribes reuses one stack.
                                                                         (review, PR 64)
    `sim_up.sh --display` once, then run_scenario.py --no-restart per flight -- and the gate's
    --reuse -- fly N missions against one container. Launching unconditionally gave flight 2 a
    second airsim_node and flight 3 a third, each advertising the same topics, so the bag
    recorded every message once per publisher: the counts multiply, which both destroys them as
    evidence and would hide a sensor that had actually died, since a surviving publisher still
    supplies non-zero counts. It also multiplies the AirSim RPC load against the one renderer
    probe_landing.py and watch_video.py are already talking to.

    WAITING ON THE REQUESTED TOPICS, not on `/airsim_node/*` being non-empty.
    `docker exec -d` returns 0 whenever the CONTAINER exists, so a launch that died on start
    reports success -- and a previous run's still-live node would satisfy a "some topic exists"
    check on its behalf. Naming the topics also catches asking for `lidar` in a world whose
    settings.json declares no GPU-LiDAR, which otherwise only surfaces after the flight.
    """
    if not topics:
        return
    if perception_running():
        print("  sensors: perception graph already running -- reusing it")
    else:
        sh(["docker", "exec", "-d", ROS2, "bash", "-lc",
            "ros2 launch bringup perception.launch.py > /tmp/perception.log 2>&1"], timeout=60)
    want = set(topics)
    deadline = time.time() + timeout_s
    missing = want
    while time.time() < deadline:
        r = sh(["docker", "exec", ROS2, "bash", "-lc",
                "ros2 topic list 2>/dev/null || true"], timeout=30)
        have = {ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip().startswith("/")}
        missing = want - have
        if not missing:
            return
        time.sleep(2.0)
    raise PerceptionError(
        "perception graph never advertised " + ", ".join(sorted(missing)) +
        f" within {timeout_s:.0f}s -- see /tmp/perception.log in the sim-ros2 container. "
        "Refusing to record sensor topics that do not exist.")


def count_sensor_messages(tag: str, topics: list[str]) -> tuple[dict, str]:
    """(counts per topic, error). Exactly one of the two is empty.

    THE BAG IS THE DELIVERABLE, so "we recorded it" has to mean "there are messages in it". A
    topic that was listed, subscribed and never published produces a bag entry with zero
    messages while every other signal still says success -- the same shape as the 9-of-9 "no
    messages" that once read as broken sensors when the graph was simply not running.

    COUNTED INSIDE sim-ros2, not on the host.                                     (SIM-38)
    rosbag2_py is a ROS package and does not exist on the host at all, so the first version of
    this returned {} on every run -- silently, because "cannot read the bag" and "the bag is
    fine" took the same branch. Measured: a run that recorded 78548 IMU and 1948 depth messages
    reported sensor_message_counts: None.

    RETURNS WHY IT FAILED, and the caller VOIDS the run.                  (review, PR 64)
    Returning a bare {} rebuilt the same silent-failure shape one level up -- the very thing
    this function exists to remove. It is reachable now precisely BECAUSE of this feature: bags
    went from ~840 KB to 2.6 GB, and the recorder's 60 s wait-then-kill kills the `docker exec`
    client rather than the in-container writer, so an mcap that has not finalised yet has no
    metadata.yaml, the read raises, and a run whose bag is genuinely broken reported PASS with
    sensor_message_counts: null.

    METADATA, NEVER A FULL WALK.                                          (review, PR 64)
    rosbag2 already stores per-topic counts, so re-reading 2.6 GB off the spinning disk per seed
    bought nothing. The fallback reads the .mcap files DIRECTLY -- verified against a real bag:
    a bag whose metadata.yaml is missing (the unfinalised case this is here for) still counts
    correctly from MCAP's own summary section, while SequentialReader cannot open it at all.
    The direct read also reports a topic with ZERO messages, which a walk cannot -- and that
    topic is the entire point of the check.
    """
    if not topics:
        return {}, ""
    script = (
        "import glob,json,os,rosbag2_py\n"
        "uri=os.environ['COUNT_URI']\n"
        f"want={topics!r}\n"
        "def counts(u):\n"
        "    md=rosbag2_py.Info().read_metadata(u,'mcap')\n"
        "    return {t.topic_metadata.name:t.message_count for t in md.topics_with_message_count}\n"
        "try:\n"
        "    c=counts(uri)\n"
        "except Exception:\n"
        "    c={}\n"
        "    for f in sorted(glob.glob(uri+'/*.mcap')):\n"
        "        for k,v in counts(f).items(): c[k]=c.get(k,0)+v\n"
        "    if not c: raise\n"
        "print(json.dumps({t:c.get(t,0) for t in want}))\n")
    # `bash -lc`, NOT dexec's bare python3.                                        (SIM-38)
    #
    # dexec runs `docker exec` without a login shell, so /etc/profile.d never runs and ROS is not
    # on the path: `import rosbag2_py` fails with ModuleNotFoundError. That is the trap this repo
    # documents in three places and bakes ros-profile.sh into the image to avoid -- and it bit
    # here anyway, silently, because the except swallowed it and returned {}.
    # Both the script AND the bag path go through `docker exec -e`, never string interpolation:
    # a topic name -- or a scenario `name:` carrying an apostrophe -- would otherwise be pasted
    # into a Python literal or a shell word and executed rather than counted.  (review, PR 64)
    try:
        r = sh(["docker", "exec", "-e", f"COUNT_SCRIPT={script}", "-e", f"COUNT_URI=/out/{tag}",
                ROS2, "bash", "-lc", 'python3 -c "$COUNT_SCRIPT"'], timeout=300)
    except Exception as exc:
        return {}, f"could not run the counter in {ROS2}: {exc}"
    if r.returncode != 0:
        tail = " / ".join((r.stderr or "").strip().splitlines()[-2:])
        return {}, f"the counter exited {r.returncode}: {tail or 'no stderr'}"
    for line in reversed((r.stdout or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line), ""
            except ValueError:
                return {}, "the counter printed something that is not JSON"
    return {}, "the counter printed no result"


def sensor_result_fields(scenario: dict, tag: str) -> dict:
    """The sensor evidence for a run's result, or {} when none were requested.

    Attached to ALL THREE of run_flight's return paths: the first version only decorated the
    stdout-fallback branch -- and not the one that actually runs -- so a run that recorded 78548
    IMU messages carried no sensor evidence at all.                       (SIM-38)
    """
    names = sensor_names(scenario)
    topics = sensor_topics(scenario)
    if not topics:
        return {}
    counts, err = count_sensor_messages(tag, topics)
    out = {"sensors_requested": names, "sensor_message_counts": counts or None}
    if err:
        out["sensor_count_error"] = err
    empty = [t for t, n in counts.items() if n == 0]
    if empty:
        out["sensors_empty"] = empty
    return out


def _with_sensor_evidence(res: dict, scenario: dict, tag: str) -> dict:
    """Attach the sensor evidence, and VOID the run when the bag cannot back it up.

    ONE helper because run_flight has THREE return paths -- the host result file, the stdout
    fallback, and "no result produced" -- and decorating only one is how this shipped returning
    sensors_requested: None on a run that had just recorded 78548 IMU messages. `probe_written`
    and `chase_video` are duplicated across the same paths for the same reason; this is that
    pattern's third victim.                                                        (SIM-38)

    VOID, NOT FAIL -- the same call the stale-EKF-origin check makes.     (review, PR 64)
    A perception graph that published nothing, or a bag that cannot be read, is an
    INSTRUMENTATION failure: the aircraft's ability to fly is not what broke, so scoring it as a
    control failure would put it next to real ones and drag the gate's success rate down with
    it. Void is not the softer verdict here -- any void BLOCKS the criterion outright, where a
    failure only lowers a percentage. It is exactly what "we should always be able to get this
    if enabled" asks for.

    AND IT NEVER OVERWRITES AN EXISTING failure_reason.                   (review, PR 64)
    The reason is what the gate report prints for the seed, verbatim. Clobbering it on a run
    that had already failed for a real reason -- CitySample's non-terminating landing, say --
    would replace the diagnosis with a note about the bag in the only report anyone reads.
    """
    sf = sensor_result_fields(scenario, tag)
    if not sf:
        return res
    res.update(sf)
    why = ""
    if sf.get("sensors_empty"):
        why = ("recorded no messages on " + ", ".join(sf["sensors_empty"]) +
               " -- requested, and the bag is empty for them")
    elif sf.get("sensor_count_error"):
        why = ("could not count the requested sensors in the bag -- " +
               sf["sensor_count_error"] + ". The bag is the deliverable, so unverified is not "
               "the same as fine")
    if why:
        if res.get("outcome") == "success":
            res["sensor_void_reason"] = why
            res["outcome"] = "void"
            res["failure_reason"] = why + ". This run is VOID, not a failure."
        else:
            # A run that ALREADY failed stays failed. Voiding it here would launder a real
            # control failure into a void, and voids are EXCLUDED from the success rate -- so a
            # flight that crashed and also lost its sensor graph would vanish from the number
            # entirely. The evidence fields are still attached; only the verdict is left alone.
            #                                                              (review, PR 64)
            # RECORDED, not just printed.                                        (review)
            #
            # This branch is where a split-voided run lands -- _with_split_fault sets
            # outcome="void" before this runs, so the `sensors_empty` list reaches the gate
            # report with NO reason anywhere in the JSON, and the only explanation exists on
            # a stderr line nobody keeps. Same argument as the sensor evidence itself: an
            # observation that never reaches the artifact did not happen.
            res["sensor_evidence_note"] = why
            print(f"  sensors: {why} (run had already failed; verdict unchanged)",
                  file=sys.stderr)
    return res


def _with_split_fault(res: dict, fault: dict | None) -> dict:
    """VOID a run whose actor and integrator split, and name the fault.            (SIM-27)

    VOID, NOT FAIL -- the same call the stale-EKF-origin check and the sensor check make, and
    the owner's decision on 2026-08-28. The aircraft flew the mission: all nine splits recorded
    in out/ reached 4/4 waypoints and then failed on the landing. What broke is the simulator's
    ground-lock decision, so scoring it as a control failure stands a harness fault next to real
    ones -- and tells someone flying their own world that their drone cannot fly. Void is the
    stricter verdict, not the softer one: it is excluded from the success rate AND blocks the
    criterion outright.

    IT DOES OVERWRITE failure_reason, unlike the sensor check. The difference is causality:
    this run ended BECAUSE of the split -- the abort file the watcher wrote is what the
    controller read -- so the reason it carries is already this sentence. Any earlier reason is
    kept as `controller_failure_reason` rather than dropped, for the case where the controller
    had reached a terminal state on its own before the abort was seen.

    A SUCCESSFUL run is voided too. A landing that terminated while the two poses disagreed by
    more than a metre is not a pass with a footnote: every camera frame in that bag shows a
    world the vehicle's own state was not in, which is precisely the property that makes the
    bag worthless as perception evidence.
    """
    if not fault:
        return res
    reason = _split_reason(fault)
    prior = (res.get("failure_reason") or "").strip()
    if prior and prior != reason:
        res["controller_failure_reason"] = prior
    res["pose_split_fault"] = fault
    res["split_void_reason"] = reason
    res["outcome"] = "void"
    res["failure_reason"] = reason
    return res


def run_flight(scenario: dict, seed: int, world: str = "", stack_restarted: bool = True,
               *, force_world: bool = False) -> dict:
    """Fly one seeded mission and return its result.

    ARTIFACTS ALWAYS GO TO <repo>/out, and that is not configurable. `sim_up.sh` bind-mounts
    that directory to /out inside the containers, so the bag and the result file are written
    by the container to a path the host cannot choose per run. This function used to accept an
    `outdir` argument and ignore it entirely -- a parameter that promised something the body
    never honoured. Removed rather than wired through: see run_gate.py --outdir, which
    controls the report and says so.
    """
    # SIM-36's OTHER DOOR. --no-restart / --reuse never passes --world, so resolve_world's
    # pairing check never fires and the scenario is flown in whatever happens to be up -- the
    # flow the flight-test rule itself prescribes. Checked here instead, against the world the
    # running renderer was actually started with.                          (review, PR 59)
    # THE FACT, not the flag -- and the same rule the gate applies, so two artifacts from one
    # run cannot disagree about whether the world was overridden.         (review, PR 59)
    _declared = str(scenario.get("world") or "").strip()
    _world_forced = bool(force_world and world and _declared
                         and not same_world(world, _declared))
    _reused_world = "" if stack_restarted else assert_reused_stack_matches(world, force=force_world)
    # What the renderer ACTUALLY runs with, restarted or reused: read back from the container.
    # Falls back to the scenario's own list only when docker cannot answer after a restart.
    _cvars_running = (running_world_cvars() if stack_restarted
                      else assert_reused_stack_cvars(scenario, force=force_world))
    if _cvars_running is None and stack_restarted:
        _cvars_running = sorted(world_cvar_args(scenario))

    mission = scenario.get("mission", {})
    tol = scenario.get("tolerances", {})
    limits = scenario.get("limits", {}) or {}
    # GPS WAYPOINTS ARE CONVERTED HERE, ONCE, BEFORE THE FLIGHT.                  (SIM-31)
    #
    # PX4 has no global setpoint message -- GotoSetpoint is local NED and VehicleGlobalPosition
    # is an estimate OUTPUT, not a command -- so a lat/lon has to become a local coordinate
    # somewhere. Doing it here rather than in offboard_control keeps the flight code unchanged
    # and puts the conversion next to the provenance that records it.
    #
    # THE CONVERSION IS PINNED AT ONE MOMENT. If PX4 re-initialises its EKF origin mid-flight
    # the converted waypoints go stale, because they were computed against the old reference.
    # That is acceptable for a single sortie and would not be for a long one; it is written down
    # rather than guarded, because a guard nobody has seen fire is not evidence either.
    gps_wps = mission.get("waypoints_gps") or []
    ekf_ref = None
    if gps_wps:
        ekf_ref = read_ekf_ref()
        enu_from_gps = [gps_to_home_enu(float(w["lat"]), float(w["lon"]), float(w["alt_m"]),
                                        ekf_ref)
                        for w in gps_wps]
        # A CEILING ON HOW FAR A CONVERTED WAYPOINT MAY BE.                     (review, PR 54)
        #
        # A scenario's coordinates are absolute, so on a stack whose origin differs from the one
        # they were written against they describe somewhere else entirely -- measured, this
        # scenario against AirSim's stock origin converts to N -1137417 m. Without a bound that
        # streams straight into the controller as a setpoint. The sim would merely fly away; the
        # same harness is meant to reach a real aircraft by swapping the transport.
        far = [(w, e) for w, e in zip(gps_wps, enu_from_gps)
               if math.hypot(e[0], e[1]) > GPS_WAYPOINT_MAX_M]
        if far:
            w, e = far[0]
            raise EnvelopeError(
                f"GPS waypoint {w['lat']:.7f}, {w['lon']:.7f} converts to E {e[0]:.0f} / "
                f"N {e[1]:.0f} m from the vehicle, beyond the {GPS_WAYPOINT_MAX_M:g} m limit.\n"
                f"The EKF origin here is {ekf_ref['ref_lat']:.7f}, {ekf_ref['ref_lon']:.7f} -- "
                "these coordinates were almost certainly written against a different one.")
        print(f"  GPS waypoints converted against the EKF origin "
              f"({ekf_ref['ref_lat']:.7f}, {ekf_ref['ref_lon']:.7f}, {ekf_ref['ref_alt']:.2f} m)")
        for w, e in zip(gps_wps, enu_from_gps):
            print(f"    {w['lat']:.7f}, {w['lon']:.7f}, {w['alt_m']:g} m  ->  "
                  f"E {e[0]:+.2f}  N {e[1]:+.2f}  U {e[2]:+.2f}")
    else:
        enu_from_gps = []

    flat: list[float] = []
    for wp in (enu_from_gps or mission.get("waypoints_enu", [])):
        flat.extend(float(v) for v in wp)

    tag = f"{scenario.get('name', 'scenario')}-seed{seed}"
    result_in_container = f"/out/{tag}.json"
    abort_in_container = f"/out/{tag}-abort.json"

    args = [
        "-p", f"takeoff_altitude:={mission.get('takeoff_altitude_m', 10.0)}",
        "-p", f"accept_radius:={tol.get('accept_radius_m', 1.0)}",
        "-p", f"hold_seconds:={tol.get('hold_seconds', 2.0)}",
        "-p", f"state_timeout_s:={tol.get('state_timeout_s', 60.0)}",
        "-p", f"result_path:={result_in_container}",
        # THE STOP BUTTON the split watcher presses.                                 (SIM-27)
        # Cleared up-front like every other artifact below: a leftover from a previous run
        # would abort this one before it left the ground, citing yesterday's split.
        "-p", f"abort_file:={abort_in_container}",
    ]
    if flat:
        args += ["-p", "waypoints_enu:=[" + ",".join(str(v) for v in flat) + "]"]

    # MCAP alongside the result: named by scenario AND seed, so an artifact can always be
    # traced back to the run that produced it, and recording the topic set the SCENARIO
    # declares rather than a list baked into the harness.
    topics = scenario.get("record_topics") or [
        "/fmu/out/vehicle_local_position", "/fmu/out/vehicle_status_v1",
        "/mission/status", "/mission/result",
    ]
    # SENSORS THE SCENARIO ASKED FOR, and the graph that makes them exist.
    #
    # Appended rather than replacing record_topics: a scenario wanting depth still wants the
    # telemetry that says where the aircraft was when the frame was taken. A frame with no pose
    # is not evidence of anything.
    #
    # The launch happens BEFORE `ros2 bag record` starts, and blocks until topics appear --
    # recording first would produce a bag with the topics present and no messages, which reads as
    # a successful capture of an empty world rather than as a mistake.
    _sensors = sensor_names(scenario)
    _sensor_topics = sensor_topics(scenario)
    if _sensor_topics:
        print(f"  sensors: {', '.join(_sensors)} -> {len(_sensor_topics)} topic(s)")
        start_perception(_sensor_topics)
        topics = list(dict.fromkeys(topics + _sensor_topics))
    bad = [t for t in topics if not t.startswith("/") or " " in t]
    if bad:
        raise ValueError(f"record_topics contains invalid topic names: {bad}")
    bag = f"/out/{tag}"
    # Clear BOTH the bag and the result file before the run.
    #
    # Without clearing the result, a flight that never starts is scored from whatever
    # `/out/<tag>.json` a previous run left behind — observed exactly that: a run whose
    # controller died at import reported `success 4/4` from a file written twenty minutes
    # earlier. The gate calls this for every seed, so that is a mechanism for laundering a
    # failure into a pass. `rm` as argv, with no shell involved at all.
    sh(dexec("rm", "-rf", bag, result_in_container), timeout=60)

    # Baseline the renderer's drop counter BEFORE anything flies, so what is reported is this
    # flight's drops and not the container's lifetime total. See readback_drops().
    # BEFORE the recorders start and well before anything arms. A refusal here should cost a
    # bring-up, not a flight that has to be thrown away afterwards.
    applied_limits = apply_limits(limits, tag)

    # PROVENANCE: what this run actually flew in, not what the scenario hoped for. Without it a
    # result file cannot say which world it used, where on Earth that world was, or where the
    # vehicle started -- and SIM-31's own "done means" asks for all three. The world is passed
    # in rather than re-read, because with --no-restart the scenario's `world:` is resolved and
    # then never applied.                                                      (review, PR 53)
    # ONLY WHAT WAS ACTUALLY APPLIED. Under --no-restart the stack is reused and restart_stack
    # never runs, so the scenario's world, origin and spawn reached nothing. Recording them
    # anyway would put a claim in the result JSON that `spawn_pose_applied: false`, three lines
    # away, contradicts.                                                       (review, PR 53)
    provenance = {
        "provenance_applied": stack_restarted,
        # Both halves, so a result can be re-derived: what was asked for in GPS, what it became
        # locally, and the reference that connected them.
        "waypoints_gps": gps_wps or None,
        "ekf_ref": ekf_ref,
        "waypoints_enu_flown": [list(e) for e in enu_from_gps] or None,
        # THE PAIR ACTUALLY USED, not just a flag.                      (review, PR 59)
        # Under --no-restart this used to be null, so a reused-stack run recorded no world at
        # all -- and a forced run was byte-indistinguishable from a properly paired one while
        # --force-world's help promised the override was captured.
        "world": (world or None) if stack_restarted else (_reused_world or None),
        "world_declared": str(scenario.get("world") or "") or None,
        "world_forced": bool(_world_forced),
        "origin_geopoint": (scenario.get("origin_geopoint") or None) if stack_restarted else None,
        "spawn_declared": (scenario.get("spawn") or None) if stack_restarted else None,
        # What the renderer was STARTED with, read back from its container -- also on a reused
        # stack, so `run_gate --reuse` records the cvars its single bring-up applied.
        # None only when docker could not answer.                      (review, PR 71)
        "world_cvars": ({c.split("=", 1)[0]: c.split("=", 1)[1] for c in _cvars_running}
                        if _cvars_running is not None else None),
    }

    drops_before = readback_drops()

    # VIDEO, on by default. Started before the flight and stopped after, so the recording
    # brackets it rather than clipping the takeoff -- the same reason the bag does.
    #
    # It records over the AirSim RPC, not from ROS 2 topics, because `airsim_node` is not
    # running during a gate run: sim_up.sh does not start it. Subscribing to camera topics
    # would have recorded nothing at all, silently.
    video_in_container = f"/out/{tag}.mp4"
    if not _env_true("SIM_NO_VIDEO"):
        sh(dexec("rm", "-f", video_in_container), timeout=60)
        for f in ("watch_video.py", "airsim_rpc_client.py"):
            sh(["docker", "cp", str(REPO / "scripts" / f), f"{ROS2}:/tmp/{f}"], timeout=60)
        sh(["docker", "exec", "-d", ROS2, "bash", "-lc",
            f"cd /tmp && python3 /tmp/watch_video.py --out {video_in_container} "
            f"> /tmp/watch_video.log 2>&1"], timeout=60)
    # CHASE VIDEO, opt-in.                                                          (SIM-29)
    #
    # A SECOND video, and deliberately not a replacement: `watch_video.py` above records what
    # the drone SEES (a vehicle-mounted camera over the AirSim RPC), while this records what the
    # drone DOES -- the chase view, the only one the aircraft itself appears in. They answer
    # different questions, so both are kept.
    #
    # OPT-IN, unlike the RPC video, for two measured reasons: it needs the stack brought up with
    # `sim_up.sh --display`, and at ~63 MB per run a 40-seed gate adds ~2.5 GB on top of the
    # ~2.0 GB of per-seed video out/ already holds.
    chase_on = _env_true("SIM_CHASE_VIDEO") and chase_available()
    if _env_true("SIM_CHASE_VIDEO") and not chase_on:
        print("  chase: SIM_CHASE_VIDEO is set but the renderer has no display — "
              "bring the stack up with ./scripts/sim_up.sh --display", file=sys.stderr)
    chase_mp4 = REPO / "out" / f"{tag}-chase.mp4"
    # CLEAR IT FIRST, like every other artifact.                          (review, PR 58)
    #
    # The name is deterministic per scenario+seed, and record_chase.sh has two deliberate paths
    # that leave the destination untouched -- "ffmpeg did not exit after SIGINT" and "the stack
    # was probably restarted mid-recording". `chase_on` is not cleared by those, so a failed
    # capture would report the PREVIOUS run's file as this run's evidence: re-run the same gate
    # tomorrow and seed 1 cites yesterday's flight. Every other artifact here is already deleted
    # up-front for exactly this reason (bag, result, video, probe), with a comment recalling a run
    # that reported "success 4/4" from a file written twenty minutes earlier. This was nearly
    # unreachable while chase was opt-in; making the gate its default producer makes re-running
    # the same gate the routine case.
    # ONLY WHEN WE ARE ABOUT TO REWRITE IT.                              (review, PR 58, 2nd pass)
    #
    # The first version of this clear was unconditional, which is strictly worse than the bug it
    # fixed: with chase DISABLED it deletes the previous run's evidence and writes nothing back.
    # And this branch added --no-chase to run_local_ci.sh, so `./scripts/run_local_ci.sh --gate`
    # would have deleted square-10m-seed1..10-chase.mp4 -- including the two files this branch
    # cites as its own verification -- from out/, which is the symlink to the 7 TB archive.
    # Unrecoverable. Every other up-front delete here is already inside the branch that rewrites
    # it (the vehicle video's rm -f sits inside `if not _env_true("SIM_NO_VIDEO")`).
    #
    # The stale-file cases this guards against all have chase_on true, so nothing is lost: when
    # chase_on is false, chase_video is reported None regardless of what sits on disk.
    if chase_on and (REPO / "out" / ".chase-recording").exists():
        # Stale state from a previous run that died between start and stop would refuse this
        # one. `stop` is the documented way to clear it and is safe when nothing is recording.
        # --no-compress HERE for the same reason --no-distinct is here.  (review, PR 62)
        #
        # Compression is ~43 s per capture (measured), i.e. ~29 minutes across a 40-seed
        # gate -- four times the cost of the mpdecimate pass this repo already disables
        # here as "post-processing for a per-seed number nobody reads". A gate wants the
        # evidence to EXIST; whoever sits down to watch one can compress it then, and
        # record_chase.sh compresses by default for exactly that case.
        chase("stop", "--no-distinct", "--no-compress")
    # UNLINK AFTER the stale-state stop, not before.          (review, PR 58, 3rd pass)
    #
    # `chase("stop")` PUBLISHES a leftover .partial to this exact path (record_chase.sh does
    # `mv -f "$T" "$F"`), so clearing first and stopping second puts the old file straight back --
    # and if this run's own stop then takes the "ffmpeg did not exit after SIGINT" path, which
    # leaves the destination untouched and does not clear chase_on, yesterday's flight is reported
    # as this run's chase_video. Order matters, and the order is: settle the past, then clear.
    if chase_on:
        chase_mp4.unlink(missing_ok=True)

    # LANDING PROBE, always on.                                                    (SIM-27)
    #
    # The 10-seed gate found a landing that never terminates, and the investigation established
    # something worse than the original guess: AirSim synthesises EVERY sensor PX4 receives --
    # IMU, GPS, barometer, magnetometer, distance, LiDAR -- from one physics integrator state.
    # Verified for the rangefinder specifically: UnrealDistanceSensor::getRayLength traces from
    # `pose.position`, the physics pose, using the actor only to obtain the World. So if that
    # state is wrong, NOTHING downstream can contradict it, and no sensor you could add would.
    #
    # Exactly two things read the Unreal ACTOR instead: the cameras, and simGetVehiclePose
    # (-> PawnSimApi::getUUPosition -> GetActorLocation). That makes the actor-vs-integrator
    # comparison the only cheap independent witness in the stack, which is why it is recorded
    # for every run rather than bolted on after the next failure.
    #
    # ~15 RPC calls/s against a soak that sustained 924/s without incident.
    probe_in_container = f"/out/{tag}-landing.jsonl"
    # The host side of the same two files. `sim_up.sh` bind-mounts <repo>/out to /out
    # (sim_up.sh:1076), which is what lets the watcher tail the trace and drop the abort file
    # without a single extra call into the simulator.
    probe_on_host = REPO / "out" / f"{tag}-landing.jsonl"
    abort_on_host = REPO / "out" / f"{tag}-abort.json"
    sh(dexec("rm", "-f", probe_in_container, abort_in_container), timeout=60)
    for f in ("probe_landing.py", "airsim_rpc_client.py"):
        sh(["docker", "cp", str(REPO / "scripts" / f), f"{ROS2}:/tmp/{f}"], timeout=60)
    sh(["docker", "exec", "-d", ROS2, "bash", "-lc",
        f"cd /tmp && python3 /tmp/probe_landing.py --out {probe_in_container} "
        f"> /tmp/probe_landing.log 2>&1"], timeout=60)

    host_result_path = REPO / "out" / f"{tag}.json"
    host_result_path.unlink(missing_ok=True)

    # The recorder needs the ROS environment, so it needs a shell — but the tag and the
    # topic list go in through -e and are referenced as variables. The shell then expands
    # VALUES; it never parses scenario text as code.
    recorder = subprocess.Popen(
        ["docker", "exec", "-i", "-e", f"TAG={tag}", "-e", f"TOPICS={' '.join(topics)}",
         ROS2, "bash", "-lc",
         '. /opt/ros/jazzy/setup.bash && . /ros2_ws/install/setup.bash && cd /out && '
         'ros2 bag record -s mcap -o "$TAG" $TOPICS'],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(5)

    # try/finally so a controller timeout cannot leak the recorder into the NEXT run.
    # Without it, `sh()` raising TimeoutExpired skipped the pkill entirely and left an
    # orphaned `ros2 bag record` running — precisely when clean evidence matters most.
    # STARTED HERE, immediately before the try, and NOT next to the other recorders further up.
    # Between that point and this one sit five `sh()` calls and a Popen, any of which can raise
    # TimeoutExpired on a wedged docker daemon -- and a raise there would escape run_flight with
    # a 60 fps 1080p grab still running for up to MAX_SECONDS. run_gate.py catches that and
    # moves to the next seed, so the orphan would record the NEXT seed's flight into the
    # previous seed's file. Zero gap between start and the finally that stops it.
    #                                                                          (review, PR 50)
    if chase_on:
        chase_on = chase("start", "--out", str(chase_mp4))

    # WATCH THE SPLIT WHILE IT IS STILL HAPPENING.                                   (SIM-27)
    #
    # The probe has recorded `dz` for every run since 2026-08-12, and until now nothing read it
    # until the run was over -- so a run whose actor froze at the surface at t=85 s went on
    # descending in the integrator for another two and a half minutes and then reported
    # `timeout in state land`, a control failure, with 4/4 waypoints flown. Measured over the
    # nine such traces in out/: this ends them 37-153 s earlier, and names them.
    split_watch = SplitAbort(probe_on_host, abort_on_host, tag)
    split_watch.start()

    try:
        cmd = dexec("bash", "-lc",
                    "cd /ros2_ws && . install/setup.bash && "
                    "ros2 run control offboard_control --ros-args " + " ".join(args))
        # DERIVED FROM THE SCENARIO, not a fixed 600.                        (review, PR 53)
        #
        # `state_timeout_s` became a scenario-tunable number the moment envelopes did -- a
        # slower aircraft needs a larger budget. A fixed cap means a scenario author raising it
        # can cross the harness timeout, and when THAT fires first the controller never writes
        # its result file: the diagnosable `timeout in state land` (the known SIM-27 mode) is
        # replaced by `runner raised: Command ... timed out`. Four states plus slack, floored at
        # the old value so nothing gets shorter.
        # SEVEN states, not four: offboard_control runs WAIT_FOR_FCU, STREAM_SETPOINTS,
        # REQUEST_OFFBOARD, ARM, TAKEOFF, WAYPOINTS and LAND, each with its own budget. Sizing
        # the cap for four reinstates the masking this line exists to prevent -- the harness
        # timeout fires first, the controller never writes its result file, and a diagnosable
        # `timeout in state land` becomes `runner raised: Command ... timed out`.
        #                                                                      (review, PR 53)
        ctl_timeout = max(600, int(float(tol.get("state_timeout_s", 60.0)) * 7 + 120))
        proc = sh(cmd, timeout=ctl_timeout)
    finally:
        sh(dexec("bash", "-lc", "pkill -INT -f '[r]os2 bag record' || true"), timeout=60)
        # The probe stops HERE, not after the happy path. `sh(cmd, timeout=600)` raising
        # TimeoutExpired is precisely the never-terminating-landing case this probe exists to
        # catch, and stopping it outside the finally would leave it polling for its full 1200 s
        # -- overlapping the next seed's flight, and its own probe, under --reuse.
        sh(dexec("bash", "-lc", "pkill -INT -f probe_landing.py || true"), timeout=60)
        # Stopped in the SAME finally as the probe it reads: a thread still tailing the trace
        # would write the next seed's abort file from this seed's split under --reuse.
        split_watch.stop()
        # Stopped HERE for the same reason the probe is: a controller timeout must not leave a
        # 60 fps screen grab running into the next seed's flight. --no-distinct because the
        # mpdecimate pass decodes the whole file (~10 s), which across a 40-seed gate is ~7
        # minutes spent on a per-seed number nobody reads.
        if chase_on:
            chase("stop", "--no-distinct", "--no-compress")
        try:
            recorder.wait(timeout=60)
        except subprocess.TimeoutExpired:
            recorder.kill()
    time.sleep(2)

    # Stop the recorder before reading the result, so the file is finalised whichever way the
    # flight ended. SIGINT rather than SIGKILL: the writer must release the mp4 or the file is
    # unplayable, and a video that cannot be opened is worse than no video -- it looks like
    # evidence.
    sh(dexec("bash", "-lc", "pkill -INT -f watch_video.py || true"), timeout=60)
    time.sleep(1.5)

    # HAND THE ARTIFACTS BACK TO THE OPERATOR. sim-ros2 runs as root, so everything written
    # through the /out bind mount -- the bag directory, its metadata, the result JSON, the mp4 --
    # lands root-owned on the host. The operator can read it and cannot delete it: pruning old
    # runs fails with "Permission denied" on a file they appear to own the directory of, and the
    # only ways out are sudo on an immutable host or a throwaway container.
    #
    # Found while pruning out/: gate artifacts were root:root while park-tour artifacts were not,
    # because run_park_tour.sh already does exactly this and this path never did. Same mount,
    # same container, two behaviours -- so the fix belongs here rather than in a cleanup script.
    #
    # Best-effort by design: this is tidying, and a run that flew must not be failed over file
    # ownership. `sh()` is subprocess.run WITHOUT check=True and no caller reads the result, so a
    # chown of a path that never appeared (an absent mp4) is already harmless -- no `|| true`
    # needed, and therefore no shell needed. Argv, exactly like the `rm -rf` of these same three
    # paths above: interpolating them into a shell string would undo the reason that one is argv.
    # (Four paths now -- the probe log joined them -- while the rm -rf above still clears two.)
    sh(dexec("chown", "-R", f"{os.getuid()}:{os.getgid()}",
             bag, result_in_container, video_in_container, probe_in_container), timeout=120)

    # DID A VIDEO ACTUALLY APPEAR? `docker exec -d` reports success whenever the container
    # exists, even when the command cannot run -- the same trap the collision witness already
    # guards against. A missing video must not FAIL the run (it is evidence, not a verdict),
    # but nine videos for ten seeds must not pass unremarked either.
    # DID THE PROBE ACTUALLY RECORD? Checked AFTER the flight and after the probe was stopped --
    # an earlier draft of this ran it moments after launch, where `test -s` passes on two seconds
    # of pre-flight samples and max|dz| is ~0 by construction. A check that runs before the thing
    # it checks is the exact defect this block was added to fix.
    #
    # `docker exec -d` returns 0 whenever the container exists, even for a command that cannot
    # run -- collision_witness.py documents that trap. Without this a whole gate can ship with
    # zero landing artifacts while every run reports success.
    r = sh(dexec("test", "-s", probe_in_container), timeout=30)
    probe_written = (r.returncode == 0)
    if not probe_written:
        print(f"  probe: NO landing data for {tag} — see /tmp/probe_landing.log in {ROS2}",
              flush=True)

    # And READ it. An artifact nobody looks at is not a witness: a run whose probe recorded a
    # 30 m actor/integrator split would otherwise still print PASS with nothing said.
    max_dz, fault = _probe_summary(probe_in_container) if probe_written else (None, None)
    # The watcher's own record wins when it has one: it is the copy that actually ended the
    # flight, and if the trace could not be re-read afterwards the run must still say why it
    # stopped rather than reporting an unexplained abort.
    fault = split_watch.fault or fault
    if fault is None and max_dz is not None and max_dz > POSE_SPLIT_M:
        # Split large enough to matter, but the detector did not trip -- ascending, or too
        # brief to sustain. Reported, not scored: this is the line that says the run deserves
        # a look even though nothing was named.
        print(f"  probe: ACTOR/INTEGRATOR SPLIT during {tag} — max |phys_z - pose_z| "
              f"= {max_dz:.3f} m (healthy landings stay under {POSE_SPLIT_M} m), but it did "
              f"not meet the fault condition. SIM-27.", flush=True)

    video_written = False
    if not _env_true("SIM_NO_VIDEO"):
        r = sh(dexec("test", "-s", video_in_container), timeout=30)
        video_written = (r.returncode == 0)
        if not video_written:
            print(f"  video: NONE written for {tag} — see /tmp/watch_video.log in {ROS2}",
                  flush=True)

    # How many LiDAR scans the renderer dropped while this flight was in the air. Attached to
    # EVERY return path below, including the failure ones: a run that produced no result is
    # exactly when you want to know whether the renderer was also in trouble.
    drops = drops_during(drops_before, readback_drops())
    if drops > 0:
        print(f"  lidar: {drops} GPU-LiDAR readback drop(s) during {tag} — scans were lost, "
              f"see `{READBACK_DROP}` in {UNREAL}", flush=True)
    elif drops < 0:
        print(f"  lidar: readback drop count UNKNOWN for {tag} — {UNREAL} log unreadable",
              flush=True)

    host_result = REPO / "out" / f"{tag}.json"
    if host_result.exists():
        res = json.loads(host_result.read_text())
        res["video_written"] = video_written
        res["lidar_readback_drops"] = drops
        res["probe_written"] = probe_written
        res["chase_video"] = str(chase_mp4) if (chase_on and chase_mp4.exists()) else None
        res["applied_limits"] = applied_limits or None
        res.update(provenance)
        res["max_pose_split_m"] = max_dz
        return _with_sensor_evidence(_with_split_fault(res, fault), scenario, tag)
    # Fall back to the log line, so a missing file does not erase the evidence.
    m = re.search(r"result: (\{.*\})", proc.stdout or "")
    if m:
        res = json.loads(m.group(1))
        res["lidar_readback_drops"] = drops
        res["probe_written"] = probe_written
        res["chase_video"] = str(chase_mp4) if (chase_on and chase_mp4.exists()) else None
        res["applied_limits"] = applied_limits or None
        res.update(provenance)
        res["max_pose_split_m"] = max_dz
        return _with_sensor_evidence(_with_split_fault(res, fault), scenario, tag)
    return _with_split_fault({"outcome": "failure",
            "failure_reason": "no result produced",
            # ALSO here: a run that produced no result is exactly the one whose sensor evidence
            # someone will want.
            **sensor_result_fields(scenario, tag),
            "lidar_readback_drops": drops,
            "probe_written": probe_written,
            "chase_video": str(chase_mp4) if (chase_on and chase_mp4.exists()) else None,
            "applied_limits": applied_limits or None,
            **provenance,
            "max_pose_split_m": max_dz,
            # THE THIRD PATH GETS IT TOO. A run that produced no result file at all is exactly
            # the one where an unexplained abort would be reported as "no result produced" --
            # the fault named nowhere, on the run that needed it most.               (SIM-38)
            "stdout_tail": (proc.stdout or "")[-800:]}, fault)


def main() -> int:
    ap = argparse.ArgumentParser(description="Run one seeded scenario against the simulator.")
    ap.add_argument("scenario", type=Path)
    ap.add_argument("--seed", type=int, required=True)
    # REQUIRED, no default -- same reasoning as run_gate.py. It selects where this run's
    # summary JSON is written and nothing else; the MCAP bag and the controller's result file
    # always land in <repo>/out, the directory sim_up.sh mounts to /out in the containers.
    ap.add_argument("--outdir", type=Path, required=True,
                    help="where to write <scenario>-seed<N>-run.json. The bag and the "
                         "controller result always go to <repo>/out regardless.")
    ap.add_argument("--no-video", action="store_true",
                    help="skip the video (~37 MB). Recording is ON by default.")
    ap.add_argument("--world", default="",
                    help=".uproject to load. Overrides the scenario's `world:`. One of the two "
                         "MUST be set -- there is no default.")
    ap.add_argument("--force-world", action="store_true", help="fly --world even when the scenario declares a different one. The mismatch is an error by default because a scenario's waypoints are chosen for its world and are HOME-relative, so flying them elsewhere fails silently. Recorded in provenance.")
    ap.add_argument("--settings", default="", help="settings.json selecting/tuning sensors")
    ap.add_argument("--no-restart", action="store_true",
                    help="reuse the running stack; the spawn pose from the seed is then "
                         "NOT applied, so say so in any result you report")
    a = ap.parse_args()

    scenario = load_scenario(a.scenario)
    variant = derive_variant(scenario, a.seed)
    if a.no_video:
        os.environ["SIM_NO_VIDEO"] = "1"
    world = resolve_world(scenario, a.world, force=a.force_world)
    a.outdir.mkdir(parents=True, exist_ok=True)

    print(f"scenario : {scenario.get('name')}  seed {a.seed}")
    print(f"variant  : spawn ({variant['spawn_x']}, {variant['spawn_y']}) "
          f"yaw {variant['spawn_yaw']} rad")

    started = time.time()
    if a.no_restart:
        if not stack_is_up():
            sys.exit(f"--no-restart given but container {ROS2} is not running; "
                     "bring the stack up with ./scripts/sim_up.sh first")
        print("stack    : reusing (spawn pose NOT applied)")
        # world_cvars are read at level load; run_flight checks the reused stack carries them
        # and refuses it otherwise (assert_reused_stack_cvars).          (review, PR 71)
    else:
        print("stack    : cold-starting via sim_up.sh")
        try:
            restart_stack(variant, world, a.settings, scenario=scenario)
        except RuntimeError as exc:
            # sim_up.sh has already printed its FATAL line above; a traceback adds nothing.
            sys.exit(f"BRING-UP FAILED, nothing flown: {exc}")

    try:
        result = run_flight(scenario, a.seed, world, stack_restarted=not a.no_restart,
                            force_world=a.force_world)
    except WorldMismatchError as exc:
        # A REFUSAL, not a crash: say it plainly, without a traceback. Seen as a raw traceback
        # in the 2026-12-22 harness stress test, which made a correct refusal look like a bug.
        sys.exit(f"REFUSED, nothing flown: {exc}")
    result.update({
        "scenario": scenario.get("name"),
        "seed": a.seed,
        "variant": variant,
        "spawn_pose_applied": not a.no_restart,
        "wall_seconds": round(time.time() - started, 1),
    })

    summary = a.outdir / f"{scenario.get('name')}-seed{a.seed}-run.json"
    summary.write_text(json.dumps(result, indent=2))
    print(f"outcome  : {result.get('outcome')}  "
          f"({result.get('waypoints_reached')}/{result.get('waypoints_total')} waypoints, "
          f"{result.get('wall_seconds')}s)")
    print(f"result   : {summary}")
    return 0 if result.get("outcome") == "success" else 1


if __name__ == "__main__":
    sys.exit(main())
