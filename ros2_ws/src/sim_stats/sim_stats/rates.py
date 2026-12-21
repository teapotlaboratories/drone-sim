"""Measuring a rate from timestamps, and a real-time factor from two clocks.    (SIM-55)

PURE, numpy-free, ROS-free -- the same arrangement as `control/manual_policy.py` and
`chase_camera/mjpeg.py`, for the same reason: `sim_stats.py` imports rclpy and cannot be
imported off-target, and these are the parts with judgement in them.

The judgement is mostly about what to report when there is nothing to report.
"""

# A topic that has produced nothing is NOT going at 0 Hz -- it may not exist, its publisher
# may have died, or perception may never have been started. Rendering that as "0.0" puts a
# measurement where there is none, which is the rule this project applies to every other
# number on the page.
NO_DATA = -1.0


def hz(stamps, now: float) -> float:
    """Frames per second from arrival times, or NO_DATA.

    Uses the span of the samples, so a stream that started half-way through the window is not
    under-reported. Requires two samples, because one frame gives an interval of nothing.

    STALENESS IS JUDGED AGAINST `now`, not against the samples.                (PR 68 review)
    The first version divided by the samples' own span only, so a chase camera whose ffmpeg
    had just died kept reporting its full 30 Hz until the last frame aged out of the window --
    a healthy badge over a frozen pane, the exact misreading this node exists to stop. A
    stream silent for longer than three of its own intervals (and at least one second) has
    stopped, and says so.
    """
    if len(stamps) < 2:
        return NO_DATA
    first, last = stamps[0], stamps[-1]
    span = last - first
    if span <= 0:
        return NO_DATA
    rate = (len(stamps) - 1) / span
    if now - last > max(1.0, 3.0 / rate):
        return NO_DATA
    return rate


def realtime_factor(sim_delta: float, wall_delta: float) -> float:
    """Sim seconds per wall second. 1.0 is real time.

    NOT a frame rate, and the distinction is the whole point of publishing it: a renderer
    drawing slowly still advances the clock in step with wall time, while a simulator that
    cannot keep up does not. Answering "is the video laggy or is the sim slow" needs both this
    and the camera rates, which is why they travel together.
    """
    if wall_delta <= 0:
        return NO_DATA
    return sim_delta / wall_delta


def offset_is_epoch(offset_now: float, offset_before: float, tol: float = 0.05) -> bool:
    """Is a clock offset a harmless epoch difference, or a simulator falling behind?

    A FIXED offset is an epoch -- AirSim's clock sits about 1.5 s behind wall time here, and
    comparing one of its image stamps against `time.time()` reads as 1.4 s of latency that
    does not exist. A GROWING offset is the sim losing time. One sample cannot tell them
    apart, which is exactly the mistake this function exists to stop being made again.
    """
    return abs(offset_now - offset_before) < tol
