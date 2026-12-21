"""The rate meter must not be the slow thing, and the caps it reports must be real. (SIM-56)

Off-target: reads sources, starts no ROS 2 node.

The bug these guard is the one this repo has now hit twice: an INSTRUMENT that changes or
misreports what it measures. `sim_stats` reported chase at 18-19 Hz for a topic independently
measured at 29.99 Hz, because rclpy was deserialising every JPEG just to take an arrival
timestamp. An operator reading that overlay would have concluded the simulator was slow.
"""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STATS = (REPO / "ros2_ws/src/sim_stats/sim_stats/sim_stats.py").read_text()
CHASE_NODE = (REPO / "ros2_ws/src/chase_camera/chase_camera/chase_camera.py").read_text()
CHASE_LAUNCH = (REPO / "ros2_ws/src/chase_camera/launch/chase_camera.launch.py").read_text()
STATS_LAUNCH = (REPO / "ros2_ws/src/sim_stats/launch/sim_stats.launch.py").read_text()


def _default(src, name):
    """The default of a declare_parameter(...) or DeclareLaunchArgument(...) by name."""
    m = re.search(rf'declare_parameter\(\s*"{name}"\s*,\s*([^),]+)\)', src)
    if not m:
        m = re.search(rf'DeclareLaunchArgument\(\s*"{name}"\s*,\s*default_value="([^"]+)"',
                      src)
    assert m, f"no default found for {name}"
    return m.group(1).strip().strip('"')


def _calls(src, name):
    """Every `name(...)` call in src, as source text, paren-balanced.

    Deliberately not a `.split()`: an earlier version of this test split on the call name
    and took everything before the first ')', which made the file's own docstring look like
    a subscription and failed for a reason that had nothing to do with the code.
    """
    out = []
    for m in re.finditer(re.escape(name) + r"\(", src):
        i, depth = m.end() - 1, 0
        while i < len(src):
            depth += (src[i] == "(") - (src[i] == ")")
            if depth == 0:
                out.append(src[m.start():i + 1])
                break
            i += 1
    return out


def test_image_subscriptions_do_not_deserialise():
    # raw=True hands over the serialised bytes. Without it the meter cannot keep up with the
    # stream it is measuring and under-reports it.
    subs = [c for c in _calls(STATS, "create_subscription") if "CompressedImage" in c]
    assert len(subs) >= 1, "no image subscription found -- this test watches the wrong thing"
    for c in subs:
        assert "raw=True" in c, "an image subscription deserialises the JPEG it is timing"


def test_the_clock_subscription_is_left_alone():
    # Guards the test above from being satisfied by a blanket `raw=True`: /clock IS read for
    # its value, so it must keep deserialising. A rule that fires everywhere teaches nothing.
    clock = [c for c in _calls(STATS, "create_subscription") if "Clock" in c]
    assert len(clock) == 1 and "raw=True" not in clock[0]


def test_reported_chase_cap_is_the_rate_chase_is_actually_run_at():
    # These live in two packages and drifted apart once already: the overlay said "cap 10 Hz"
    # while ffmpeg was being asked for 30, so a healthy stream looked like it was pinned to a
    # limit that no longer existed.
    assert float(_default(STATS_LAUNCH, "chase_cap_hz")) == float(_default(CHASE_LAUNCH, "chase_fps"))


def test_node_and_launch_defaults_agree():
    # `ros2 run` (no launch file) is how every measurement in SIM-56 was taken. If the node's
    # own defaults differ from the launch file's, what was measured is not what ships.
    for node_p, launch_p in (("fps", "chase_fps"), ("quality", "chase_quality"),
                             ("width", "chase_width"), ("height", "chase_height")):
        assert float(_default(CHASE_NODE, node_p)) == float(_default(CHASE_LAUNCH, launch_p)), node_p


def test_caps_are_ceilings_not_targets():
    # A cap at or below the achievable rate cannot be told apart from the stream being slow.
    # Depth measured 7.9 Hz against a 10 Hz cap, which was too close to call.
    assert float(_default(STATS_LAUNCH, "depth_cap_hz")) >= 30.0
    assert float(_default(
        (REPO / "ros2_ws/src/depth_view/launch/depth_view.launch.py").read_text(),
        "max_hz")) >= 30.0


# --- PR 68 review: a stopped stream must stop reading as alive ------------------------

import importlib.util as _ilu
_spec = _ilu.spec_from_file_location("rates", REPO / "ros2_ws/src/sim_stats/sim_stats/rates.py")
rates = _ilu.module_from_spec(_spec); _spec.loader.exec_module(rates)


def test_a_live_stream_reads_its_rate():
    stamps = [i / 30 for i in range(31)]                 # 30 Hz for one second
    assert abs(rates.hz(stamps, now=1.0 + 1 / 30) - 30.0) < 0.01


def test_a_stream_that_just_stopped_reads_no_data():
    """ffmpeg dies: the old version kept reporting 30 Hz until the last frame aged out."""
    stamps = [i / 30 for i in range(31)]
    assert rates.hz(stamps, now=1.0 + 1.5) == rates.NO_DATA


def test_a_slow_stream_is_not_mistaken_for_a_stopped_one():
    stamps = [i * 0.5 for i in range(9)]                 # 2 Hz, last frame 0.4 s ago
    assert abs(rates.hz(stamps, now=4.4) - 2.0) < 0.01

