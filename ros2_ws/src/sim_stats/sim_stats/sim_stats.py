"""Publish how fast the simulation and its cameras are actually going.          (SIM-55)

SITL side, and READ-ONLY: it subscribes and publishes a report. It commands nothing.

WHY THIS EXISTS
---------------
"The video stream is very laggy. Is it the simulation speed or the video stream?" is a
reasonable question that the page could not answer, and answering it by hand took four
measurements -- one of which was actively misleading. AirSim stamps images with the
simulator's clock, which sits a fixed ~1.5 s behind wall time here, so comparing a frame's
stamp against `time.time()` reads as 1.4 s of latency that does not exist. Only measuring the
DRIFT of that offset separates an epoch difference from a simulator falling behind.

So this node publishes both halves together: the real-time factor, and the measured rate of
each camera. With those two beside each other the question answers itself -- a healthy factor
and a low camera rate is a frame-rate problem, a sagging factor is a simulator problem.

IT COUNTS THE COMPRESSED TOPICS, which are the same payloads `web_video_server` already
subscribes to, so this is one more local subscriber rather than a new stream. ROS 2 has no
count-only subscription, and a browser has no per-frame hook for an MJPEG `<img>`, so
measuring this in the page was not available.
"""

import collections

import rclpy
from rclpy.node import Node
from rclpy.qos import (DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy)
from rosgraph_msgs.msg import Clock
from sensor_msgs.msg import CompressedImage

from drone_interfaces.msg import SimRates

from sim_stats.rates import NO_DATA, hz, realtime_factor

# Long enough that a 1 Hz report is not dominated by one late frame, short enough that a
# stream which stops is reported as stopped within a few seconds rather than coasting.
WINDOW_S = 4.0


class SimStats(Node):
    def __init__(self) -> None:
        super().__init__("sim_stats")

        self.declare_parameter("chase_topic", "/chase/image/compressed")
        self.declare_parameter("onboard_topic",
                               "/airsim_node/PX4/front_center_Scene/image/compressed")
        self.declare_parameter("depth_topic", "/depth_view/image/compressed")
        # Reported so a rate that looks low can be told apart from a rate that IS low. These
        # are configuration this project chose, not limits of the simulator.
        self.declare_parameter("chase_cap_hz", 30.0)
        self.declare_parameter("depth_cap_hz", 30.0)

        self.stamps = {k: collections.deque() for k in ("chase", "onboard", "depth")}
        self.clock_samples: collections.deque = collections.deque()

        # BEST_EFFORT so this never applies back-pressure to a camera.
        #
        # depth=100, NOT 1. At depth 1 this node reported chase at 18.1 Hz while the topic
        # itself measured 29.99 Hz -- rclpy could not drain a 30 Hz queue of one, so the
        # middleware overwrote ~40% of the frames before the callback ran and the READOUT
        # became the slow thing. A meter that reports the stream as slower than it is is
        # worse than no meter.
        #
        # The original depth of 1 was guarding against a stale backlog, but that guards
        # LATENCY, and what is computed here is a RATE: the timestamp is taken on arrival
        # and counted over a 4 s window, so a frame delivered a little late still lands in
        # the right window and the count comes out right. 100 is ~3 s of chase at 30 Hz,
        # comfortably more than one timer period and still bounded.                (SIM-56)
        img_qos = QoSProfile(reliability=ReliabilityPolicy.BEST_EFFORT,
                             history=HistoryPolicy.KEEP_LAST, depth=100)
        for key, param in (("chase", "chase_topic"), ("onboard", "onboard_topic"),
                           ("depth", "depth_topic")):
            # raw=True: hand this node the SERIALISED bytes and skip building a Python
            # CompressedImage. All that is wanted here is the arrival time, and rclpy's
            # uint8[] conversion is the expensive part of receiving a JPEG -- with it in the
            # path the executor could not keep up with 30 Hz and reported 19.2 Hz for a
            # topic independently measured at 30.000 Hz.                           (SIM-56)
            self.create_subscription(
                CompressedImage, str(self.get_parameter(param).value),
                lambda _m, k=key: self.stamps[k].append(self._wall()), img_qos, raw=True)

        # /clock is BEST_EFFORT from airsim_node.
        self.create_subscription(Clock, "/clock", self._on_clock,
                                 QoSProfile(reliability=ReliabilityPolicy.BEST_EFFORT,
                                            history=HistoryPolicy.KEEP_LAST, depth=1))

        # Latched, so a browser opened at any moment gets the current picture rather than
        # waiting a second for the next one.
        self.pub = self.create_publisher(
            SimRates, "/sim/rates",
            QoSProfile(reliability=ReliabilityPolicy.RELIABLE,
                       durability=DurabilityPolicy.TRANSIENT_LOCAL,
                       history=HistoryPolicy.KEEP_LAST, depth=1))
        self.create_timer(1.0, self._report)
        self.get_logger().info("sim_stats: publishing /sim/rates at 1 Hz")

    def _wall(self) -> float:
        """WALL time, deliberately. This node runs with use_sim_time false: measuring a rate
        against the simulator's own clock would report 10 Hz for a simulator running at half
        speed, which is precisely the confusion this node exists to remove."""
        return self.get_clock().now().nanoseconds * 1e-9

    def _on_clock(self, msg: Clock) -> None:
        sim = msg.clock.sec + msg.clock.nanosec * 1e-9
        self.clock_samples.append((self._wall(), sim))

    def _prune(self, now: float) -> None:
        for dq in self.stamps.values():
            while dq and now - dq[0] > WINDOW_S:
                dq.popleft()
        while self.clock_samples and now - self.clock_samples[0][0] > WINDOW_S:
            self.clock_samples.popleft()

    def _report(self) -> None:
        now = self._wall()
        self._prune(now)

        m = SimRates()
        m.header.stamp = self.get_clock().now().to_msg()
        m.header.frame_id = "map"
        m.chase_hz = float(hz(list(self.stamps["chase"]), WINDOW_S))
        m.onboard_hz = float(hz(list(self.stamps["onboard"]), WINDOW_S))
        m.depth_hz = float(hz(list(self.stamps["depth"]), WINDOW_S))
        m.chase_cap_hz = float(self.get_parameter("chase_cap_hz").value)
        m.depth_cap_hz = float(self.get_parameter("depth_cap_hz").value)

        if len(self.clock_samples) >= 2:
            (w0, s0), (w1, s1) = self.clock_samples[0], self.clock_samples[-1]
            m.realtime_factor = float(realtime_factor(s1 - s0, w1 - w0))
            m.clock_offset_s = float(w1 - s1)
        else:
            m.realtime_factor = float(NO_DATA)
            m.clock_offset_s = 0.0
        self.pub.publish(m)


def main(args=None) -> None:
    rclpy.init(args=args)
    node = SimStats()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
