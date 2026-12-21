"""Turning 32FC1 depth into a picture, and the two decisions inside it.          (SIM-48)

Off-target: no simulator, no ROS 2. `depth_view.py` imports rclpy and cv_bridge, so the part
with the judgement in it lives in `depth_view/colorize.py`, which imports only numpy — the same
arrangement as `control/manual_policy.py` and `chase_camera/mjpeg.py`, and for the same reason:
a test that needs the target can only ever pass on the target.

The failure mode here is silent and confident. A wrong colour map does not error; it draws a
picture that looks exactly like a right one, and an operator judging "is that wall 5 m away or
20" reads it as fact.
"""
import importlib.util
import re
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parent.parent
PKG = REPO / "ros2_ws/src/depth_view/depth_view"
_spec = importlib.util.spec_from_file_location("colorize", PKG / "colorize.py")
cz = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cz)


# --- the range is fixed, and that is the point ---------------------------------------

def test_near_and_far_map_to_the_ends():
    u8, _ = cz.normalise(np.array([[0.5, 40.0]], np.float32), 0.5, 40.0)
    assert u8[0, 0] == 0 and u8[0, 1] == 255


def test_the_same_distance_gives_the_same_colour_in_every_frame():
    """THE WHOLE REASON THE RANGE IS FIXED. Per-frame auto-scaling is the obvious
    implementation and it makes a colour mean a different distance in each frame, so two
    frames cannot be compared — which is exactly the question a site survey asks."""
    lonely = np.array([[10.0, 10.0]], np.float32)             # nothing else in view
    busy = np.array([[10.0, 0.6, 39.0, 25.0]], np.float32)    # a full range of returns
    a, _ = cz.normalise(lonely, 0.5, 40.0)
    b, _ = cz.normalise(busy, 0.5, 40.0)
    assert a[0, 0] == b[0, 0], "10 m rendered differently depending on the rest of the frame"


def test_midpoint_is_the_middle_of_the_ramp():
    u8, _ = cz.normalise(np.array([[20.25]], np.float32), 0.5, 40.0)
    assert 126 <= int(u8[0, 0]) <= 129


def test_beyond_the_band_is_clamped_but_still_valid():
    """A wall closer than `near` is still a wall. Marking it "no data" would hide the single
    most important thing in the frame."""
    u8, valid = cz.normalise(np.array([[0.1, 90.0]], np.float32), 0.5, 40.0)
    assert u8[0, 0] == 0 and u8[0, 1] == 255
    assert valid.all(), "a clamped measurement is still a measurement"


def test_far_must_exceed_near():
    with pytest.raises(ValueError):
        cz.normalise(np.array([[1.0]], np.float32), 10.0, 10.0)


# --- invalid returns are not distances ------------------------------------------------

def test_nan_inf_and_sky_are_invalid():
    """AirSim reports sky as a very large value. Folding that onto the far end of the ramp
    would draw a confident distance where there is no measurement."""
    d = np.array([[np.nan, np.inf, -np.inf, 1e5, cz.NO_RETURN_M]], np.float32)
    _, valid = cz.normalise(d, 0.5, 40.0)
    assert not valid.any()


def test_nan_does_not_leak_through_the_arithmetic():
    """NaN propagates, and through the uint8 cast it becomes 0 — indistinguishable from "very
    close". The mask decides the output, but the arithmetic must not produce garbage first."""
    u8, valid = cz.normalise(np.array([[np.nan]], np.float32), 0.5, 40.0)
    assert np.isfinite(u8).all()
    assert not valid[0, 0]


def test_invalid_pixels_are_painted_their_own_colour():
    bgr = np.full((1, 3, 3), 200, np.uint8)
    valid = np.array([[True, False, True]])
    out = cz.apply_mask(bgr, valid)
    assert tuple(out[0, 1]) == cz.NO_RETURN_BGR
    assert tuple(out[0, 0]) == (200, 200, 200)


def test_the_no_return_colour_is_not_on_the_ramp():
    """It has to be distinguishable from every real reading, or "no measurement" reads as a
    distance. Near-black sits outside a TURBO/INFERNO ramp at both ends."""
    assert max(cz.NO_RETURN_BGR) < 40


def test_apply_mask_does_not_mutate_its_input():
    bgr = np.full((1, 2, 3), 100, np.uint8)
    cz.apply_mask(bgr, np.array([[False, False]]))
    assert (bgr == 100).all()


# --- the legend must match the colour map ---------------------------------------------

def test_legend_spans_the_range_inclusively():
    stops = cz.legend_stops(0.5, 40.0, 5)
    assert stops[0] == 0.5 and stops[-1] == 40.0 and len(stops) == 5
    assert stops == sorted(stops)


def test_the_page_does_not_hard_code_the_range():
    """A legend that disagrees with the colour map is worse than no legend, because it looks
    authoritative. The page draws its labels from /depth_view/range."""
    app = (REPO / "ros2_ws/src/webui/webui/static/app.js").read_text()
    assert "/depth_view/range" in app
    assert "depth-marks" in app


def test_the_no_return_swatch_matches_the_code():
    """The legend's swatch is CSS and the pixel colour is Python; they must agree or the key
    labels a colour the image never contains."""
    css = (REPO / "ros2_ws/src/webui/webui/static/style.css").read_text()
    b, g, r = cz.NO_RETURN_BGR
    assert f"rgb({r},{g},{b})" in css.replace(" ", ""), \
        f"legend swatch does not match NO_RETURN_BGR={cz.NO_RETURN_BGR}"


# --- the wiring ------------------------------------------------------------------------

def test_depth_topic_is_readable_by_the_browser():
    allow = importlib.util.spec_from_file_location(
        "allowlist", REPO / "ros2_ws/src/webui/webui/allowlist.py")
    mod = importlib.util.module_from_spec(allow)
    allow.loader.exec_module(mod)
    assert "/depth_view/*" in mod.TOPICS_SUB
    assert not any("depth" in t for t in mod.TOPICS_PUB), "depth must stay read-only"


def test_the_node_refuses_an_unexpected_encoding():
    """If settings.json ever changes ImageType, or a different camera is wired in, the
    arithmetic would silently produce a plausible picture of the wrong thing."""
    src = (PKG / "depth_view.py").read_text()
    assert 'msg.encoding != "32FC1"' in src


def test_the_node_publishes_reliable():
    """web_video_server subscribes RELIABLE; a BEST_EFFORT publisher matches nothing while
    looking perfectly healthy. That cost a bring-up during SIM-45."""
    src = (PKG / "depth_view.py").read_text()
    pub = src[src.index("self.pub = self.create_publisher"):]
    assert "ReliabilityPolicy.RELIABLE" in pub[:400]


def test_pkill_patterns_cannot_match_the_entrypoint():
    """`depth_view` is now a package name inside sim_up.sh's sim-ros2 entrypoint copy loop, so
    a bare `pkill -f depth_view` would match PID 44 — the shell supervising the uXRCE-DDS
    agent. Same trap as SIM-46, one ticket later."""
    sim_up = (REPO / "scripts/sim_up.sh").read_text()
    start = sim_up.index("docker run -d --name sim-ros2")
    entry = sim_up[start:sim_up.index("exec sleep infinity'", start)]
    assert "depth_view" in entry, "the copy loop should mention it — that is the hazard"
    web_ui = (REPO / "scripts/web_ui.sh").read_text()
    for pat in re.findall(r'"(lib/[a-z_]+/[a-z_]+)"', web_ui) + \
               re.findall(r'(\w+\.launch\.py)', web_ui):
        assert pat not in entry, f"pkill pattern {pat!r} can match the sim-ros2 entrypoint"


# --- the spotlight layout ---------------------------------------------------------- (SIM-49)

def test_spotlight_never_touches_the_camera_streams():
    """A swap must be a re-layout as far as the VIDEO is concerned. Reassigning `src` or moving
    an <img> tears down the multipart stream and re-opens it, so the view just asked for goes
    blank for about a second — at exactly the moment someone wanted to look at it.

    The ban is on touching the streams, not on touching the DOM at all: SIM-51 appends the
    joystick overlay to the promoted figure, which is a plain div and costs nothing to move.
    The first version of this test forbade `appendChild` outright and failed on that — it was
    asserting the letter of the rule rather than the thing the rule protects."""
    app = (REPO / "ros2_ws/src/webui/webui/static/app.js").read_text()
    fn = app[app.index("function setSpotlight("):]
    fn = fn[:fn.index("\n}")]
    assert ".src" not in fn, "setSpotlight reassigns a src — that restarts a stream"
    for cam in ("cam-chase", "cam-drone", "cam-depth"):
        assert cam not in fn, f"setSpotlight touches {cam} directly"
    # Whatever it does move must not be an image element.
    for moved in re.findall(r"appendChild\((\w+)\)", fn):
        assert moved == "joy", f"setSpotlight moves {moved!r}; only the overlay may be moved"
    # And the overlay needs a positioned ancestor or it renders against the page.
    css = (REPO / "ros2_ws/src/webui/webui/static/style.css").read_text()
    vp = css[css.index(".viewport {"):]
    assert "position: relative" in vp[:200], ".viewport must be a positioning context"
    assert "classList.toggle('spot'" in fn


def test_spotlight_keys_do_not_collide_with_flight_keys():
    """W A S D, R F and Q E fly the aircraft. A layout shortcut that overlapped them would
    move the vehicle on a mis-hit."""
    app = (REPO / "ros2_ws/src/webui/webui/static/app.js").read_text()
    flight = set("wasdrfqe")
    spot = re.search(r"\['1', '2', '3'\]\.indexOf", app)
    assert spot, "the spotlight shortcuts should be digits"
    assert not (flight & set("123"))


def test_spotlight_choice_survives_a_reload_but_never_breaks_the_page():
    """localStorage throws outright in a private window or with site data blocked, and the
    page must still render."""
    app = (REPO / "ros2_ws/src/webui/webui/static/app.js").read_text()
    # NOT a count. The first version asserted exactly two accesses and failed the moment the
    # joystick added its own remembered setting — a test that has to be edited every time the
    # feature it guards is extended is one people learn to edit rather than heed.
    hits = list(re.finditer(r"localStorage", app))
    assert hits, "the page no longer remembers anything — is that intended?"
    for m in hits:
        window = app[max(0, m.start() - 260):m.start() + 120]
        assert "try {" in window, (
            "an unguarded localStorage access: it throws outright in a private window or with "
            "site data blocked, and the page must still render")


def test_an_impossible_range_refuses_to_start():
    """`normalise` raises on far <= near. Without validation the node came up healthy,
    published a range the legend drew, then threw out of the subscription at 10 Hz."""
    src = (PKG / "depth_view.py").read_text()
    init = src[src.index("def __init__"):src.index("def _on_depth")]
    assert "if self.far <= self.near:" in init and "raise ValueError" in init


def test_missing_telemetry_never_renders_as_the_string_null():
    """`${fmt(a)} / ${fmt(b)}` interpolates a null as "null", and because that is a non-null
    string put() treated it as a measurement and did not mark it stale."""
    app = (REPO / "ros2_ws/src/webui/webui/static/app.js").read_text()
    assert "const join = (parts" in app
    for bad in ("`${fmt(m.vx", "map((v) => fmt(v, 2)).join("):
        assert bad not in app, f"a null can still reach a template literal via {bad!r}"


def test_the_vendored_control_library_is_tracked_by_git():
    """It was untracked and not ignored — simply never added. A fresh clone would build a
    sim-webui whose page loads with no ROSLIB, so every button silently does nothing: exactly
    the failure vendoring exists to prevent, and against CLAUDE.md's reproducibility goal."""
    import subprocess
    lib = "ros2_ws/src/webui/webui/static/vendor/roslib.min.js"
    r = subprocess.run(["git", "ls-files", "--error-unmatch", lib],
                       cwd=REPO, capture_output=True)
    assert r.returncode == 0, f"{lib} is not tracked by git — a fresh clone would ship no ROSLIB"


# --- the joystick overlay ----------------------------------------------------- (SIM-51)

def _app():
    return (REPO / "ros2_ws/src/webui/webui/static/app.js").read_text()


def test_the_joystick_emit_rate_is_bounded_by_construction():
    """A joystick is continuous and /mission/command is discrete, so a held stick emits
    repeated nudges — the exact shape of the SIM-50 runaway, where key auto-repeat fired 10
    commands/second and the hold point outran an aircraft capped at 12 m/s.

    The rate must come from a fixed tick and a maximum RATE, not from whatever the browser
    chooses to repeat at."""
    app = _app()
    assert "JOY_TICK_HZ" in app and "JOY_RATE_CAP_MS" in app
    hz = float(re.search(r"JOY_TICK_HZ\s*=\s*([\d.]+)", app).group(1))
    cap = float(re.search(r"JOY_RATE_CAP_MS\s*=\s*([\d.]+)", app).group(1))
    # MPC_XY_VEL_MAX is 12 m/s on this airframe; the hold point must stay trackable.
    assert cap <= 8.0, f"full deflection moves the hold point at {cap} m/s"
    assert 1 <= hz <= 20, "an unbounded or absurd tick rate"
    assert "setInterval(" in app, "the ticker must be a fixed interval, not an event repeat"


def test_the_step_slider_sets_the_stick_speed_but_cannot_uncap_it():
    """One control for "how much movement per unit of input" — metres per press for the D-pad,
    metres per second for a fully deflected stick.

    But the slider is not the last word. step_max_m reaches 20 m, and 20 m per tick at 5 Hz is
    100 m/s of commanded target movement against an aircraft capped at 12 m/s: the SIM-50
    runaway with a different input device. The rate must be min(slider, cap)."""
    app = _app()
    assert "function joyRate()" in app
    fn = app[app.index("function joyRate()"):]
    fn = fn[:fn.index("\n}")]
    assert "Math.min(" in fn and "JOY_RATE_CAP_MS" in fn and "stepSize()" in fn
    # and the tick must use it, not the raw slider
    tick = app[app.index("setInterval(() => {"):]
    tick = tick[:tick.index("}, 1000 / JOY_TICK_HZ)")]
    assert "joyRate()" in tick and "stepSize()" not in tick


def test_the_slider_reaches_the_nodes_step_cap():
    """A slider that stopped at 5 m while the node accepted 20 m left range no control could
    reach."""
    html = (REPO / "ros2_ws/src/webui/webui/static/index.html").read_text()
    m = re.search(r'id="step"[^>]*max="([\d.]+)"', html)
    assert m and float(m.group(1)) >= 10.0


def test_the_joystick_has_a_deadzone():
    """A resting finger must not drift the aircraft."""
    app = _app()
    dz = float(re.search(r"JOY_DEADZONE\s*=\s*([\d.]+)", app).group(1))
    assert 0.05 <= dz <= 0.3


def test_the_joystick_is_inert_unless_hovering():
    """Same rule the D-pad follows — MOVE is accepted from HOVER only."""
    app = _app()
    tick = app[app.index("setInterval(() => {"):]
    tick = tick[:tick.index("}, 1000 / JOY_TICK_HZ)")]
    assert "ALLOWED.move.has(flightState)" in tick


def test_both_input_paths_publish_through_one_function():
    """The D-pad and the joystick must not grow separate ideas of what a MOVE is."""
    app = _app()
    assert app.count("command: 'move'") == 1, "more than one place builds a move command"
    assert "function sendMove(" in app


def test_the_overlay_is_moved_not_duplicated():
    """One overlay to keep in step, and it must follow whichever view is spotlighted."""
    app = _app()
    assert app.count("createElement('div')") >= 1
    assert "vp.appendChild(joy)" in app, "the overlay must go into .viewport"
    html = (REPO / "ros2_ws/src/webui/webui/static/index.html").read_text()
    assert 'class="stick' not in html, "the sticks should be built once in JS, not in markup"


def test_joy_is_declared_before_anything_touches_it():
    """setSpotlight() and refreshButtons() both run during load. A `const` in its temporal
    dead zone throws even through `typeof`, which would take the whole page down at load."""
    app = _app()
    decl = app.index("let joy = null;")
    for use in ("if (vp && joy)", "if (joy) joy.classList"):
        assert app.index(use) > decl, f"{use!r} runs before joy is declared"


def test_touch_drags_do_not_scroll_the_page():
    css = (REPO / "ros2_ws/src/webui/webui/static/style.css").read_text()
    stick = css[css.index(".stick {"):]
    assert "touch-action: none" in stick[:400]


def test_the_page_is_served_with_no_store():
    """MEASURED: the joystick shipped, curl confirmed the server was sending it, and the
    operator's browser still showed the previous page. `python3 -m http.server` sends
    Last-Modified and no Cache-Control, so a browser may apply its own heuristic freshness and
    never revalidate.

    For a page that flies an aircraft a stale copy is worse than a slow one — the buttons on
    screen may silently not match what the node accepts. The bug report this produces is "I
    don't see it", which is as much information as a stale cache ever gives you."""
    serve = (REPO / "ros2_ws/src/webui/webui/serve.py").read_text()
    assert "no-store" in serve
    launch = (REPO / "ros2_ws/src/webui/launch/webui.launch.py").read_text()
    cmd = launch[launch.index("page = ExecuteProcess("):]
    cmd = cmd[:cmd.index(")")]
    assert "webui.serve" in cmd, "the launch still runs the caching stdlib server"
    assert '"http.server"' not in cmd


def test_no_top_level_const_is_used_before_it_is_declared():
    """TEMPORAL DEAD ZONE, and this is the second time it has bitten.

    `app.js` is a classic script: top-level statements run in order, and a `const` read before
    its own line throws a ReferenceError — which aborts the REST of the script. Both times the
    visible symptom was a control that silently did nothing (`joy` left null), not an error
    anyone would connect to ordering.

    BOTH comment styles are stripped first. Prose that names a constant above its declaration
    is often exactly where the explanation belongs — and the first version of this test stripped
    only `//` lines, so it fired on the word ALLOWED inside the file's opening block comment."""
    app = _app()
    code = re.sub(r"/\*.*?\*/", "", app, flags=re.S)                     # block comments
    code = "\n".join(re.sub(r"//.*$", "", line) for line in code.splitlines())  # line comments
    for m in re.finditer(r"^const ([A-Z][A-Z0-9_]*) =", code, re.M):
        name, decl = m.group(1), m.start()
        earlier = re.search(rf"\b{name}\b", code[:decl])
        assert earlier is None, (
            f"{name} is used at offset {earlier.start()} but declared at {decl} — a const in "
            "its temporal dead zone throws and takes the rest of the script with it")
