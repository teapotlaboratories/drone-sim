"""What a hand-flown command may do, and from where.                            (SIM-45)

THE POINT OF THIS FILE IS THAT IT IMPORTS NOTHING. No rclpy, no px4_msgs, no
drone_interfaces. `tests/` runs off-target -- no simulator, no ROS 2 runtime -- and the
convention in `tests/test_park_tour.py` is to RE-EXPRESS logic there, with a docstring
naming the source lines so drift is visible. That trade is acceptable for arithmetic. It is
not acceptable for the table that decides whether a browser is allowed to arm an aircraft:
a copy that drifts would leave the test asserting a policy nobody is running.

So the policy lives here as plain strings, `offboard_control` maps it onto its `State` enum
at import time (and fails loudly if a name stops resolving), and the tests import THIS.

The strings are the same tokens `MissionCommand.msg` declares as constants.
`tests/test_manual_flight.py` parses that .msg and asserts the two agree, which is the one
join this file cannot make on its own without importing a generated message.
"""

import math

COMMAND_TAKEOFF = "takeoff"
FAILED = "failed"
COMMAND_LAND = "land"
COMMAND_HOLD = "hold"

# State names, matching `offboard_control.State` values.
IDLE = "idle"
HOVER = "hover"
STREAM_SETPOINTS = "stream_setpoints"
REQUEST_OFFBOARD = "request_offboard"
ARM = "arm"
TAKEOFF = "takeoff"

# The states in which waiting forever is CORRECT, so the per-state timeout is suppressed.
# Both are waits on a human. Every other state keeps the timeout that stops a controller
# hanging a CI job for its whole budget.
UNTIMED = frozenset({IDLE, HOVER})

ALLOWED_FROM: dict = {
    # Arming is reachable from exactly one state, and it is the one in which the aircraft is
    # on the ground and the operator has had to have seen it land.
    COMMAND_TAKEOFF: frozenset({IDLE}),
    # LAND from the whole climb, not just from HOVER. An operator watching a drone rise into
    # a tree must not have to wait for it to finish arriving before being allowed to stop it
    # -- that is the SIM-44 failure, and it is a large part of why this interface exists.
    # ...and from a held FAILED (SIM-58): the hold must never leave the operator unable to bring
    # the aircraft down. The node applies this one in its terminal branch (held_failure_step).
    COMMAND_LAND: frozenset({HOVER, TAKEOFF, STREAM_SETPOINTS, REQUEST_OFFBOARD, ARM, FAILED}),
    COMMAND_HOLD: frozenset({HOVER}),
}

# Commands that put energy INTO the aircraft, and so must re-check the SITL interlock before
# they are obeyed. LAND and HOLD are deliberately absent: refusing to land an aircraft
# because a simulator stopped answering would be a safety check that causes the accident it
# exists to prevent.
REQUIRES_INTERLOCK = frozenset({COMMAND_TAKEOFF})

COMMAND_MOVE = "move"
COMMAND_LIMITS = "limits"

# MOVE is allowed from HOVER only -- so it is reachable only through a TAKEOFF that already
# satisfied the SITL interlock. Added to ALLOWED_FROM and REQUIRES_INTERLOCK below rather than
# in the literals above, so the diff that introduced it is legible.
ALLOWED_FROM[COMMAND_MOVE] = frozenset({HOVER})
# Adjustable on the ground or in the air: an operator who finds the envelope too tight
# mid-survey should not have to land to widen it. It moves nothing, so it needs no
# interlock.
ALLOWED_FROM[COMMAND_LIMITS] = frozenset({IDLE, HOVER})

# MOVE re-checks the interlock, unlike LAND and HOLD. The asymmetry is deliberate and it is the
# same rule as before, applied honestly: refusing a command must never be the dangerous option.
# Refusing to MOVE leaves the aircraft holding station, which is safe. Refusing to LAND leaves
# it airborne, which is not.
REQUIRES_INTERLOCK = frozenset({COMMAND_TAKEOFF, COMMAND_MOVE})


# --- THE LEASH ------------------------------------------------------------------ (SIM-47)
#
# An unbounded delta from a browser is how an aircraft flies into a building nobody could see.
#
# ENFORCED IN THE NODE, NEVER IN THE PAGE. The page cannot be the thing that keeps the aircraft
# safe, because `ros2 topic pub` does not run the page -- the same argument that put the SITL
# interlock in the node that arms rather than in the transport.
#
# CLAMPED, NOT REFUSED. A refusal at the boundary makes a held key do nothing with no
# explanation; a clamp gives the operator a fence they can feel. Every clamp is reported so
# that "it stopped moving" is never mysterious.
#
# These are DEFAULTS. `offboard_control` exposes each as a ROS parameter, so a scenario that
# genuinely needs a wider envelope sets it deliberately, at launch, where it is recorded --
# rather than a browser widening it at run time.
# RAISED TO SURVEY SIZE, 2026-09-03.                                             (SIM-50)
#
# The first numbers -- 5 m step, 50 m radius, 60 m ceiling -- were chosen as if this were a
# real aircraft. It is not: the SITL interlock guarantees a simulator on the other end, and on
# a simulator flying into a building is the FINDING rather than damage. What actually keeps
# this safe is that interlock plus the one-topic publish allowlist; a tight geometric fence
# mostly stops the operator surveying the thing they came to survey.
#
# 50 m barely leaves the plaza on the world this was built for. The gate scenario translates
# 10 m, so nothing in testing ever touched the fence; the owner hit it within minutes.
#
# The runaway these numbers were half-defending against was real, but its cause was the page's
# keydown handler auto-repeating at 10 commands/second. That is fixed where it lives.
DEFAULT_LIMITS = {
    "step_max_m": 20.0,       # bounds a typo'd delta; no longer a leash
    "radius_max_m": 500.0,    # a sanity bound around the take-off point, not a fence
    "alt_min_m": 2.0,         # descending into the ground is still not a translation
    "alt_max_m": 120.0,       # matches the take-off altitude the page already allows
    "yaw_step_max_rad": math.pi / 4.0,
}

# The bounds the page may change. `yaw_step_max_rad` is deliberately absent: it is a comfort
# setting nobody re-tunes mid-survey, and every extra adjustable is another thing that can be
# set wrong in a hurry.
ADJUSTABLE = ("step_max_m", "radius_max_m", "alt_min_m", "alt_max_m")


def clamp_limits(requested, ceilings, current):
    """Fold an operator's requested envelope into what the launch parameters permit.

    Returns `(limits, notes)`. A requested value of 0 or less means "leave this one alone", so
    a page that only wants to change the radius need not know the other three.

    THE CEILINGS COME FROM LAUNCH PARAMETERS AND THE PAGE CANNOT EXCEED THEM. Tighten freely,
    loosen only as far as the node was started with. Policy therefore stays where it is
    recorded -- a runtime value able to exceed its own launch parameter would make the
    parameter meaningless -- while the page keeps the convenience it is there for.
    """
    out = dict(current)
    notes = []
    for key in ADJUSTABLE:
        want = float(requested.get(key) or 0.0)
        if want <= 0.0:
            continue
        bound = ceilings.get(key)
        if bound is not None:
            bound = float(bound)
            # DIRECTION DIFFERS BY KEY, and getting it uniform was a bug worth naming.
            # `alt_min_m` is a FLOOR: loosening it means going DOWN, so the launch value is
            # the lowest it may go. The other three are ceilings, where loosening means going
            # up. Treating them all as "want > cap" let the page raise the floor but never
            # lower it -- the opposite of the intended freedom, and it silently clamped a
            # requested 90 m floor to 2 m.
            if key == "alt_min_m":
                if want < bound:
                    notes.append(f"{key} {want:.1f} -> floor {bound:.1f}")
                    want = bound
            elif want > bound:
                notes.append(f"{key} {want:.1f} -> ceiling {bound:.1f}")
                want = bound
        out[key] = want
    # A band that cannot contain anything is not a tightening, it is a lock-out.
    if out["alt_max_m"] <= out["alt_min_m"]:
        notes.append(f"alt_max {out['alt_max_m']:.1f} must exceed alt_min "
                     f"{out['alt_min_m']:.1f} -- kept the previous band")
        out["alt_min_m"], out["alt_max_m"] = current["alt_min_m"], current["alt_max_m"]
    return out, notes


def clamp_move(current_enu, home_enu, delta_enu, limits=None):
    """Where the hold point may actually go, and what had to be given up to get there.

    `current_enu` is the present hold point, `home_enu` the (x, y) the aircraft took off
    from, `delta_enu` an ALREADY-ROTATED world-frame delta (see frames.flu_to_enu).

    Returns `(target_enu, notes)`. `notes` is a list of human-readable strings, one per bound
    that bit -- empty when nothing was clamped. The caller logs them; the operator reads them.

    Pure, and deliberately dependency-free, so tests/test_manual_flight.py exercises the exact
    arithmetic the aircraft runs rather than a re-expression of it.

    ORDER MATTERS, and it is: step, then altitude, then radius.
      * step first, because it bounds the request itself -- a 10 km delta must not be allowed
        to reach the radius check and be "clamped" into a legal but wildly unintended place.
      * radius last, because altitude clamping changes nothing horizontal, while clamping the
        radius must be the final word on where the aircraft ends up.
    """
    lim = dict(DEFAULT_LIMITS)
    if limits:
        lim.update({k: v for k, v in limits.items() if v is not None})
    notes = []

    dx, dy, dz = float(delta_enu[0]), float(delta_enu[1]), float(delta_enu[2])

    # 1. per-step cap, applied to the horizontal delta and the vertical one separately.
    #    Separately because they are different kinds of mistake: a big sideways nudge is a
    #    misjudged distance, a big vertical one is usually a stuck key.
    step = float(lim["step_max_m"])
    horiz = math.hypot(dx, dy)
    if horiz > step:
        scale = step / horiz
        dx, dy = dx * scale, dy * scale
        notes.append(f"step {horiz:.1f} m -> {step:.1f} m")
    if abs(dz) > step:
        notes.append(f"climb {dz:+.1f} m -> {math.copysign(step, dz):+.1f} m")
        dz = math.copysign(step, dz)

    x = float(current_enu[0]) + dx
    y = float(current_enu[1]) + dy
    z = float(current_enu[2]) + dz

    # 2. altitude band -- A FENCE, NOT A MAGNET.
    #
    # The band may only stop the target moving FURTHER out of it. It must never pull a target
    # that is already outside back to the boundary, because the delta that triggered the clamp
    # may not have been vertical at all.
    #
    # THE BUG THIS FIXES (found in review, never flown): the first version clamped the
    # ABSOLUTE target on every MOVE. Hovering at 100 m -- the page allows a take-off to 120 --
    # a pure YAW nudge arrives with delta (0, 0, 0), the ceiling of 60 m bites, and one
    # keypress commands a 40 m descent. A fence built to keep the aircraft safe was itself a
    # way to command a dive.
    #
    # So the effective band is widened to include wherever the aircraft already is. At 100 m
    # with a 60 m ceiling: climbing is refused, yawing changes nothing, descending works
    # normally -- and once back under 60 m the real ceiling applies again.
    lo, hi = float(lim["alt_min_m"]), float(lim["alt_max_m"])
    z_start = float(current_enu[2])
    lo_eff, hi_eff = min(lo, z_start), max(hi, z_start)
    if z < lo_eff:
        notes.append(f"altitude {z:.1f} m -> floor {lo_eff:.1f} m")
        z = lo_eff
    elif z > hi_eff:
        # Named differently when the aircraft was already above the ceiling, because "ceiling
        # 60.0 m" would be a lie about where it stopped.
        edge = "ceiling" if hi_eff == hi else f"no higher than {hi_eff:.1f} m"
        notes.append(f"altitude {z:.1f} m -> {edge}"
                     if hi_eff != hi else f"altitude {z:.1f} m -> ceiling {hi:.1f} m")
        z = hi_eff

    # 3. radius around HOME, measured horizontally only -- the altitude band already owns the
    #    vertical, and a spherical bound would shrink the usable area as the aircraft climbed,
    #    which is the opposite of what a survey wants.
    #
    # A FENCE, NOT A MAGNET, for the same reason as the altitude band above.     (PR 68 review)
    # The limits can be tightened mid-flight. Hovering 400 m out, shrinking the radius to 50
    # and then nudging -- even a pure yaw -- used to pull the target 350 m home in ONE
    # setpoint, straight past step_max_m and through whatever stood in the way. So the
    # effective radius includes wherever the hold point already is: moving further out is
    # refused, moving inward works normally, and the real radius applies once back inside.
    hx, hy = float(home_enu[0]), float(home_enu[1])
    r = math.hypot(x - hx, y - hy)
    rmax = float(lim["radius_max_m"])
    r_start = math.hypot(float(current_enu[0]) - hx, float(current_enu[1]) - hy)
    rmax_eff = max(rmax, r_start)
    if r > rmax_eff:
        scale = rmax_eff / r
        x = hx + (x - hx) * scale
        y = hy + (y - hy) * scale
        notes.append(f"radius {r:.1f} m -> fence {rmax:.1f} m" if rmax_eff == rmax
                     else f"radius {r:.1f} m -> no further out than {rmax_eff:.1f} m")

    return (x, y, z), notes


def clamp_yaw_step(delta_rad, limits=None):
    """Clamp one yaw nudge. Returns (delta, note-or-None)."""
    lim = dict(DEFAULT_LIMITS)
    if limits:
        lim.update({k: v for k, v in limits.items() if v is not None})
    cap = float(lim["yaw_step_max_rad"])
    d = float(delta_rad)
    if abs(d) > cap:
        return math.copysign(cap, d), (
            f"yaw step {math.degrees(d):+.0f} deg -> {math.degrees(math.copysign(cap, d)):+.0f} deg")
    return d, None


# --- the order commands are allowed to replace each other ------------------------------
#
# The node keeps ONE pending command, applied on the next 20 Hz tick. While a joystick is
# held the page sends a MOVE every 200 ms, so a LAND pressed in between could be overwritten
# by the next MOVE before the tick saw it -- the aircraft kept flying, and the only trace was
# a warning in the log. Found in the PR 68 review, never flown.                (PR 68 review)
#
# A MOVE is the least important thing the page can say. It may replace another MOVE (the
# newer nudge is the one the operator means), but never a flight command or a limits change.
YIELDS_TO_EVERYTHING = frozenset({"move"})


def supersedes(pending, incoming):
    """Should `incoming` replace the queued `pending` command? Both are lower-case names."""
    if pending is None:
        return True
    return not (incoming in YIELDS_TO_EVERYTHING and pending not in YIELDS_TO_EVERYTHING)


def takeoff_target(current_z, altitude_m, limits=None):
    """Where a manual take-off climbs to, ENU z, or None to refuse, plus a note.

    Relative to the aircraft (SIM-53), and held under the advertised ceiling. From a 114 m roof
    a 120 m request used to climb to 234 m, past the 120 m ceiling the page displays -- and the
    widened band in clamp_move then treated 234 m as legal.                    (PR 68 review)
    """
    lim = dict(DEFAULT_LIMITS)
    if limits:
        lim.update({k: v for k, v in limits.items() if v is not None})
    ceiling = float(lim["alt_max_m"])
    want = float(current_z) + float(altitude_m)
    if want <= ceiling:
        return want, ""
    if ceiling <= float(current_z) + 1.0:
        return None, (f"refused take-off: the aircraft is at {current_z:.1f} m and the ceiling "
                      f"is {ceiling:.1f} m -- raise the ceiling first")
    return ceiling, f"take-off {want:.1f} m -> ceiling {ceiling:.1f} m"


# --- when a failed manual sortie may hand the page back -----------------------------------
#
# A failed sortie used to drop straight to IDLE on the next tick, whatever PX4 was doing.
# Measured (PR 68 sortie): a landing into a tree canopy timed out, the page said `idle` with
# TAKE OFF enabled, and PX4 was still ARMED in AUTO_LAND with the aircraft sinking. The page
# reported a state the aircraft was not in.                                          (SIM-58)
#
# So FAILED is held until PX4 itself reports the aircraft disarmed. Nothing is sent to make
# that happen: a stuck landing is reported, never "fixed" by a disarm the operator did not
# ask for -- on the real Pixhawk an automatic disarm in the air drops the aircraft.
def held_failure_step(px4_armed, pending):
    """What one tick of a FAILED manual sortie does. Returns (action, drop_pending).

    action is one of
      "idle" -- PX4 reports disarmed, or has never reported at all: hand the page back. A node
                that never saw an arming state never armed anything (arming waits on PX4
                reporting ARMED), so "unknown" here is a dead link, not a flying aircraft.
      "land" -- PX4 still reports armed and the operator asked to LAND: apply it. The hold must
                never be a dead end. (PR 69 review)
      "hold" -- PX4 still reports armed: stay FAILED and say so.

    drop_pending is True when a queued command must be DISCARDED rather than kept: anything
    queued during a hold is stale by the time the hold ends, and replaying a TAKEOFF minutes
    later is exactly the surprise the single-slot queue exists to prevent.   (PR 69 review)
    """
    if px4_armed is not True:
        return "idle", pending is not None
    if pending == COMMAND_LAND:
        return "land", False
    return "hold", pending is not None


def still_armed_reason(reason):
    """The failure text while FAILED is held, so the page says why TAKE OFF is unavailable."""
    tail = "PX4 still reports the aircraft ARMED; take-off returns once it disarms"
    return f"{reason} -- {tail}" if reason else tail

