"""Off-target tests for the gate's pass/fail logic (P1-06).

These need no simulator, no DDS and no containers — they are pure dict-in, verdict-out.
That matters: `check_run` is the function that decides whether the Phase 1 exit criterion
is met, and it shipped with a hole that let a NaN waypoint error count as a PASS. A
handful of cases here would have caught it before the gate was ever run for real.

    python3 -m pytest tests/test_gate_checks.py -q
"""

import time
import importlib.util
import math
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("run_gate", REPO / "scripts" / "run_gate.py")
rg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rg)

_ospec = importlib.util.spec_from_file_location(
    "check_ekf_origin", REPO / "scripts" / "check_ekf_origin.py")
ekf = importlib.util.module_from_spec(_ospec)
_ospec.loader.exec_module(ekf)

SCENARIO = {"tolerances": {"accept_radius_m": 1.0}}


def result(errors, **over):
    base = {"outcome": "success", "waypoints_total": len(errors),
            "waypoints_reached": len(errors), "waypoint_errors_m": errors}
    base.update(over)
    return base


def test_clean_run_passes():
    ok, why = rg.check_run(result([0.20, 0.08, 0.15, 0.19]), SCENARIO)
    assert ok, why


def test_error_outside_accept_radius_fails():
    ok, why = rg.check_run(result([0.2, 99.0, 0.2, 0.2]), SCENARIO)
    assert not ok and "exceeds accept radius" in why


def test_nan_error_must_not_pass():
    """The regression this file exists for.

    Every comparison against NaN is False, so `worst > radius` silently passed it — and
    `max()` dropped it, so the reported worst error was wrong too. The case where the
    error is UNKNOWN must never be the case that looks clean."""
    ok, why = rg.check_run(result([0.2, float("nan"), 0.2, 0.2]), SCENARIO)
    assert not ok, "a NaN waypoint error passed the gate"
    assert "finite" in why


def test_none_error_must_not_pass():
    """The controller now writes JSON null rather than a bare NaN, so cover that shape."""
    ok, why = rg.check_run(result([0.2, None, 0.2, 0.2]), SCENARIO)
    assert not ok and "finite" in why


def test_infinite_error_must_not_pass():
    ok, why = rg.check_run(result([0.2, float("inf"), 0.2, 0.2]), SCENARIO)
    assert not ok and "finite" in why


def test_partial_mission_fails_even_if_outcome_says_success():
    """The gate re-derives the verdict rather than trusting `outcome`, so a controller bug
    that mislabels a partial flight cannot launder itself through the gate."""
    r = result([0.2, 0.2], waypoints_total=4, waypoints_reached=2)
    ok, why = rg.check_run(r, SCENARIO)
    assert not ok and "waypoints" in why


def test_error_count_must_match_waypoint_count():
    r = result([0.2, 0.2, 0.2], waypoints_total=4, waypoints_reached=4)
    ok, why = rg.check_run(r, SCENARIO)
    assert not ok and "error samples" in why


def test_explicit_failure_is_reported_with_its_reason():
    r = result([], outcome="failure", failure_reason="timeout in state arm",
               waypoints_total=4, waypoints_reached=0)
    ok, why = rg.check_run(r, SCENARIO)
    assert not ok and why == "timeout in state arm"


@pytest.mark.parametrize("bad", ["sq; touch /out/PWNED; echo", "../../opt/px4", "a b", ""])
def test_scenario_names_that_reach_the_shell_are_rejected(bad, tmp_path):
    """A scenario name lands in container paths and in an `rm -rf`. Phase 4 ingests
    external scenario sets, so this stops being hypothetical."""
    import importlib.util as iu
    spec = iu.spec_from_file_location("run_scenario", REPO / "scripts" / "run_scenario.py")
    rs = iu.module_from_spec(spec); spec.loader.exec_module(rs)
    f = tmp_path / "s.yaml"
    f.write_text(f'name: "{bad}"\n')
    with pytest.raises(SystemExit):
        rs.load_scenario(f)


def test_worst_error_ignores_unusable_values_without_hiding_them():
    """_worst is for REPORTING only — check_run has already failed the run by then."""
    assert rg._worst([0.2, float("nan"), 0.5]) == 0.5
    assert rg._worst([]) == 0.0
    assert rg._worst(None) == 0.0


def test_runner_clears_the_result_before_a_run():
    """Pinned after a run whose controller never started reported `success 4/4`.

    `run_flight` reads /out/<tag>.json after the flight. Without deleting it first, a
    flight that fails to start is scored from whatever a previous run left behind — and the
    gate calls run_flight for every seed, so that laundered a failure into a pass.
    """
    src = (REPO / "scripts" / "run_scenario.py").read_text()
    body = src.split("def run_flight")[1].split("\ndef ")[0]
    assert "result_in_container" in body.split("recorder = subprocess.Popen")[0], \
        "the result file must be removed BEFORE the flight, not after"
    assert "unlink(missing_ok=True)" in body, \
        "the host-side copy must be cleared too"


# ---------------------------------------------------------------------------------------
# offboard_control's result-fallback path, guarded statically.
#
# The allow_nan=False fallback replaces `result` with a two-key dict, so every field the
# MissionResult population reads must use .get() with a default. Indexing directly raised
# KeyError inside the timer callback, which killed rclpy.shutdown() and destroyed the very
# artifact the fallback exists to produce.
#
# Then the FIX introduced the same class of bug one line over: a default referencing
# `self.takeoff_alt`, an attribute that does not exist (it is `self.alt`), which would have
# raised AttributeError on exactly the same path. Static, because these tests run
# off-target with no ROS.
# ---------------------------------------------------------------------------------------
import ast
import pathlib

_CONTROL = (pathlib.Path(__file__).resolve().parent.parent
            / "ros2_ws/src/control/control/offboard_control.py")


def _write_result_fn():
    tree = ast.parse(_CONTROL.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_write_result":
            return tree, node
    raise AssertionError("_write_result not found in offboard_control.py")


def test_mission_result_population_never_indexes_result_directly():
    """Every `result[...]` read after the fallback must be `.get()` with a default."""
    _, fn = _write_result_fn()
    offenders = []
    for node in ast.walk(fn):
        if (isinstance(node, ast.Subscript)
                and isinstance(node.value, ast.Name) and node.value.id == "result"):
            offenders.append(getattr(node, "lineno", "?"))
    assert not offenders, (
        f"offboard_control.py: result[...] indexed directly at line(s) {offenders}. "
        "The allow_nan=False fallback leaves only {outcome, failure_reason}, so this "
        "raises KeyError inside the timer callback and no artifact is written."
    )


def test_self_attributes_used_as_defaults_actually_exist():
    """A default like `self.takeoff_alt` must name a real attribute.

    Scoped to the SECOND argument of `result.get(key, default)` calls - that is the only
    place a wrong name silently waits for the fallback path to be taken. Checking every
    `self.x` load would flag inherited rclpy Node methods (get_logger, get_clock).
    """
    tree, fn = _write_result_fn()
    assigned = {
        t.attr for n in ast.walk(tree) if isinstance(n, (ast.Assign, ast.AugAssign))
        for t in (n.targets if isinstance(n, ast.Assign) else [n.target])
        if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name)
        and t.value.id == "self"
    }
    used = set()
    for node in ast.walk(fn):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get" and len(node.args) == 2):
            for sub in ast.walk(node.args[1]):
                if (isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name)
                        and sub.value.id == "self"):
                    used.add(sub.attr)
    assert used, "no `result.get(key, default)` defaults found - has the code moved?"
    unknown = sorted(used - assigned)
    assert not unknown, (
        f"offboard_control.py _write_result uses self.{{{', '.join(unknown)}}} as a "
        ".get() default, but it is never assigned - AttributeError on the fallback path."
    )


# ---------------------------------------------------------------------------------------
# SIM-10: a stale EKF origin must VOID a run, not fail it.
#
# The numbers below are the ones actually observed in SIM-09, not invented. PX4 froze its
# local origin at 88.113 m while GPS read 123.280 m throughout, so every reported altitude
# was 35.167 m high and the vehicle "was" 35 m up while sitting on the ground. The failure
# is silent, order-dependent, and looks exactly like a control bug.


def test_the_real_c09_offset_is_caught():
    ok, why = ekf.origin_is_sane(88.113, 123.280)
    assert not ok
    assert "STALE" in why and "35.167" in why


def test_the_real_c09_fixed_state_passes():
    # After restarting PX4 so the origin re-initialised.
    ok, _ = ekf.origin_is_sane(123.280, 123.28)
    assert ok


def test_live_sensor_noise_does_not_trip_it():
    # Measured on a healthy stack: ref_alt 123.280 vs GPS 123.195. A tolerance that flagged
    # this would make the check flaky, which is worse than not having it.
    ok, _ = ekf.origin_is_sane(123.280, 123.195)
    assert ok


@pytest.mark.parametrize("ref_alt,gps_alt", [
    (None, 123.28),
    (123.28, None),
    (None, None),
])
def test_missing_telemetry_is_never_a_pass(ref_alt, gps_alt):
    """Absence of evidence must not read as evidence of sanity -- silent /fmu/out topics
    are a documented failure here (P1-02 BEST_EFFORT, D-02 shared /dev/shm), so an
    unreadable origin has to be VOID rather than OK."""
    ok, why = ekf.origin_is_sane(ref_alt, gps_alt)
    assert not ok
    assert "could not read" in why


def test_tolerance_boundary_is_exclusive_not_inclusive():
    tol = 1.0
    assert ekf.origin_is_sane(100.0, 101.0, tol)[0], "exactly at tolerance should pass"
    assert not ekf.origin_is_sane(100.0, 101.001, tol)[0], "just beyond should void"


def test_sign_of_the_offset_does_not_matter():
    # An origin set too HIGH is just as broken as one set too low.
    assert not ekf.origin_is_sane(123.280, 88.113)[0]


def test_void_exit_codes_are_distinct_from_success():
    """Callers must be able to tell 'void' from 'ran and failed'. If these ever collide
    with 0, a mis-ordered stack starts silently counting as a scored run."""
    assert ekf.VOID_STALE != 0 and ekf.VOID_UNKNOWN != 0
    assert ekf.VOID_STALE != ekf.VOID_UNKNOWN


@pytest.mark.parametrize("ref_alt,gps_alt", [
    (float("nan"), 123.28),
    (123.28, float("nan")),
    (float("nan"), float("nan")),
    (float("inf"), 123.28),
    (123.28, float("-inf")),
])
def test_non_finite_origin_is_never_a_pass(ref_alt, gps_alt):
    """PX4 publishes ref_alt as NaN before the EKF has an origin at all. Because
    abs(nan - x) is nan and `nan > tol` is False, a naive comparison reports SANE for the
    single most dangerous state. The first version of this check did exactly that on a real
    cold start -- "OK: ref_alt nan m ... = nan m apart" -- and would have green-lit flying
    against a vehicle with no origin."""
    ok, why = ekf.origin_is_sane(ref_alt, gps_alt)
    assert not ok, "a non-finite origin must never read as sane"
    assert "not finite" in why


# ---------------------------------------------------------------------------------------
# SIM-10: VOID runs are excluded from the rate AND block the criterion.


def _runs(*specs):
    """specs: (passed, void) tuples."""
    return [{"seed": i, "passed": p, "void": v} for i, (p, v) in enumerate(specs, 1)]


def test_void_runs_are_not_counted_as_failures():
    """A void run did not measure the flight code, so it must not drag the rate down.
    Counting it would blame a controller byte-identical to the one passing 10/10."""
    v = rg.score(_runs((True, False), (True, False), (False, True)), reuse=False)
    assert v["success_rate"] == 1.0, "the void run must be excluded from the denominator"
    assert v["valid_total"] == 2 and v["voids"] == 1


def test_voids_still_block_the_criterion():
    """Excluding voids without blocking would let a gate that was almost entirely void
    report a perfect rate and claim a pass."""
    v = rg.score(_runs((True, False), (True, False), (False, True)), reuse=False)
    assert v["sr_perfect"] is True
    assert v["met"] is False, "any void must make the gate inconclusive, not passed"


def test_a_mostly_void_gate_cannot_claim_success():
    v = rg.score(_runs(*([(True, False)] + [(False, True)] * 9)), reuse=False)
    assert v["success_rate"] == 1.0 and v["valid_total"] == 1
    assert v["met"] is False


def test_all_void_is_never_a_pass():
    """Zero valid runs must not divide-by-zero into a pass, nor report 100%."""
    v = rg.score(_runs((False, True), (False, True)), reuse=False)
    assert v["valid_total"] == 0
    assert v["success_rate"] == 0.0
    assert v["sr_perfect"] is False
    assert v["met"] is False


def test_empty_run_list_is_not_a_pass():
    v = rg.score([], reuse=False)
    assert v["met"] is False and v["sr_perfect"] is False


def test_clean_sweep_with_no_voids_passes():
    v = rg.score(_runs((True, False), (True, False), (True, False)), reuse=False)
    assert v["met"] is True and v["voids"] == 0


def test_reuse_still_blocks_the_criterion_even_with_no_voids():
    """The pre-existing --reuse caveat must survive the void rework."""
    v = rg.score(_runs((True, False), (True, False)), reuse=True)
    assert v["sr_perfect"] is True and v["met"] is False


def test_a_real_failure_is_still_a_failure_not_a_void():
    v = rg.score(_runs((True, False), (False, False)), reuse=False)
    assert v["voids"] == 0 and v["valid_total"] == 2
    assert v["success_rate"] == 0.5 and v["met"] is False


def test_origin_check_runs_inside_the_ros2_service_not_on_the_host():
    """`ros2` does not exist on the host that runs the gate. An earlier version invoked the
    checker with sys.executable locally, which would have made EVERY run VOID and left the
    gate permanently INCONCLUSIVE -- a check that fails closed on its own plumbing disables
    the gate just as surely as one that fails open.

    Asserted MODULE-WIDE rather than against one function name. The first version of this
    test named `_origin_void_reason` directly, and a later refactor that moved the exec into
    a `_run_origin_check` helper broke it -- a false positive on a change that preserved the
    invariant perfectly. Pin the property, not the call site's current shape.

    It was pinned a SECOND time by the string `rs.COMPOSE`, and the pivot away from the
    Gazebo compose stack broke it the same way: run_gate.py now reaches the container
    through `rs.dexec(...)` and the invariant was never violated. The lesson repeated
    itself, so the assertion below is written against the PROPERTY -- the checker's argv is
    built by run_scenario's container helper, and nothing runs it locally -- rather than
    against whichever helper currently spells that."""
    src = (REPO / "scripts" / "run_gate.py").read_text()
    assert "rs.dexec(" in src, (
        "the checker must be exec'd into the ROS 2 container via run_scenario's helper, "
        "so the container name has exactly one definition"
    )
    assert "sys.executable" not in src, (
        "the origin checker must NOT run on the gate host - there is no ros2 there"
    )
    # And the helper must genuinely enter a container, not shell out on the host.
    rs_src = (REPO / "scripts" / "run_scenario.py").read_text()
    assert '"docker", "exec"' in rs_src, "dexec must be a real `docker exec`"


# ---------------------------------------------------------------------------------------
# The gate must WAIT for an origin before judging (the barrier), and must treat the two void
# codes differently. STALE cannot be waited out; UNKNOWN is transient by definition.


def _origin_probe(sequence):
    """Feed _origin_void_reason a scripted series of checker exit codes."""
    calls = {"n": 0}

    def fake():
        i = min(calls["n"], len(sequence) - 1)
        calls["n"] += 1
        return sequence[i]
    return fake, calls


def test_gate_waits_out_a_transient_missing_origin(monkeypatch):
    """restart_stack() returns on CONTAINER HEALTH, which is not the same event as the EKF
    establishing an origin -- PX4 publishes ref_alt as NaN until it does. Checking
    immediately races the estimator, and because ANY void blocks the criterion, one slow
    start would turn the whole gate INCONCLUSIVE."""
    fake, calls = _origin_probe([rg.ORIGIN_UNKNOWN, rg.ORIGIN_UNKNOWN, 0])
    monkeypatch.setattr(rg, "_run_origin_check", fake)
    monkeypatch.setattr(rg, "ORIGIN_POLL_S", 0)
    assert rg._origin_void_reason() == "", "a transient UNKNOWN must be waited out, not voided"
    assert calls["n"] == 3


def test_gate_does_not_wait_out_a_stale_origin(monkeypatch):
    """An EKF origin is set ONCE, so a stale one never re-settles. Retrying would just burn
    the timeout and then void anyway -- and would hide the actionable message."""
    fake, calls = _origin_probe([rg.ORIGIN_STALE])
    monkeypatch.setattr(rg, "_run_origin_check", fake)
    monkeypatch.setattr(rg, "ORIGIN_POLL_S", 0)
    why = rg._origin_void_reason()
    assert why and "STALE" in why
    assert calls["n"] == 1, "STALE must void immediately, not after the full wait"


def test_gate_gives_up_and_voids_if_no_origin_ever_appears(monkeypatch):
    fake, _ = _origin_probe([rg.ORIGIN_UNKNOWN])
    monkeypatch.setattr(rg, "_run_origin_check", fake)
    monkeypatch.setattr(rg, "ORIGIN_POLL_S", 0)
    monkeypatch.setattr(rg, "ORIGIN_WAIT_S", 0)
    why = rg._origin_void_reason()
    assert why and "no EKF origin appeared" in why


def test_an_unrunnable_checker_is_void_not_pass(monkeypatch):
    """An unverifiable stack must never read as verified."""
    fake, _ = _origin_probe([-1])
    monkeypatch.setattr(rg, "_run_origin_check", fake)
    monkeypatch.setattr(rg, "ORIGIN_POLL_S", 0)
    monkeypatch.setattr(rg, "ORIGIN_WAIT_S", 0)
    why = rg._origin_void_reason()
    assert why and "could not run" in why


def test_void_exit_codes_are_imported_not_redeclared():
    """Two copies of "which number means stale" is exactly the drift that makes a void look
    like a pass."""
    assert rg.ORIGIN_STALE == ekf.VOID_STALE
    assert rg.ORIGIN_UNKNOWN == ekf.VOID_UNKNOWN


# --------------------------------------------------------------------------------------
# Collision scoring (SIM-22 / PR 40).
#
# This rule has drifted TWICE. First between two copies of it -- run_gate.py failed an
# unreadable witness while run_park_tour.sh passed it -- and then again inside the branch
# that consolidated them, where stdout parsing let a stray stderr line become the "count"
# and the run scored CLEAN. Both were caught by review rather than by anything executable.
#
# check_run is a pure function of its arguments, so there is no excuse for that.
# --------------------------------------------------------------------------------------

def test_a_collision_fails_a_run_that_is_otherwise_perfect():
    """Every other number says success; the vehicle hit a building."""
    ok, why = rg.check_run(result([0.10, 0.12, 0.09]), SCENARIO, collisions=2,
                           collision_detail="2 collision(s) with TemplateCube_Rounded_7")
    assert not ok
    assert "TemplateCube_Rounded_7" in why


def test_unknown_collision_state_is_not_clean():
    """-1 is not "no collisions". An unobserved run and a clean run look identical from the
    outside, and only one of them is safe to call clean."""
    ok, why = rg.check_run(result([0.10, 0.12, 0.09]), SCENARIO, collisions=-1)
    assert not ok
    assert "unknown" in why.lower()


def test_zero_collisions_does_not_block_a_pass():
    ok, why = rg.check_run(result([0.10, 0.12, 0.09]), SCENARIO, collisions=0)
    assert ok, why


def test_collisions_are_judged_before_the_waypoint_numbers():
    """Ordering is load-bearing: after an impact the waypoint errors describe a crash that
    happened to land near the target, so they must not be allowed to speak first."""
    ok, why = rg.check_run(result([0.05, 0.05]), SCENARIO, collisions=1)
    assert not ok
    # the reason must be the collision, not anything about waypoints
    assert "waypoint" not in why.lower()


def test_a_collision_outranks_an_explicit_failure_reason():
    """Both are failures; the collision is the more actionable one to report."""
    ok, why = rg.check_run(result([0.05], outcome="failure", failure_reason="timeout"),
                           SCENARIO, collisions=3, collision_detail="3 collision(s) with Wall")
    assert not ok
    assert "Wall" in why


@pytest.mark.parametrize("count", [-99, -2, -1])
def test_every_negative_count_is_unknown_not_clean(count):
    ok, _ = rg.check_run(result([0.1]), SCENARIO, collisions=count)
    assert not ok


# --------------------------------------------------------------------------------------
# GPU-LiDAR readback drop accounting (SIM-24).
#
# SIM-23 turned a renderer crash into a dropped scan, which moved the failure from loud to
# silent. These pin the two places that silence could creep back in: a drop count that is
# UNKNOWN must never be summed as zero, and a per-flight delta must not be negative or
# inherit a previous seed's drops under --reuse.
# --------------------------------------------------------------------------------------

def _run(drops):
    return {"seed": 1, "lidar_readback_drops": drops}


def test_drops_total_sums_real_drops():
    assert rg._drops_total([_run(2), _run(0), _run(3)]) == 5


def test_unknown_drop_count_is_not_summed_as_zero():
    """-1 means the renderer log was unreadable. Adding it would UNDERCOUNT the total, which is
    the same 'unknown looks clean' failure the collision witness already guards against."""
    assert rg._drops_total([_run(4), _run(-1)]) == 4


def test_a_run_that_never_reported_is_not_counted():
    """None means the run never got far enough to ask — a VOID bring-up, say."""
    assert rg._drops_total([_run(4), _run(None), {}]) == 4


def test_no_drops_totals_zero():
    assert rg._drops_total([_run(0), _run(0)]) == 0


def test_unknown_runs_are_counted_separately_so_they_are_visible():
    """The total alone cannot distinguish 'clean' from 'never measured'; the companion count is
    what makes an unmeasured gate say so."""
    runs = [_run(0), _run(-1), _run(-1), _run(None)]
    unknown = sum(1 for r in runs
                  if r.get("lidar_readback_drops") is not None
                  and r["lidar_readback_drops"] < 0)
    assert rg._drops_total(runs) == 0 and unknown == 2


@pytest.mark.parametrize("before,after,expected", [
    (0, 0, 0),          # clean flight on a fresh stack
    (0, 3, 3),          # three scans lost
    (10, 13, 3),        # --reuse: only THIS flight's drops, not the container's total
    (-1, 5, -1),        # baseline unreadable -> unknown, never a number
    (5, -1, -1),        # end unreadable   -> unknown
    (-1, -1, -1),
    (7, 5, 0),          # log rotated/truncated: clamp, never report negative drops
])
def test_drops_during_is_a_delta_and_propagates_unknown(before, after, expected):
    assert rg.rs.drops_during(before, after) == expected


# --- SIM-34: the display decision and the recording decision must never disagree -------------
#
# restart_stack derives `--display` from SIM_CHASE_VIDEO, and run_flight derives `chase_on` from
# the same variable. That guarantee is only as good as the two tests being IDENTICAL -- the
# literal used to be copied to three places, so the next edit to one copy would silently
# re-create SIM-34: a gate that asks for chase, gets no display, and reports chase_video: None
# beside video_written: True.                                                (review, PR 58)

def _rs():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "rs_env", Path(__file__).resolve().parents[1] / "scripts" / "run_scenario.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_env_true_accepts_only_the_documented_truthy_values(monkeypatch):
    rs = _rs()
    for v in ("1", "true", "yes"):
        monkeypatch.setenv("SIM_CHASE_VIDEO", v)
        assert rs._env_true("SIM_CHASE_VIDEO") is True, f"{v!r} should be truthy"
    for v in ("", "0", "no", "false", "off", "TRUE", "Yes"):
        monkeypatch.setenv("SIM_CHASE_VIDEO", v)
        assert rs._env_true("SIM_CHASE_VIDEO") is False, f"{v!r} should be falsey"
    monkeypatch.delenv("SIM_CHASE_VIDEO", raising=False)
    assert rs._env_true("SIM_CHASE_VIDEO") is False, "unset should be falsey"


def test_only_one_truthiness_literal_survives_in_run_scenario():
    """Grep, deliberately: the point is that no SECOND copy of the tuple exists to drift."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_scenario.py").read_text()
    assert src.count('("1", "true", "yes")') == 1, (
        "the truthiness literal must live in _env_true() alone -- a second copy is how SIM-34 "
        "comes back")


def test_chase_video_is_cleared_before_the_flight():
    """A stale chase mp4 must never be reported as this run's evidence."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_scenario.py").read_text()
    assert "chase_mp4.unlink(missing_ok=True)" in src, (
        "chase_mp4 must be cleared up-front like the bag, result, video and probe -- "
        "record_chase.sh has paths that leave the destination untouched")


# --- SIM-34, second review pass ---------------------------------------------------------------

def test_chase_clear_is_guarded_by_chase_on():
    """The up-front delete must not run when chase is DISABLED.

    An unconditional clear is worse than the stale-file bug it fixed: with --no-chase it deletes
    the previous run's evidence and writes nothing back, and run_local_ci.sh passes --no-chase
    over the same seed numbers, on out/ -- which is the symlink to the 7 TB archive.
    """
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_scenario.py").read_text()
    i = src.index("chase_mp4.unlink(missing_ok=True)")
    guard = src[:i].rstrip().splitlines()[-1].strip()
    assert guard == "if chase_on:", (
        f"chase_mp4.unlink must sit directly under `if chase_on:`, found {guard!r}")


def test_gate_does_not_swallow_configuration_faults():
    """Only sim_up.sh's own RuntimeError is a per-seed VOID.

    A bare `except Exception` turns a bad scenario or a wedged docker daemon into N slow voids
    and an 'inconclusive' report that never names the cause.
    """
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_gate.py").read_text()
    i = src.index("rs.restart_stack(variant, world, a.settings, scenario=scenario)")
    after = src[i:i + 600]
    assert "except RuntimeError as exc:" in after, "bring-up must catch RuntimeError specifically"
    assert "except Exception" not in after, "a bare except would swallow configuration faults"
    assert "MAX_CONSECUTIVE_BRINGUP_FAILURES" in src, "repeated bring-up failure must abort"


def test_missing_chase_evidence_clears_met():
    """A run that lacks required evidence must not claim the criterion in the quoted artifact."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_gate.py").read_text()
    assert '"met": verdict["met"] and not (chase_requested and _missing_chase)' in src, (
        "met must account for requested-but-missing chase evidence")
    assert 'if not r.get("void") and not r.get("chase_video")' in src, (
        "the missing-chase counter must exclude VOID runs -- they never flew")


def test_void_reasons_read_the_key_the_records_actually_use():
    """The run record stores `reason`; `failure_reason` never reaches it.

    Reading the wrong key printed "unspecified" for every void -- strictly less diagnostic than
    the hard-coded EKF text it replaced.                              (review, PR 58, 4th pass)
    """
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_gate.py").read_text()
    i = src.index("for why in sorted(")
    assert 'r.get("reason")' in src[i:i + 200], "void listing must read `reason`"


def test_display_num_guard_normalises_the_colon_form():
    """`:99` is the documented spelling; sim_up.sh, record_chase.sh and qgc all normalise it."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_gate.py").read_text()
    assert 'os.environ.get("DISPLAY_NUM", "").lstrip(":") == "99"' in src


def test_ci_executes_the_chase_coupling_not_only_greps_it():
    """Source-text tests cannot catch a functional regression in the coupling."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_local_ci.sh").read_text()
    assert "ci-chase-smoke" in src, "local CI must run at least one seed with chase enabled"


# --- SIM-36: a scenario's world and --world must agree ----------------------------------------

def _rs_mod():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "rs_w", Path(__file__).resolve().parents[1] / "scripts" / "run_scenario.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BLOCKS = "vendor/Cosys-AirSim/Unreal/Environments/Blocks/Blocks.uproject"


def test_mismatched_world_is_an_error():
    """The measured failure: square-10m (declares Blocks, 'no obstacles by design') was flown in
    CitySample via --world with no warning at all, and the collision counts it produced were
    partly an artefact of the pairing."""
    import pytest
    rs = _rs_mod()
    with pytest.raises(SystemExit) as e:
        rs.resolve_world({"world": BLOCKS}, "/some/other/World.uproject")
    assert "scenario/world mismatch" in str(e.value)


def test_force_world_allows_the_mismatch():
    rs = _rs_mod()
    # A path that does not exist still fails the is_file() check -- so assert we got PAST the
    # mismatch guard and died on the later, different error.
    import pytest
    with pytest.raises(SystemExit) as e:
        rs.resolve_world({"world": BLOCKS}, "/some/other/World.uproject", force=True)
    assert "mismatch" not in str(e.value), "--force-world must skip the pairing check"
    assert "world not found" in str(e.value)


def _rs_with_fake_world_root(tmp_path):
    """run_scenario whose WORLD RESOLUTION is rooted in a throwaway tree with a Blocks.uproject.

    FAKES `REPO` ONLY, which is enough for resolve_world and same_world because both read it at
    CALL time -- and is NOT enough for anything else.                     (review, PR 65)
    SIM_UP, RECORD_CHASE and APPLY_PARAMS are derived from REPO at IMPORT time and still point
    at the real repo, so a test that reused this expecting a sandboxed module would quietly
    exercise the real scripts/record_chase.sh on the workstation. Named for what it actually
    does rather than as a general fake-repo factory, so that misreading is harder to make.

    THE CALLERS NEED A WORLD THAT EXISTS, and the real one never does in CI.
    `resolve_world` ends in `if not p.is_file(): sys.exit(...)`, and the tests using this helper
    are the ones here that need the file on disk -- the rest raise before that check or use the
    pure `same_world`. `vendor/` is gitignored, so on a fresh clone and in the GitHub runner the
    path simply is not there, and both failed with "world not found" naming a file that plainly
    exists on the workstation.

    That is not a cosmetic failure. `off-target-tests` is the check branch protection requires,
    so it was red on `main` for every merge and each one went past it with `--admin` -- meaning
    a REAL regression in that check would have looked exactly the same as this. A test that can
    only pass on one machine is not a test the gate can use.

    Repointing REPO keeps what the tests are actually about -- that a relative `world:` anchors
    to the repo rather than to the caller's cwd, and that it matches the same world spelled
    absolutely -- while dropping the accidental dependency on a 2.4 GB vendored tree.
    """
    rs = _rs_mod()
    world = tmp_path / BLOCKS
    world.parent.mkdir(parents=True, exist_ok=True)
    world.write_text("")
    rs.REPO = tmp_path
    return rs, world


def test_matching_world_does_not_false_alarm(tmp_path):
    """Same world by two spellings (relative vs absolute) must not trip the guard."""
    rs, world = _rs_with_fake_world_root(tmp_path)
    assert rs.resolve_world({"world": BLOCKS}, str(world)) == str(world.resolve())


def test_scenario_only_world_still_works(tmp_path):
    rs, world = _rs_with_fake_world_root(tmp_path)
    assert rs.resolve_world({"world": BLOCKS}, "") == str(world.resolve())


def test_a_relative_world_anchors_to_the_repo_not_the_cwd(tmp_path, monkeypatch):
    """The behaviour the two tests above exist to protect, stated directly: running the gate
    from anywhere but the repo root used to report "world not found" naming a file that exists."""
    rs, world = _rs_with_fake_world_root(tmp_path)
    monkeypatch.chdir(tmp_path.parent)
    assert rs.resolve_world({"world": BLOCKS}, "") == str(world.resolve())


# --- SIM-36, review pass: the other door, and the fact-vs-flag ---------------------------------

def test_world_default_is_rejected_before_the_mismatch_check():
    """`world: default` is not a world, so a mismatch message whose remedy is 'fly the world the
    scenario declares' is impossible advice.                              (review, PR 59)"""
    import pytest
    rs = _rs_mod()
    with pytest.raises(SystemExit) as e:
        rs.resolve_world({"world": "default"}, "/x/Y.uproject")
    assert "mismatch" not in str(e.value)
    assert "no longer accepted" in str(e.value)


def test_same_world_matches_across_spellings():
    from pathlib import Path
    rs = _rs_mod()
    assert rs.same_world(BLOCKS, str((Path(__file__).resolve().parents[1] / BLOCKS)))
    assert not rs.same_world(BLOCKS, "/x/Other.uproject")
    assert not rs.same_world("", BLOCKS)


def test_running_world_returns_empty_when_undeterminable():
    """An unknown must not masquerade as a match, and must not block a run either."""
    rs = _rs_mod()
    rs.sh = lambda *a, **k: (_ for _ in ()).throw(OSError("no docker"))
    assert rs.running_world() == ""


def test_reused_stack_check_is_wired_into_run_flight():
    """--no-restart / --reuse never passes --world, so the pairing check has to happen here."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_scenario.py").read_text()
    assert "assert_reused_stack_matches(world, force=force_world)" in src
    i = src.index("def run_flight(")
    assert "force_world: bool = False" in src[i:i + 300], "must be keyword-only, per the PR 53 bug"


def test_gate_forwards_force_world_and_records_the_pair():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_gate.py").read_text()
    assert "rs.resolve_world(scenario, a.world, force=a.force_world)" in src
    assert "force_world=a.force_world" in src, "run_flight must receive it too"
    assert '"world_declared"' in src, "the report must name what was forced away from"
    assert '"world_forced": bool(a.force_world and a.world' in src, (
        "world_forced must report the FACT -- --force-world with no --world overrode nothing")


def test_running_world_parses_a_real_docker_inspect_reply():
    """The HAPPY path, which no previous test covered.                    (review, PR 59)

    `running_world()` referenced an undefined `SIM`, and the NameError was swallowed by a bare
    `except Exception`, so it returned "" for every input -- exactly what the only test asserted.
    A test that stubs a realistic reply is what catches that class of dead code.
    """
    import types, tempfile, os
    from pathlib import Path
    rs = _rs_mod()
    with tempfile.TemporaryDirectory() as d:
        Path(d, "MyCity.uproject").write_text("")
        rs.sh = lambda *a, **k: types.SimpleNamespace(
            returncode=0, stdout=f"/out=/repo/out\n/world={d}\n")
        assert rs.running_world() == str(Path(d) / "MyCity.uproject")


def test_running_world_falls_back_to_blocks_without_a_world_mount():
    import types
    from pathlib import Path
    rs = _rs_mod()
    rs.sh = lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="/out=/repo/out\n")
    assert rs.running_world().endswith("Blocks.uproject")


def test_reused_stack_mismatch_raises_a_catchable_error_not_sys_exit():
    """sys.exit() from inside run_flight strands the collision witness and loses the report."""
    import types, tempfile, pytest
    from pathlib import Path
    rs = _rs_mod()
    with tempfile.TemporaryDirectory() as d:
        Path(d, "Running.uproject").write_text("")
        rs.sh = lambda *a, **k: types.SimpleNamespace(returncode=0, stdout=f"/world={d}\n")
        with pytest.raises(rs.WorldMismatchError):
            rs.assert_reused_stack_matches("/elsewhere/Other.uproject")
        # and --force-world still gets through
        assert rs.assert_reused_stack_matches("/elsewhere/Other.uproject", force=True)


def test_running_world_does_not_hide_bugs_behind_a_bare_except():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_scenario.py").read_text()
    i = src.index("def running_world(")
    # CODE only -- the phrase appears in this function's own comment explaining the bug.
    body = "\n".join(l for l in src[i:i + 1600].splitlines()
                     if not l.lstrip().startswith("#"))
    assert "except (OSError, subprocess.SubprocessError):" in body
    assert "except Exception" not in body, "a bare except is what hid the NameError"


# --- SIM-33: the teardown command must be able to FAIL ----------------------------------------

def _sim_up() -> str:
    from pathlib import Path
    return (Path(__file__).resolve().parents[1] / "scripts" / "sim_up.sh").read_text()


def test_down_flag_exists_and_is_documented():
    src = _sim_up()
    assert "--down)               DOWN=1;" in src
    assert "--down                tear the stack down and VERIFY" in src


def test_teardown_removes_the_canonical_container_list():
    """Hand-typed lists have consistently missed sim-xrce, whose stale copy holds udp/8888
    while MicroXRCEAgent exits 0 on a bind failure.

    The list was hand-typed in TWO places until `SIM-46` added a sixth container (sim-webui,
    the ground station) and made it one `STACK_CONTAINERS` array. The membership of that array
    and the fact that the verifier derives from it are pinned in
    tests/test_stack_containers.py; this keeps checking the wiring around it."""
    src = _sim_up()
    assert 'docker rm -f "${STACK_CONTAINERS[@]}"' in src
    assert "down_and_verify()" in src and "teardown\n  verify_down" in src


def test_pgrep_patterns_are_truncated_to_the_comm_limit():
    """`comm` is truncated to 15 chars, so a longer pattern can never match -- and pgrep exits
    non-zero, which reads exactly like 'nothing running'."""
    import re
    src = _sim_up()
    m = re.search(r"for proc in ([^\n;]+); do", src)
    assert m, "the process loop should be greppable"
    pats = m.group(1).split()
    for name in pats:
        assert len(name) <= 15, f"{name!r} is {len(name)} chars -- pgrep -x can never match it"

    # EXACT membership, not `in`.                                       (review, PR 60)
    # The first version of this test asserted `"UnrealEditor-C" in m.group(1)` -- a SUBSTRING
    # check, which passes for the broken 14-char pattern and for the correct 15-char one alike.
    # It reported green over the very defect it was written to prevent: comm truncates to 15, so
    # UnrealEditor-Cmd becomes UnrealEditor-Cm, and pgrep -x UnrealEditor-C matches nothing,
    # ever -- printing "none" for a leaked process holding GBs of VRAM.
    for full in ("UnrealEditor-Cmd", "CrashReportClient"):
        want = full[:15]
        assert want in pats, (
            f"pattern for {full} must be exactly {want!r} (comm truncates to 15); got {pats}")


def test_xvfb_check_is_scoped_to_our_display():
    """QGC runs its own Xvfb on :99 and the operator may run theirs -- a name-only match either
    reports a failure we did not cause or kills someone else's process."""
    src = _sim_up()
    assert 'pgrep -x -a Xvfb 2>/dev/null | grep -E " :$DISPLAY_NUM( |$)"' in src


def test_gpu_check_attributes_memory_to_pids():
    src = _sim_up()
    assert "--query-compute-apps=pid,used_gpu_memory" in src
    assert "--query-gpu=index,memory.used" not in src, (
        "whole-GPU totals cannot say whether THIS stack let go")


def test_no_match_is_not_an_abort_under_set_e():
    """pgrep exits 1 when it finds nothing, which is the normal answer here. An unguarded
    capture under `set -euo pipefail` aborts the verifier mid-report -- and a report that stops
    early looks exactly like a clean one."""
    import re
    src = _sim_up()
    body = src[src.index("verify_down()"):src.index("down_and_verify()")]
    for line in body.splitlines():
        if "$(pgrep" in line or "$(docker ps" in line or "$(nvidia-smi" in line:
            # ANY `||` guard counts -- `|| docker_ok=0` is as valid as `|| true`, and what
            # matters is that a non-zero exit cannot abort the function mid-report.
            assert "||" in line, (
                f"unguarded capture aborts under set -e: {line.strip()}")


def test_gpu_ownership_test_is_independent_of_pgrep():
    """The first version cross-checked GPU PIDs against `ours` -- which is only appended where
    bad=1 already fires, so it could never change the verdict, and the case it was written for
    (a script or runner pgrep cannot see) is exactly where the PID is NOT in `ours`. Same dead-
    guard class as c27be30.                                          (review, PR 60, 2nd pass)"""
    src = _sim_up()
    body = src[src.index("verify_down()"):src.index("down_and_verify()")]
    assert "/proc/$gpid/cmdline" in body, (
        "ownership must come from the PID itself, not from what pgrep already found")
    assert "is not ours (left alone)" in body, "a bystander's GPU use must not fail our teardown"


def test_docker_failure_is_not_reported_as_no_containers():
    """`|| true` made daemon-unreachable indistinguishable from an empty list."""
    src = _sim_up()
    body = src[src.index("verify_down()"):src.index("down_and_verify()")]
    assert "docker_ok=0" in body and "UNKNOWN -- docker did not answer" in body


def test_detached_scan_requires_an_interpreter_not_a_mention():
    """A bare substring match flagged `tail -f scripts/sim_up.sh`, so an operator with the file
    open could never pass a teardown."""
    src = _sim_up()
    # The scan lives in find_runners() since SIM-64; verify_down() calls it. Its behaviour is
    # tested for real in test_teardown_runner_check.py; these pin the structure.
    body = src[src.index("find_runners()"):src.index("down_and_verify()")]
    assert "/proc/$pid/exe" in body
    assert "bash|sh|dash|python|python3|python3.*)" in body, "python3.12 is what /proc/exe resolves to"
    assert "mypgid" in body, "a pipeline sibling shares our process group and must be skipped"


def test_ffmpeg_is_not_matched_host_wide():
    """ffmpeg runs inside $SIM via docker exec and dies with it; host-wide it only catches the
    operator's own transcode -- and then labels their PID 'one of OURS'."""
    import re
    src = _sim_up()
    m = re.search(r"for proc in ([^\n;]+); do", src)
    assert "ffmpeg" not in m.group(1).split()


def test_missing_nvidia_smi_is_reported_not_omitted():
    src = _sim_up()
    assert "not checked (no nvidia-smi)" in src


def test_down_is_not_settable_from_the_environment():
    """DOWN is a very generic name; a stray export would turn every bring-up into a teardown."""
    src = _sim_up()
    assert "DOWN=${DOWN:-}" not in src
    assert "\nDOWN=\n" in src or "\nDOWN=" in src


def test_chase_stop_only_runs_when_a_recording_exists():
    """record_chase.sh stop dies when the state file is absent, and stderr is passed through --
    so every ordinary teardown opened with a red FATAL."""
    src = _sim_up()
    assert '[ -f "$REPO/out/.chase-recording" ]' in src


def test_detached_bringup_is_detected():
    """pgrep -x cannot see a script (comm=bash) or a runner (comm=python3), and a bring-up in
    flight is what re-created the stack in the two-hour incident."""
    src = _sim_up()
    body = src[src.index("find_runners()"):src.index("down_and_verify()")]
    assert "detached bring-up / runner" in body
    assert "sim_up.sh|run_scenario.py|run_gate.py)" in body, "match the script RUN, not a mention (SIM-64)"
    assert "find_runners; out=" in body, "verify_down must use the scan"
    assert "/proc/$a/stat" in body, "own ancestors must be excluded -- our cmdline says sim_up.sh"


def test_down_skips_bringup_only_preparation():
    """--down must not die on a missing settings file or a stale exported SPAWN."""
    src = _sim_up()
    i = src.index('if [ -z "$DOWN" ]; then')
    j = src.index('[ -f "$BASE_SETTINGS" ] || die')
    assert i < j, "the settings/spawn preparation must sit inside the not-DOWN guard"
    assert "end of the bring-up-only preparation skipped by --down" in src


def test_final_claim_matches_what_was_checked():
    """"nothing of ours is left running" overstated it -- pgrep -x is blind to scripts."""
    src = _sim_up()
    assert "nothing of ours is left running" not in src
    assert "containers, our processes, our display and the GPU are clear" in src


# --- SIM-25: one owner for the Unreal-vs-ROS2 patch routing rule -------------------------------

def _scripts(*names):
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "scripts"
    return {n: (root / n).read_text() for n in names}


def test_the_routing_predicate_has_exactly_one_implementation():
    """It lived in three scripts. This repo has twice paid for a rule written twice: the witness
    rule disagreed with itself inside one commit, and `0007` was called "applied to nothing" three
    times because only one of the three globs had been checked."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "scripts"
    owners = [f.name for f in root.glob("*.sh") if "b/Unreal/" in f.read_text()]
    assert owners == ["vendor_patches.sh"], (
        f"the predicate must live only in vendor_patches.sh; also found in {owners}")

    # AND the structural check, because the above is a substring scan: a fourth copy spelled
    # `^+++ b/Unreal` or `b/Unreal[/ ]` would slip past it. Anything that reasons about the patch
    # directory must go through the owner.                                (review, PR 61)
    for f in root.glob("*.sh"):
        if f.name == "vendor_patches.sh":
            continue
        code = [l for l in f.read_text().splitlines() if not l.lstrip().startswith("#")]
        if any("patches/cosys-airsim" in l for l in code):
            assert "vendor_patches.sh" in f.read_text(), (
                f"{f.name} reasons about the patch directory without sourcing the owner")


def test_all_three_callers_use_the_owner():
    s = _scripts("build_airsim_wrapper.sh", "convert_world.sh", "build_blocks.sh")
    for name, src in s.items():
        assert "vendor_patches.sh" in src, f"{name} must source the owner"
    assert "vp_is_unreal_side" in s["build_airsim_wrapper.sh"]
    assert "vp_apply_unreal" in s["convert_world.sh"]
    assert "vp_apply_unreal" in s["build_blocks.sh"]


def test_no_caller_re_globs_the_patch_directory():
    """A second glob is a second copy of "which patches exist" -- the same bug one level down."""
    # build_airsim_wrapper.sh INCLUDED: it is the caller that actually re-globbed, and the
    # guard that was supposed to prevent that omitted it.                 (review, PR 61)
    s = _scripts("convert_world.sh", "build_blocks.sh", "build_airsim_wrapper.sh")
    for name, src in s.items():
        # CODE, not prose: build_blocks.sh's header mentions the glob in a comment, and matching
        # that is the same substring-vs-real-check mistake this file has already made once today.
        code = [l for l in src.splitlines() if not l.lstrip().startswith("#")]
        globs = [l for l in code
                 if "patches/cosys-airsim/*.patch" in l or '$PATCHDIR"/*' in l]
        assert not globs, f"{name} must go through vp_list, not glob again: {globs}"


def test_the_glob_is_non_recursive_so_experimental_stays_parked():
    """`experimental/` is how a patch is parked -- 0004 and 0007 live there BECAUSE this glob
    does not reach them. Making it recursive would ship a physics gate that kills bring-up."""
    s = _scripts("vendor_patches.sh")["vendor_patches.sh"]
    # Assert the PROPERTY, not the spelling: the directory is a variable now, and pinning the
    # literal broke this test for a change that did not alter behaviour.  (review, PR 61)
    glob = [l for l in s.splitlines() if "for p in" in l and "*.patch" in l]
    assert len(glob) == 1, f"exactly one glob expected, found {glob}"
    assert "/*.patch" in glob[0] and "**" not in glob[0], (
        f"one level only -- experimental/ must stay out of reach: {glob[0].strip()}")
    assert "globstar" not in s
    assert not [l for l in s.splitlines()
                if "find " in l and "patch" in l], "must not walk into experimental/"


def test_counts_are_published_for_callers():
    """build_blocks.sh skips the compile when nothing was newly applied; convert_world.sh uses it
    twice. Extracting the loop without publishing them left `$applied` unbound under set -u."""
    s = _scripts("vendor_patches.sh", "build_blocks.sh", "convert_world.sh")
    assert "VP_APPLIED=" in s["vendor_patches.sh"] and "VP_ALREADY=" in s["vendor_patches.sh"]
    assert "$VP_APPLIED" in s["build_blocks.sh"]
    # At least one use, not an exact count: pinning the number fails when a THIRD legitimate use
    # is added, and the natural fix is to bump the magic number rather than re-check the
    # invariant.                                                          (review, PR 61)
    assert "$VP_APPLIED" in s["convert_world.sh"]


def test_routing_classifies_the_shipped_patches_correctly():
    """Run the real predicate over the real patch set."""
    import subprocess
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    out = subprocess.run(
        ["bash", "-c",
         f'. {root}/scripts/vendor_patches.sh; '
         f'for p in $(vp_list "{root}"); do '
         f'  vp_is_unreal_side "$p" && echo "U $(basename $p)" || echo "R $(basename $p)"; done'],
        capture_output=True, text=True, check=True).stdout.split("\n")
    got = {l.split()[1]: l.split()[0] for l in out if l.strip()}
    assert got.get("0005-worldpartition-streaming-source.patch") == "U"
    assert got.get("0006-gpulidar-empty-readback.patch") == "U"
    for ros in ("0001-mutually-exclusive-callback-group.patch",
                "0002-camera-info-frame-id.patch",
                "0003-per-timer-callback-groups.patch"):
        assert got.get(ros) == "R", f"{ros} is a ROS 2 wrapper patch"
    assert not [k for k in got if k.startswith("0007")], "0007 is parked in experimental/"


def test_the_rebuild_rule_has_one_owner_too():
    """"Already applied" is about SOURCE; the thing that flies is the BINARY. build_blocks.sh had
    the earned version and convert_world.sh did not -- so --no-build followed by a normal run
    shipped a plugin without 0005, and the vehicle falls through the world forever."""
    s = _scripts("vendor_patches.sh", "build_blocks.sh", "convert_world.sh")
    assert "vp_needs_rebuild()" in s["vendor_patches.sh"]
    assert "vp_needs_rebuild" in s["build_blocks.sh"]
    assert "vp_needs_rebuild" in s["convert_world.sh"], (
        "the A1 skip must be earned by the artifact, not by source state")
    for name in ("build_blocks.sh", "convert_world.sh"):
        code = [l for l in s[name].splitlines() if not l.lstrip().startswith("#")]
        assert not [l for l in code if "-newer" in l and "$SO" in l], (
            f"{name} must not keep its own artifact-freshness check")


def test_the_real_apply_is_checked_not_just_the_dry_run():
    """--dry-run writes nothing, so it passes on a read-only or root-owned tree that the actual
    write then fails -- reporting "applied" and letting a caller compile unpatched source."""
    s = _scripts("vendor_patches.sh")["vendor_patches.sh"]
    i = s.index("--forward --batch --silent")
    assert "vp_die" in s[i:i + 400], "an unchecked write can report success"


def test_counts_are_reset_on_entry():
    """Both early exits used to leave the previous values in place."""
    s = _scripts("vendor_patches.sh")["vendor_patches.sh"]
    body = s[s.index("vp_apply_unreal() {"):]
    head = body[:body.index("while IFS=")]
    assert "VP_APPLIED=0" in head and "VP_ALREADY=0" in head


def test_docs_cite_the_glob_by_function_not_by_line_number():
    """Three docs record WHY 0007 is parked. Citing a line number in a 147-line file whose header
    is 35 lines of prose means the next edit silently invalidates all three at once -- which is
    the failure those docs exist to prevent.                              (review, PR 61)"""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    for rel in ("patches/cosys-airsim/experimental/README.md",
                "docs/vendor/cosys-airsim.md", "docs/todo.md"):
        src = (root / rel).read_text()
        assert "vendor_patches.sh:47" not in src, (
            f"{rel} cites a line number that will drift; name vp_list instead")


# --- PR 62: post-capture compression, and a portable world path -------------------------------

def _chase():
    from pathlib import Path
    return (Path(__file__).resolve().parents[1] / "scripts" / "record_chase.sh").read_text()


def test_every_compression_exec_runs_as_the_caller():
    """ue4's uid matches the host user here by luck and on a fresh machine by nothing at all.
    On the /out direct-write path the re-encode could not create its output at all, so the
    feature would be silently dead on exactly the fresh machine rule 6 is about."""
    src = _chase()
    body = src[src.index('if [ -z "$no_compress" ]'):]
    body = body[:body.index("\n  fi\n")]
    execs = [l for l in body.splitlines() if "docker exec" in l]
    assert execs, "expected docker execs in the compression block"
    for l in execs:
        assert "$(_as_caller)" in l, f"exec without _as_caller: {l.strip()}"


def test_the_replace_is_guarded_like_its_siblings():
    """Under set -e an unguarded mv kills cmd_stop before publishing AND before clearing $STATE,
    so the video is never delivered and every later `start` refuses -- the permanent wedge."""
    src = _chase()
    i = src.index("mv -f \"$T.enc.mp4\" \"$T\"")
    line = src[:i].splitlines()[-1] + src[i:].splitlines()[0]
    assert line.lstrip().startswith("if "), f"the replace must be guarded, got: {line.strip()}"


def test_reencode_failure_reports_a_cause():
    """A warning that names no cause makes a permanently broken step look benign."""
    src = _chase()
    assert "enc_err=$(" in src, "ffmpeg stderr must be captured"
    assert "ffmpeg said:" in src


def test_the_gate_path_does_not_pay_for_compression():
    """~43 s per capture is ~29 min across a 40-seed gate -- four times the mpdecimate pass this
    repo already disables on this path."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_scenario.py").read_text()
    stops = [l for l in src.splitlines() if 'chase("stop"' in l and "--no-distinct" in l]
    assert stops, "expected chase stop call sites"
    for l in stops:
        assert "--no-compress" in l, f"gate path must not compress: {l.strip()}"


def test_world_paths_may_reference_the_environment():
    """A user's world is not part of the repo. Hard-coding one checkout's absolute path makes a
    scenario unusable elsewhere -- and forces --force-world, staining provenance for what is
    actually the correct world."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    src = (root / "scripts" / "run_scenario.py").read_text()
    assert "os.path.expandvars" in src
    assert '"${" in world' in src, "an unexpanded variable must name its own cause"
    sc = (root / "scenarios" / "citysample-updown-30m.yaml").read_text()
    assert "${DRONE_SIM_WORLDS}" in sc
    assert "/var/mnt/" not in sc.split("world:")[1].splitlines()[0], (
        "the world: line must not hard-code this machine's path")


# --- SIM-38: a scenario can ask for sensors, and the bag must prove it got them ---------------

def _rs_sensors():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "rs_s", Path(__file__).resolve().parents[1] / "scripts" / "run_scenario.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_sensor_names_resolve_to_the_topics_verify_sensors_uses():
    """The vocabulary is taken from verify_sensors.py rather than invented, so the two cannot
    drift about what 'depth' means."""
    from pathlib import Path
    rs = _rs_sensors()
    vs = (Path(__file__).resolve().parents[1] / "scripts" / "verify_sensors.py").read_text()
    for name in ("depth", "lidar", "imu", "gps", "magnetometer", "odometry"):
        for t in rs.SENSOR_TOPICS[name]:
            stem = t.format(v="{V}").replace("/airsim_node/{V}/", "")
            assert stem in vs, f"{name} topic {stem!r} does not appear in verify_sensors.py"


def test_cameras_bring_their_camera_info():
    """Frames with no intrinsics and no TF frame are useless for anything geometric, and
    discovering that after the flight is too late."""
    rs = _rs_sensors()
    for cam in ("rgb", "depth"):
        assert any(t.endswith("/camera_info") for t in rs.SENSOR_TOPICS[cam]), cam


def test_an_unknown_sensor_name_is_fatal():
    """A typo would otherwise record nothing and read as 'this world has no LiDAR'."""
    import pytest
    rs = _rs_sensors()
    with pytest.raises(ValueError) as e:
        rs.sensor_topics({"sensors": ["lidar_points"]})
    assert "lidar_points" in str(e.value)
    # TYPED, so the gate can abort in a second rather than score it.       (review, PR 64)
    # A bare ValueError is caught by run_gate's `except Exception` and becomes
    # outcome: failure, "runner raised: ...", so one mistyped name in a 40-seed gate buys 40
    # stack restarts and a report reading SR 0% for a one-character config error.
    assert isinstance(e.value, rs.SensorConfigError)


def test_the_gate_validates_sensor_names_before_bringing_anything_up():
    """Same one-second rule the world and DISPLAY_NUM already get."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_gate.py").read_text()
    head = src[src.index("world = rs.resolve_world("):src.index("for i, seed in enumerate(seeds")]
    assert "rs.sensor_topics(scenario)" in head, "validate before the first bring-up"
    assert "rs.SensorConfigError" in head and "sys.exit" in head


def test_the_scalar_sensors_spelling_is_normalised_once():
    """`sensors: depth` is legal YAML. Unpacking it only inside sensor_topics made run_flight
    print 'sensors: d, e, p, t, h' and put a bare string in the gate report's
    sensors_requested, where len() returns 5."""
    rs = _rs_sensors()
    assert rs.sensor_names({"sensors": "depth"}) == ["depth"]
    assert rs.sensor_names({"sensors": ["depth"]}) == ["depth"]
    assert rs.sensor_names({}) == []
    assert rs.sensor_topics({"sensors": "depth"}) == rs.sensor_topics({"sensors": ["depth"]})
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_scenario.py").read_text()
    body = src[src.index("def run_flight("):]
    assert 'scenario.get("sensors")' not in body, (
        "run_flight must go through sensor_names, not read the raw value")


def test_starting_perception_is_idempotent():
    """`sim_up.sh --display` once then --no-restart per flight -- the flow the flight-test rule
    prescribes -- gave flight 2 a second airsim_node and flight 3 a third, each advertising the
    same topics, so the bag recorded every message once per publisher."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_scenario.py").read_text()
    body = src[src.index("def start_perception("):src.index("def count_sensor_messages(")]
    assert "perception_running()" in body, "must not stack a second airsim_node"
    assert "ros2 launch" in body and body.index("perception_running()") < body.index("ros2 launch")


def test_perception_waits_for_the_topics_that_were_asked_for():
    """`docker exec -d` returns 0 whenever the CONTAINER exists, so a launch that died reports
    success -- and a previous run's live node satisfies a 'some /airsim_node/* exists' check on
    its behalf. Naming them also catches asking for lidar in a world that declares none."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_scenario.py").read_text()
    body = src[src.index("def start_perception("):src.index("def count_sensor_messages(")]
    assert "def start_perception(topics" in body, "it must be told what to wait for"
    assert "want - have" in body or "want-have" in body, "wait on the requested topics"
    assert "grep -c '^/airsim_node/'" not in body, (
        "counting /airsim_node/* is satisfied by a previous run's node")
    # And the docstring must not still claim something it does not do: the first version said
    # "blocks until /clock advances" while checking topic ADVERTISEMENT.     (review, PR 64)
    doc = body[body.index('"""'):body.index('"""', body.index('"""') + 3)]
    assert "/clock" not in doc


def test_an_uncountable_bag_does_not_pass():
    """Returning a bare {} rebuilt the silent-failure shape one level up -- the very thing this
    feature exists to remove. Reachable BECAUSE of it: 2.6 GB bags, and the recorder's 60 s
    wait-then-kill kills the docker exec client, not the in-container writer."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_scenario.py").read_text()
    counter = src[src.index("def count_sensor_messages("):src.index("def sensor_result_fields(")]
    assert "-> tuple[dict, str]" in counter, "it must say WHY it could not count"
    assert "return {}, \"\"" in counter or "return {}, ''" in counter or 'return {}, ""' in counter
    ev = src[src.index("def _with_sensor_evidence("):src.index("def run_flight(")]
    assert "sensor_count_error" in ev and "sensor_void_reason" in ev
    # And it must not re-read the bag to count it. 2.6 GB off the spinning disk per seed, for
    # numbers rosbag2 already stores -- and a full walk cannot see a topic with ZERO messages,
    # which is the entire point of the check. Verified in the container against a real bag:
    # reading the .mcap directly reports {"/a": 7, "/b": 0} with metadata.yaml present AND
    # absent, where SequentialReader cannot open it at all.                (review, PR 64)
    assert "read_metadata" in counter
    assert "SequentialReader()" not in counter, "counting must not walk the bag"


def test_a_sensor_fault_voids_the_run_and_never_clobbers_a_real_reason():
    """failure_reason is what the gate report prints for the seed, verbatim. Overwriting it on a
    run that had already failed -- CitySample's non-terminating landing -- replaces the
    diagnosis with a note about the bag in the only report anyone reads."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_scenario.py").read_text()
    ev = src[src.index("def _with_sensor_evidence("):src.index("def run_flight(")]
    assert 'res.get("outcome") == "success"' in ev, "only a passing run may be re-scored"
    assert '"void"' in ev, "instrumentation failure is VOID, not FAIL -- see the EKF-origin rule"
    guard = ev.index('res.get("outcome") == "success"')
    assert ev.index('res["failure_reason"]', guard) > guard, (
        "the reason must be written inside the success guard, not before it")
    # AND the void marker itself is inside that guard.                     (review, PR 64)
    # Setting it on an already-failed run launders a real control failure into a void, and
    # voids are EXCLUDED from the success rate -- so a flight that crashed AND lost its sensor
    # graph would disappear from the number altogether. Worse than the bug being fixed.
    assert ev.index('res["sensor_void_reason"]', guard) > guard
    assert "verdict unchanged" in ev
    gate = (Path(__file__).resolve().parents[1] / "scripts" / "run_gate.py").read_text()
    assert 'result.get("sensor_void_reason")' in gate, "the void must reach the report"


def test_no_sensors_declared_changes_nothing():
    rs = _rs_sensors()
    assert rs.sensor_topics({}) == []
    assert rs.sensor_result_fields({}, "tag") == {}


def test_messages_are_counted_inside_the_container():
    """rosbag2_py is a ROS package and does not exist on the host, so counting there returned {}
    on every run -- silently, because 'cannot read' and 'bag is fine' took the same branch."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_scenario.py").read_text()
    body = src[src.index("def count_sensor_messages("):src.index("def sensor_result_fields(")]
    assert '"docker", "exec"' in body, "counting must happen inside sim-ros2"
    # AND through a LOGIN shell. `dexec` runs docker exec without -l, so /etc/profile.d never
    # runs, ROS is not on the path, and `import rosbag2_py` fails with ModuleNotFoundError --
    # which the except swallowed, returning {} silently. Third instance of that trap here.
    assert '"bash", "-lc"' in body, "a non-login shell has no ROS environment"
    assert "import rosbag2_py" not in body.split("script = ")[0], (
        "the host must not try to import rosbag2_py")


def test_sensor_evidence_is_attached_to_every_return_path():
    """run_flight has THREE return paths -- the host result FILE, the stdout fallback, and "no
    result produced". Decorating only one is how this shipped returning sensors_requested: None
    on a run that had just recorded 78548 IMU messages. probe_written and chase_video are
    duplicated across the same three for the same reason."""
    import re
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_scenario.py").read_text()
    body = src[src.index("def run_flight("):]
    returns = re.findall(r"^\s+return (?:_with_sensor_evidence\(|_with_split_fault\(|\{)",
                         body, re.M)
    decorated = body.count("_with_sensor_evidence(_with_split_fault(res, fault), scenario, tag)")
    assert decorated == 2, f"both res-returning paths must decorate, found {decorated}"
    assert "**sensor_result_fields(scenario, tag)," in body, (
        "the no-result path must carry the evidence too")
    assert len(returns) >= 3, f"expected at least 3 return paths, found {len(returns)}"


def test_the_split_fault_is_attached_to_every_return_path_too():
    """SIM-27's fault is the fourth thing to travel these three paths, after the sensor
    evidence, probe_written and chase_video -- and the one it matters most for is the "no result
    produced" path, which is exactly where an unexplained abort lands. A flight ended by the
    split watcher must never be reported as a run that simply produced nothing."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_scenario.py").read_text()
    body = src[src.index("def run_flight("):]
    assert body.count("_with_split_fault(") == 3, (
        "all three return paths must carry the split fault")
    # And the split must be decided BEFORE the sensor check, not after: a run stopped
    # mid-mission trips the empty-sensor rule as a consequence, and _with_sensor_evidence
    # refuses to overwrite an existing failure_reason. Wrapped the other way round, the report
    # would name the empty topic instead of the split that caused it.
    assert "_with_sensor_evidence(_with_split_fault(" in body
    assert "_with_split_fault(_with_sensor_evidence(" not in body


def test_the_gate_report_carries_the_sensor_fields():
    """They are attached to the dict run_flight RETURNS; the per-seed <tag>.json is written by
    the controller in the container and never had them."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "scripts" / "run_gate.py").read_text()
    assert '"sensors_requested": result.get("sensors_requested")' in src
    assert '"sensor_message_counts": result.get("sensor_message_counts")' in src
    assert '"sensors_empty": result.get("sensors_empty")' in src
    assert '"sensor_count_error": result.get("sensor_count_error")' in src


def _fake_docker_logs(monkeypatch):
    class R:
        returncode, stdout, stderr = 0, "x WARN [ekf2] origin\n", ""
    monkeypatch.setattr(rg.subprocess, "run", lambda *a, **k: R())


def test_the_gate_keeps_each_seeds_evidence_in_its_own_directory(tmp_path, monkeypatch):
    """out/<scenario>-seed<N> is overwritten by the next flight of that seed (harness stress test)."""
    repo = tmp_path / "repo"; bag = repo / "out" / "sc-seed3"; bag.mkdir(parents=True)
    (bag / "metadata.yaml").write_text("m")
    (repo / "out" / "sc-seed3-chase.mp4").write_bytes(b"v")
    monkeypatch.setattr(rg.rs, "REPO", repo)
    _fake_docker_logs(monkeypatch)
    kept = rg.keep_evidence(tmp_path / "gate", "sc", 3, since=time.time() - 60)
    assert (tmp_path / "gate" / "evidence" / "sc-seed3" / "metadata.yaml").read_text() == "m"
    assert kept["chase_video"].endswith("evidence/sc-seed3-chase.mp4")
    assert kept["px4_log"].endswith("sc-seed3-px4.log") and "ekf2" in open(kept["px4_log"]).read()


def test_a_seed_that_never_flew_still_keeps_the_container_logs(tmp_path, monkeypatch):
    """A failed bring-up kept nothing, so the stress test's seed 4 could not be diagnosed."""
    monkeypatch.setattr(rg.rs, "REPO", tmp_path / "empty")
    _fake_docker_logs(monkeypatch)
    kept = rg.keep_evidence(tmp_path / "gate", "sc", 4, since=time.time())
    assert "mcap" not in kept and "chase_video" not in kept
    assert set(kept) == {"px4_log", "unreal_log"}


def test_an_earlier_flights_files_are_never_kept_as_this_seeds(tmp_path, monkeypatch):
    """out/ is shared: a seed that never flew, or flew without chase, still finds old files there."""
    repo = tmp_path / "repo"; bag = repo / "out" / "sc-seed3"; bag.mkdir(parents=True)
    (bag / "metadata.yaml").write_text("m")
    (repo / "out" / "sc-seed3-chase.mp4").write_bytes(b"v")
    monkeypatch.setattr(rg.rs, "REPO", repo)
    _fake_docker_logs(monkeypatch)
    kept = rg.keep_evidence(tmp_path / "gate", "sc", 3, since=time.time() + 60)
    assert set(kept) == {"px4_log", "unreal_log"}


def test_a_failed_copy_never_aborts_the_gate(tmp_path, monkeypatch):
    repo = tmp_path / "repo"; bag = repo / "out" / "sc-seed3"; bag.mkdir(parents=True)
    (bag / "metadata.yaml").write_text("m")
    monkeypatch.setattr(rg.rs, "REPO", repo)
    def hang(*a, **k):
        raise rg.subprocess.TimeoutExpired("docker logs", 120)
    monkeypatch.setattr(rg.subprocess, "run", hang)
    monkeypatch.setattr("shutil.copytree", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    kept = rg.keep_evidence(tmp_path / "gate", "sc", 3, since=time.time() - 60)
    assert kept == {"mcap": str(bag)}          # the original, since the copy failed
